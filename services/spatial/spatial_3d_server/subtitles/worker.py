"""Subprocess entry point. It can run in the ASR venv without importing the server."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

RATE = 16000


def save_json(path, value):
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def plan_windows(pcm, detect, max_seconds=24, block_seconds=120):
    """Run VAD with context at block boundaries, keeping absolute PCM sample offsets."""
    import numpy as np

    count = len(pcm)
    block, pad = block_seconds * RATE, RATE
    spans = []
    for start in range(0, count, block):
        end = min(count, start + block)
        lo, hi = max(0, start - pad), min(count, end + pad)
        samples = np.asarray(pcm[lo:hi], dtype=np.float32) / 32768
        for s in detect(samples):
            a, b = max(start, lo + s["start"]), min(end, lo + s["end"])
            if a >= b:
                continue
            if spans and a <= spans[-1][1]:
                spans[-1][1] = max(b, spans[-1][1])
            else:
                spans.append([a, b])
    limit = max_seconds * RATE
    windows = []
    for a, b in spans:
        # Keep short natural pauses in one inference window. Long silences stay on the media clock.
        if windows and a - windows[-1][1] <= int(0.8 * RATE) and b - windows[-1][0] <= limit:
            windows[-1][1] = b
        else:
            windows.extend([[i, min(i + limit, b)] for i in range(a, b, limit)])
    return windows


def absolute_rows(segments, start, end):
    """Consume the lazy generator while the GPU grant is held."""
    rows = []
    for s in segments:
        a = max(start, min(end, start + round(s.start * RATE)))
        b = max(start, min(end, start + round(s.end * RATE)))
        text = s.text.strip()
        if b > a and text:
            rows.append([round(1000 * a / RATE), round(1000 * b / RATE), text])
    return rows


def run(mode, work):
    import numpy as np

    settings = json.loads((work / "settings.json").read_text(encoding="utf-8"))
    pcm_path = work / "audio.pcm"
    pcm = np.memmap(pcm_path, dtype="<i2", mode="r") if pcm_path.stat().st_size else []
    if mode == "plan":
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        opts = VadOptions(
            threshold=settings["vad_threshold"],
            min_silence_duration_ms=650,
            min_speech_duration_ms=180,
            speech_pad_ms=180,
            max_speech_duration_s=24,
        )
        save_json(work / "plan.json", plan_windows(pcm, lambda a: get_speech_timestamps(a, opts)))
        return
    if mode != "transcribe":
        raise ValueError("Unknown worker mode")
    windows = json.loads((work / "plan.json").read_text(encoding="utf-8"))
    if (work / "yield").exists():
        return
    # Never silently change the recipe of a queued or resumed job. A new
    # submission will use the latest selection and its own cache key.
    model_dir = Path(settings["model"])
    if model_dir.is_absolute():
        weights = model_dir / "model.bin"
        if not weights.is_file() or not weights.stat().st_size:
            raise ValueError("missing or incomplete model.bin")
    from faster_whisper import WhisperModel

    model = WhisperModel(
        settings["model"],
        device=settings["device"],
        compute_type=settings["compute_type"],
        download_root=settings["download_root"],
        local_files_only=True,
    )
    if not model.model.is_multilingual and settings["language"] not in (None, "en"):
        raise ValueError("english_only_model")
    chunk_dir = work / "chunks"
    chunk_dir.mkdir(exist_ok=True)
    detected_path = work / "language.json"
    lang = settings["language"]
    if not lang and detected_path.exists():
        lang = json.loads(detected_path.read_text(encoding="utf-8"))
    for idx, (a, b) in enumerate(windows):
        if (work / "yield").exists():
            return
        output = chunk_dir / f"{idx:08}.json"
        if output.exists():
            continue
        audio = np.asarray(pcm[a:b], dtype=np.float32) / 32768
        segments, info = model.transcribe(
            audio,
            language=lang,
            task="transcribe",
            beam_size=3,
            condition_on_previous_text=False,
            vad_filter=False,
        )
        if not lang:
            lang = info.language
            save_json(detected_path, lang)
        save_json(output, absolute_rows(segments, a, b))


def watch_parent(pid):
    """Release CUDA on abrupt server exit without sharing an input stream with native libraries."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if handle:
            kernel.WaitForSingleObject(handle, 0xFFFFFFFF)
    else:
        import time

        while os.getppid() == pid:
            time.sleep(0.25)
    os._exit(75)


if __name__ == "__main__":
    parent = os.getenv("SPATIAL_SUBTITLE_PARENT_PID")
    if parent:
        import threading

        threading.Thread(target=watch_parent, args=(int(parent),), daemon=True).start()
    dll_handles = []
    if os.name == "nt":
        for entry in os.environ.get("SPATIAL_SUBTITLE_CUDA_DLL_DIR", "").split(os.pathsep):
            if entry and Path(entry).is_dir():
                dll_handles.append(os.add_dll_directory(entry))
                os.environ["PATH"] = entry + os.pathsep + os.environ.get("PATH", "")
    run(sys.argv[1], Path(sys.argv[2]))
