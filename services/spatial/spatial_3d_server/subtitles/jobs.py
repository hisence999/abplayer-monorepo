from __future__ import annotations

import json
import logging
import os
import stat
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import psutil

from ..config import subtitle_python
from ..models import SpatialCapabilities
from ..recycle import recycle_inside_cache
from . import extract
from .timeline import SubtitleError, TrackStore, descriptor, digest, make_track
from .worker import save_json

log = logging.getLogger(__name__)
TERMINAL = {"ready", "no_speech", "cancelled", "error", "interrupted"}
WORKER = Path(__file__).with_name("worker.py")


@dataclass(frozen=True)
class ModelSelection:
    capabilities: SpatialCapabilities
    model: str
    revision: int | str
    incomplete: bool


def discover_models(models_dir: Path, bilingual: bool = False) -> ModelSelection:
    """Resolve the desktop's priority order once for both /health and ASR."""
    root = models_dir / "subtitles"
    preferred = os.getenv("SPATIAL_SUBTITLE_MODEL", "").strip() or "large-v3-turbo"
    candidates = (root / preferred, root / "large-v3-turbo", root / "distil-large-v3")
    installed = {}
    incomplete = False
    try:
        folders = list(root.iterdir())
    except OSError:
        folders = []
    # An explicitly configured local directory can live outside the model root.
    # Expose only its name to LAN clients.
    for folder in dict.fromkeys([*candidates, *folders]):
        try:
            info = (folder / "model.bin").stat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            incomplete |= folder in candidates
            continue
        if stat.S_ISREG(info.st_mode) and info.st_size > 0:
            installed[folder] = info.st_mtime_ns
        else:
            incomplete |= folder in candidates

    selected = next((p for p in candidates if p in installed), None)
    capabilities = SpatialCapabilities(
        subtitle_models=sorted({p.name for p in installed}),
        active_subtitle_model=selected.name if selected else "",
        bilingual_translate=bilingual,
        translator_reason="" if bilingual else "translator_unconfigured",
    )
    # Retain faster-whisper's local_files_only cache lookup when no directory
    # is installed. Native tracks and silence detection need no ASR weights.
    if selected is None:
        return ModelSelection(capabilities, preferred, preferred, incomplete)
    return ModelSelection(capabilities, str(selected.absolute()), installed[selected], False)


def subtitle_capabilities(models_dir: Path) -> SpatialCapabilities:
    return discover_models(models_dir).capabilities


@dataclass
class Job:
    source: extract.Source
    preferred: list[str]
    settings: dict
    work: Path
    state: dict
    cancel: threading.Event = field(default_factory=threading.Event)

    @property
    def asr_key(self):
        # The job URL is available before network I/O. A Bilibili part's actual CID can change.
        return digest(self.state["id"], self.source.key) if self.source.cid is not None else self.state["id"]


class SubtitleJobs:
    def __init__(self, cfg, online, wake, link_full=None, *, bilingual=False):
        self.cfg, self.online, self.wake = cfg, online, wake
        self.link_full = link_full
        self._bilingual = bilingual
        self.refresh_models()
        self.store = TrackStore(cfg.cache_dir / "subtitles")
        self._active: dict[str, Job] = {}
        self._lock = threading.RLock()
        self._closing = False
        self._prep = ThreadPoolExecutor(max_workers=1, thread_name_prefix="subtitle-audio")

    def close(self):
        with self._lock:
            self._closing = True
            for job in list(self._active.values()):
                job.cancel.set()
                if job.state["status"] == "queued":
                    self._finish(job, "cancelled")
        self.wake()
        self._prep.shutdown(wait=True)

    def refresh_models(self):
        self.selection = discover_models(self.cfg.models_dir, self._bilingual)

    def _settings(self, language, selection=None):
        root = self.cfg.models_dir / "subtitles"
        selection = selection or self.selection
        if selection.incomplete:
            raise SubtitleError("model_unavailable", "The configured Whisper model is incomplete", 503)
        device = os.getenv("SPATIAL_SUBTITLE_DEVICE", "cuda")
        return dict(
            model=selection.model,
            language=language,
            device=device,
            compute_type=os.getenv(
                "SPATIAL_SUBTITLE_COMPUTE_TYPE", "float16" if device == "cuda" else "int8"
            ),
            vad_threshold=float(os.getenv("SPATIAL_SUBTITLE_VAD_THRESHOLD", "0.5")),
            download_root=str(root),
        )

    def submit(self, src, preferred, language):
        selection = self.selection
        settings = self._settings(language, selection)
        job_id = digest("asr-v1", src.key, preferred, settings, selection.revision)
        with self._lock:
            if self._closing:
                raise SubtitleError("shutting_down", "The subtitle worker is stopping", 503)
            if job_id in self._active:
                return dict(self._active[job_id].state)
            state = {"id": job_id, "status": "preparing"}
            work = self.store.directory / "work" / job_id
            job = Job(src, preferred, settings, work, state)
            self.store.save_job(state)
            self._active[job_id] = job
            self._prep.submit(self._prepare, job)
            return dict(state)

    def get(self, job_id):
        with self._lock:
            if job_id in self._active:
                return dict(self._active[job_id].state)
            state = self.store.job(job_id)
            if not state:
                raise SubtitleError("unknown_job", "Unknown transcription", 404)
            if state["status"] not in TERMINAL:
                state["status"] = "interrupted"
            return state

    def cancel(self, job_id):
        with self._lock:
            job = self._active.get(job_id)
            if job:
                job.cancel.set()
                # The CPU preparer or GPU owner always performs final cleanup.
                if job.state["status"] == "queued":
                    self._finish(job, "cancelled")
                else:
                    self._set(job, "cancelling")
            return self.get(job_id)

    def _set(self, job, status, **extra):
        with self._lock:
            job.state.update(status=status, **extra)
            self.store.save_job(job.state)

    def _finish(self, job, status, **extra):
        # No GPU process is alive when the owning thread gets here.
        try:
            recycle_inside_cache(job.work, self.store.directory)
        except OSError:
            log.warning("Could not recycle subtitle work for %s", job.state["id"])
        with self._lock:
            if job.cancel.is_set():
                status, extra = "cancelled", {}
            self._set(job, status, **extra)
            self._active.pop(job.state["id"], None)

    def _error(self, job, exc):
        if job.cancel.is_set() or isinstance(exc, InterruptedError):
            self._finish(job, "cancelled")
            return
        code = exc.code if isinstance(exc, SubtitleError) else "transcription_failed"
        message = str(exc) if isinstance(exc, SubtitleError) else type(exc).__name__
        self._finish(job, "error", error={"code": code, "message": message})

    def _python(self):
        interpreter = subtitle_python()
        return str(interpreter) if os.getenv("SPATIAL_SUBTITLE_PYTHON") or interpreter.is_file() else sys.executable

    def _process(self, job, cmd, yield_to=None):
        env = os.environ.copy()
        is_worker = len(cmd) > 2 and cmd[2] == str(WORKER)
        if is_worker:
            env["SPATIAL_SUBTITLE_PARENT_PID"] = str(os.getpid())
        if os.name == "nt":
            torch_lib = Path(sys.prefix) / "Lib" / "site-packages" / "torch" / "lib"
            env.setdefault("SPATIAL_SUBTITLE_CUDA_DLL_DIR", str(torch_lib))
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        marker = job.work / "yield"
        marker.unlink(missing_ok=True)
        stderr = job.work / "worker.stderr"
        with (
            stderr.open("wb") as errors,
            subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=errors,
                env=env,
                creationflags=flags,
            ) as proc,
        ):
            deadline = None
            try:
                while proc.poll() is None:
                    if job.cancel.is_set():
                        raise InterruptedError
                    if yield_to and deadline is None and yield_to():
                        marker.touch()
                        deadline = time.monotonic() + 1.5
                    if deadline is not None and time.monotonic() >= deadline:
                        return False
                    job.cancel.wait(0.05)
            finally:
                if proc.poll() is None:
                    # Windows venv launchers can own a second python.exe with the actual CUDA context.
                    try:
                        children = psutil.Process(proc.pid).children(recursive=True)
                    except psutil.NoSuchProcess:
                        children = []
                    for child in reversed(children):
                        try:
                            child.kill()
                        except psutil.NoSuchProcess:
                            pass
                    proc.kill()
                    for child in children:
                        child.wait()
                proc.wait()  # Release the child's CUDA context before returning to the 3D scheduler.
        if deadline is not None:
            return False
        if proc.returncode:
            msg = stderr.read_text(encoding="utf-8", errors="replace").lower()
            if "no module named" in msg:
                raise SubtitleError("asr_unavailable", "Install the optional ASR environment", 503)
            if "out of memory" in msg:
                raise SubtitleError("insufficient_vram", "Insufficient available GPU memory", 503)
            if "english_only_model" in msg:
                raise SubtitleError("model_language", "The configured model only supports English")
            if "matches no streams" in msg or "does not contain any stream" in msg:
                raise SubtitleError("no_audio", "The source has no audio stream")
            if "local_files_only" in msg or "snapshot folder" in msg or "model.bin" in msg:
                raise SubtitleError("model_unavailable", "Prepare the configured Whisper model", 503)
            if "cublas" in msg or "cudnn" in msg or "dll" in msg:
                raise SubtitleError("cuda_runtime", "Check the CUDA libraries for the ASR environment", 503)
            raise SubtitleError("worker_failed", f"{Path(cmd[0]).stem} exited with code {proc.returncode}")
        return True

    def _prepare(self, job):
        try:
            if job.cancel.is_set():
                raise InterruptedError
            job.source = extract.identify(self.online, job.source)
            try:
                _, native = extract.resolve(self.cfg, self.store, self.online, job.source, job.preferred)
            except SubtitleError as exc:
                if exc.code not in extract.UNUSABLE_TRACK:
                    raise
                native = None
            if native:
                self._finish(job, "ready", track=descriptor(native))
                return
            cached = self.store.cached("asr:" + job.asr_key)
            if cached:
                self._finish(job, "ready" if cached["cues"] else "no_speech", track=descriptor(cached))
                return
            if job.cancel.is_set():
                raise InterruptedError
            version = job.work / "source.json"
            if job.source.cid is not None and job.work.exists():
                if not version.is_file() or json.loads(version.read_text(encoding="utf-8")) != job.source.key:
                    recycle_inside_cache(job.work, self.store.directory)
            job.work.mkdir(parents=True, exist_ok=True)
            if job.source.cid is not None:
                save_json(version, job.source.key)
            save_json(job.work / "settings.json", job.settings)
            pcm, plan = job.work / "audio.pcm", job.work / "plan.json"
            if not pcm.exists():
                source = job.work / "linked-source"
                if not source.exists():
                    source = extract.download_audio(job.source, self.online, job.work, job.cancel.is_set)
                part = job.work / "audio.pcm.part"
                self._process(
                    job,
                    [
                        self.cfg.ffmpeg_bin,
                        "-nostdin",
                        "-v",
                        "error",
                        "-y",
                        "-copyts",
                        "-start_at_zero",
                        "-i",
                        str(source),
                        "-map",
                        "0:a:0",
                        "-vn",
                        "-af",
                        "aresample=16000:async=1:first_pts=0",
                        "-ac",
                        "1",
                        "-ar",
                        "16000",
                        "-f",
                        "s16le",
                        str(part),
                    ],
                )
                os.replace(part, pcm)
            if not plan.exists():
                self._process(job, [self._python(), "-B", str(WORKER), "plan", str(job.work)])
            windows = json.loads(plan.read_text(encoding="utf-8"))
            if not windows:
                self._publish(job, [], job.settings["language"] or "und")
                return
            with self._lock:
                if job.cancel.is_set():
                    raise InterruptedError
                self._set(job, "queued", windows=len(windows))
            self.wake()
        except Exception as exc:
            self._error(job, exc)

    def _publish(self, job, rows, lang):
        with self._lock:
            if job.cancel.is_set():
                raise InterruptedError
            key = job.asr_key
            track = make_track(job.source.key, "asr", lang, rows, recipe=key)
            self.store.save(track, "asr:" + key, "last-asr:" + job.source.key)
        self._finish(job, "ready" if track["cues"] else "no_speech", track=descriptor(track))

    def run_idle(self, video_ready) -> bool:
        """Only the existing GPU scheduler calls this. Each grant is cancellable."""
        with self._lock:
            job = next((j for j in self._active.values() if j.state["status"] == "queued"), None)
            if job is None:
                return False
            self._set(job, "running")
        try:
            ran = not video_ready() and self._process(
                job, [self._python(), "-B", str(WORKER), "transcribe", str(job.work)], video_ready
            )
            if not ran:
                with self._lock:
                    if job.cancel.is_set():
                        raise InterruptedError
                    self._set(job, "queued")
                return True
            rows = []
            for i in range(job.state["windows"]):
                rows.extend(json.loads((job.work / "chunks" / f"{i:08}.json").read_text(encoding="utf-8")))
            lang = job.settings["language"] or json.loads(
                (job.work / "language.json").read_text(encoding="utf-8")
            )
            self._publish(job, rows, lang)
        except Exception as exc:
            self._error(job, exc)
        return True
