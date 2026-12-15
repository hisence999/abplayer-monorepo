# -*- coding: utf-8 -*-
"""Quest PC playback compatibility layer: ffprobe inspection, direct-play vs
audio-remux vs HDR tone-map vs video-transcode routing, and progressive
MPEG-TS HLS streaming.

Policy (strictly ordered by cost):
1. direct          - zero CPU, original file streamed with HTTP Range.
2. remux_audio     - `-c:v copy` (bit-exact video) + stereo AAC 48kHz into MPEG-TS HLS.
3. transcode_hdr   - HDR10 / HLG / Dolby Vision -> BT.709 8-bit SDR tone-map + AAC HLS.
4. transcode_video - unsupported video codecs / Hi10P / 4:2:2 / 4:4:4 -> 8-bit SDR HLS.
"""
from __future__ import annotations

import atexit
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, Optional

from send2trash import send2trash

from . import config
from .remux import _resolve_ffmpeg

logger = logging.getLogger(__name__)

# Containers natively supported with reliable seeking in Media3 ExoPlayer 1.6.1.
QUEST_DIRECT_EXTS = frozenset({"mp4", "m4v", "mov", "mkv", "webm"})
QUEST_DIRECT_FORMATS = frozenset({"mov", "mp4", "m4a", "3gp", "3g2", "mj2", "matroska", "webm"})

# Video codecs decoded in hardware on Quest 3 (Snapdragon XR2 Gen 2).
# Note: H.264 is restricted to 8-bit 4:2:0 (Hi10P is rejected below).
QUEST_DIRECT_VCODECS = frozenset({"h264", "hevc", "vp9", "av1", "vp8"})

# Video codecs safe to stream-copy into MPEG-TS HLS without re-encoding.
MPEGTS_COPY_VCODECS = frozenset({"h264", "hevc"})

# Audio codecs natively decoded on Quest 3 Android Media3 without FFmpeg audio decoders.
QUEST_DIRECT_ACODECS = frozenset({"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le"})
HLS_COPY_ACODECS = frozenset({"aac"})

HDR_TRANSFERS = frozenset({"smpte2084", "arib-std-b67"})

# Generation-scoped segment names prevent RFC 8216 §6.2.1 collisions across retries/generations.
SEGMENT_NAME_RE = re.compile(r"^(?:g\d+_)?seg_\d{5}\.ts$")
EXTINF_RE = re.compile(r"^#EXTINF:([0-9]+(?:\.[0-9]+)?),")

HLS_SEGMENT_SECONDS = 4
MIN_FREE_DISK_BYTES = 512 * 1024 * 1024
HARD_MIN_FREE_DISK_BYTES = 256 * 1024 * 1024
DEFAULT_COMPAT_CACHE_MB = 4096
MAX_CONCURRENT_JOBS = 1
IDLE_UNFINISHED_TIMEOUT_SEC = 45.0
SERVED_PROTECTION_TTL_SEC = 30.0
FAILED_PUBLISHED_TTL_SEC = 120.0
DISK_CHECK_INTERVAL_SEC = 1.5
PROBE_CACHE_MAX = 512
DEFAULT_PROBE_TIMEOUT_SEC = 3.5

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_PROBE_LOCK = threading.Lock()
_PROBE_CACHE: "OrderedDict[tuple[str, int, int], Dict[str, Any]]" = OrderedDict()
_INFLIGHT_PROBES: Dict[tuple[str, int, int], threading.Event] = {}
_PROBE_BG_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="compat-probe")

_ENC_LOCK = threading.Lock()
_ENC_CACHE: Dict[str, Dict[str, bool]] = {}
_COMPILED_ENC_CACHE: Dict[str, set[str]] = {}

_HW_H264_ENCODERS = ("h264_nvenc", "h264_qsv", "h264_amf", "h264_mf")
_HW_HEVC_ENCODERS = ("hevc_nvenc", "hevc_qsv", "hevc_amf", "hevc_mf")
_SW_H264_ENCODERS = ("libx264", "libopenh264")
_SW_HEVC_ENCODERS = ("libx265",)
_ALL_ENCODERS = _HW_H264_ENCODERS + _HW_HEVC_ENCODERS + _SW_H264_ENCODERS + _SW_HEVC_ENCODERS
_HEVC_ENCODERS = set(_HW_HEVC_ENCODERS + _SW_HEVC_ENCODERS)

_JOBS_LOCK = threading.Lock()
_JOBS: Dict[str, "_CompatJob"] = {}
_SERVED_UNTIL: Dict[str, float] = {}
_FAILED_PUBLISHED: Dict[tuple[str, int], tuple[float, bool, str]] = {}
_GEN_COUNTER = 0
_PROCESS_EPOCH = secrets.token_hex(6)
_SELECTION_SEQ = 0
_ACTIVE_SELECTION_SEQ = 0


@dataclass(frozen=True)
class CompatPlan:
    mode: str               # "direct" | "remux_audio" | "transcode_hdr" | "transcode_video"
    reason: str = ""
    vcodec: str = ""
    acodec: str = ""
    video_stream_index: int = -1
    audio_stream_index: int = -1
    audio_channels: int = 0
    has_audio: bool = False
    ext: str = ""
    width: int = 0
    height: int = 0
    fps: float = 0.0
    duration: float = 0.0
    bit_rate: int = 0
    pix_fmt: str = ""
    is_hdr: bool = False
    hdr_type: str = ""              # "" | "hdr10" | "hlg" | "dovi"
    hdr_base_transfer: str = ""     # "" | "smpte2084" | "arib-std-b67"
    color_transfer: str = ""
    dv_profile: int = 0
    probed: bool = False


class CompatDiskFullError(RuntimeError):
    """Raised when disk free space is too low to create or continue a compat stream."""


class CompatReadOnlyError(RuntimeError):
    """Raised when AVM_READ_ONLY forbids generating new compat cache entries."""


class CompatStaleRequestError(RuntimeError):
    """Raised when a late playlist refresh from an abandoned playback selection arrives."""


class CompatStreamError(RuntimeError):
    """Raised when ffmpeg fails to produce a playable compat HLS stream."""


class _CompatJob:
    def __init__(
        self,
        key: str,
        src: str,
        plan: CompatPlan,
        out_dir: Path,
        ffmpeg: str,
        encoder: str,
        generation: int,
        selection_seq: int = 0,
    ):
        self.key = key
        self.src = src
        self.plan = plan
        self.out_dir = out_dir
        self.ffmpeg = ffmpeg
        self.encoder = encoder
        self.generation = generation
        self.selection_seq = selection_seq
        self.lock = threading.Lock()
        self.event = threading.Event()
        self.status = "starting"     # starting | running | done | failed | cancelled
        self.error = ""
        self.disk_full = False
        self.published = False
        self.proc: Optional[subprocess.Popen] = None
        self.last_access = time.monotonic()
        self.started_at = time.monotonic()
        self.cancelled = False

    def touch(self) -> None:
        self.last_access = time.monotonic()

    @property
    def playlist_path(self) -> Path:
        return self.out_dir / "index.m3u8"

    @property
    def done_marker(self) -> Path:
        return self.out_dir / "done.json"

    def is_finished(self) -> bool:
        return self.status in ("done", "failed", "cancelled")

    def read_playlist_snapshot(self) -> Optional[bytes]:
        pl = self.playlist_path
        for _ in range(3):
            if not pl.is_file():
                return None
            try:
                data = pl.read_bytes()
                if data:
                    return data
            except OSError:
                time.sleep(0.02)
        return None

    def has_initial_segment(self) -> bool:
        data = self.read_playlist_snapshot()
        if not data:
            return False
        text = data.decode("utf-8", "ignore")
        if "#EXT-X-ENDLIST" in text:
            return True
        for line in text.splitlines():
            line = line.strip()
            if SEGMENT_NAME_RE.match(line):
                seg = self.out_dir / line
                try:
                    if seg.is_file() and seg.stat().st_size > 0:
                        return True
                except OSError:
                    continue
        return False

    def cancel(self) -> None:
        with self.lock:
            self.cancelled = True
            proc = self.proc
            if not self.is_finished():
                self.status = "cancelled"
        _terminate_proc(proc)
        self.event.set()


def _compat_root() -> Path:
    return Path(config.DATA_DIR) / "compat_hls"


def _next_generation() -> int:
    global _GEN_COUNTER
    _GEN_COUNTER += 1
    return _GEN_COUNTER


def process_epoch() -> str:
    """Return this server process's unique startup epoch so pre-restart tickets cannot poison sequence state."""
    return _PROCESS_EPOCH


def next_selection_seq() -> int:
    """Issue a strictly increasing playback selection generation for single-headset preemption."""
    global _SELECTION_SEQ
    with _JOBS_LOCK:
        _SELECTION_SEQ += 1
        return _SELECTION_SEQ


def _recycle_inside(target: Path, root: Path) -> bool:
    resolved_root = root.resolve()
    resolved_target = target.resolve()
    if resolved_target == resolved_root or not resolved_target.is_relative_to(resolved_root):
        raise ValueError(f"Refusing to recycle path outside compat cache: {resolved_target}")
    if not resolved_target.exists():
        return False
    try:
        send2trash(str(resolved_target))
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to recycle compat cache entry %s: %s", resolved_target, exc)
        return False


def _terminate_proc(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2.0)
    except Exception:  # noqa: BLE001
        pass


def _parse_fps(raw: Any) -> float:
    text = str(raw or "").strip()
    if not text or text in ("0/0", "N/A"):
        return 0.0
    try:
        if "/" in text:
            num, den = text.split("/", 1)
            d = float(den)
            if d <= 0:
                return 0.0
            val = float(num) / d
        else:
            val = float(text)
        return val if 1.0 <= val <= 240.0 else 0.0
    except (TypeError, ValueError):
        return 0.0


def _to_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _to_float(val: Any, default: float = 0.0) -> float:
    try:
        f = float(val)
        return f if f == f and f != float("inf") and f != float("-inf") else default
    except (TypeError, ValueError):
        return default


def _extract_dovi_info(stream: Dict[str, Any]) -> tuple[bool, int, int]:
    """Return (has_dovi, dv_profile, bl_signal_compatibility_id)."""
    has_dovi = False
    dv_profile = 0
    bl_compat_id = 0
    for item in stream.get("side_data_list") or []:
        if not isinstance(item, dict):
            continue
        sd_type = str(item.get("side_data_type") or "").lower()
        if "dovi" in sd_type or "dolby vision" in sd_type or "dv_profile" in item:
            has_dovi = True
            dv_profile = _to_int(item.get("dv_profile"), dv_profile)
            bl_compat_id = _to_int(item.get("dv_bl_signal_compatibility_id"), bl_compat_id)
    codec_tag = str(stream.get("codec_tag_string") or "").lower()
    if codec_tag in ("dvhe", "dvh1", "dva1", "dvav"):
        has_dovi = True
    return has_dovi, dv_profile, bl_compat_id


def _select_primary_audio(streams: list[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    audio_streams = [s for s in streams if isinstance(s, dict) and s.get("codec_type") == "audio"]
    if not audio_streams:
        return None
    for s in audio_streams:
        if int((s.get("disposition") or {}).get("default") or 0) == 1:
            return s
    return audio_streams[0]


def probe_media(
    path: str,
    cfg: Optional[Dict[str, Any]] = None,
    *,
    cache_only: bool = False,
    timeout: float = DEFAULT_PROBE_TIMEOUT_SEC,
) -> Dict[str, Any]:
    """Run deduplicated cached ffprobe on a media file. Returns {} on failure or cache miss."""
    cfg = cfg if cfg is not None else config.load_config()
    p = Path(path)
    try:
        st = p.stat()
    except OSError:
        return {}
    if not p.is_file() or st.st_size <= 0:
        return {}

    cache_key = (str(p), st.st_mtime_ns, st.st_size)
    inflight_wait: Optional[threading.Event] = None
    own_event: Optional[threading.Event] = None
    with _PROBE_LOCK:
        cached = _PROBE_CACHE.get(cache_key)
        if cached is not None:
            _PROBE_CACHE.move_to_end(cache_key)
            return dict(cached)
        if cache_only:
            return {}
        inflight_wait = _INFLIGHT_PROBES.get(cache_key)
        if inflight_wait is None:
            own_event = threading.Event()
            _INFLIGHT_PROBES[cache_key] = own_event

    if inflight_wait is not None:
        inflight_wait.wait(timeout=max(0.5, timeout))
        with _PROBE_LOCK:
            cached = _PROBE_CACHE.get(cache_key)
            return dict(cached) if cached is not None else {}

    info: Dict[str, Any] = {}
    try:
        _, ffprobe = _resolve_ffmpeg(cfg)
        try:
            proc = subprocess.run(
                [ffprobe, "-v", "error", "-print_format", "json",
                 "-show_format", "-show_streams", str(p)],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                timeout=max(0.5, timeout),
                creationflags=_CREATE_NO_WINDOW,
            )
            if proc.returncode != 0 or not proc.stdout:
                return {}
            data = json.loads(proc.stdout.decode("utf-8", "replace") or "{}")
        except (OSError, subprocess.SubprocessError, ValueError):
            return {}

        streams = [s for s in (data.get("streams") or []) if isinstance(s, dict)]
        fmt = data.get("format") or {}
        vstream = None
        for s in streams:
            if s.get("codec_type") == "video" and int((s.get("disposition") or {}).get("attached_pic") or 0) != 1:
                vstream = s
                break
        if not vstream:
            return {}

        astream = _select_primary_audio(streams)
        vcodec = str(vstream.get("codec_name") or "").lower()
        vprofile = str(vstream.get("profile") or "").lower()
        pix_fmt = str(vstream.get("pix_fmt") or "").lower()
        width = _to_int(vstream.get("width"))
        height = _to_int(vstream.get("height"))
        fps = _parse_fps(vstream.get("avg_frame_rate")) or _parse_fps(vstream.get("r_frame_rate"))

        color_transfer = str(vstream.get("color_transfer") or "").lower()
        color_primaries = str(vstream.get("color_primaries") or "").lower()
        color_space = str(vstream.get("color_space") or "").lower()
        has_dovi, dv_profile, bl_compat_id = _extract_dovi_info(vstream)
        is_hdr = has_dovi or (color_transfer in HDR_TRANSFERS)
        if has_dovi:
            hdr_type = "dovi"
        elif color_transfer == "smpte2084":
            hdr_type = "hdr10"
        elif color_transfer == "arib-std-b67":
            hdr_type = "hlg"
        else:
            hdr_type = ""

        # Preserve actual base-layer transfer (e.g. Dolby Vision 8.4 iPhone footage uses HLG base layer).
        if not is_hdr:
            hdr_base_transfer = ""
        elif color_transfer == "arib-std-b67" or bl_compat_id == 4:
            hdr_base_transfer = "arib-std-b67"
        else:
            hdr_base_transfer = "smpte2084"

        duration = _to_float(fmt.get("duration")) or _to_float(vstream.get("duration"))
        bit_rate = _to_int(fmt.get("bit_rate"))
        if bit_rate <= 0:
            bit_rate = _to_int(vstream.get("bit_rate")) + _to_int((astream or {}).get("bit_rate"))
        if bit_rate <= 0 and duration > 0.5:
            bit_rate = int((st.st_size * 8) / duration)

        fmt_name = str(fmt.get("format_name") or "")
        formats = sorted({x.strip().lower() for x in fmt_name.split(",") if x.strip()})
        ext = p.suffix.lower().lstrip(".")

        info = {
            "ext": ext,
            "formats": formats,
            "vcodec": vcodec,
            "vprofile": vprofile,
            "pix_fmt": pix_fmt,
            "video_stream_index": _to_int(vstream.get("index"), -1),
            "audio_stream_index": _to_int((astream or {}).get("index"), -1) if astream is not None else -1,
            "width": width,
            "height": height,
            "fps": fps,
            "duration": duration,
            "bit_rate": bit_rate,
            "color_transfer": color_transfer,
            "color_primaries": color_primaries,
            "color_space": color_space,
            "has_dovi": has_dovi,
            "dv_profile": dv_profile,
            "dv_bl_signal_compatibility_id": bl_compat_id,
            "is_hdr": is_hdr,
            "hdr_type": hdr_type,
            "hdr_base_transfer": hdr_base_transfer,
            "has_audio": astream is not None,
            "acodec": str((astream or {}).get("codec_name") or "").lower(),
            "audio_channels": _to_int((astream or {}).get("channels")),
        }
        return info
    finally:
        with _PROBE_LOCK:
            if info:
                _PROBE_CACHE[cache_key] = dict(info)
                while len(_PROBE_CACHE) > PROBE_CACHE_MAX:
                    _PROBE_CACHE.popitem(last=False)
            _INFLIGHT_PROBES.pop(cache_key, None)
        if own_event is not None:
            own_event.set()


def warm_probe_async(paths: list[str], cfg: Optional[Dict[str, Any]] = None) -> None:
    """Warm ffprobe cache in the background for unplayed multipart siblings."""
    cfg_copy = dict(cfg) if cfg is not None else config.load_config()
    for p in paths:
        if not p:
            continue
        try:
            _PROBE_BG_POOL.submit(probe_media, p, cfg_copy, timeout=DEFAULT_PROBE_TIMEOUT_SEC)
        except RuntimeError:
            break


def _is_quest_hw_sdr_video(info: Dict[str, Any]) -> tuple[bool, str]:
    vcodec = str(info.get("vcodec") or "").lower()
    vprofile = str(info.get("vprofile") or "").lower()
    pix_fmt = str(info.get("pix_fmt") or "").lower()

    if vcodec not in QUEST_DIRECT_VCODECS:
        return False, f"视频编码 {vcodec or 'unknown'} 需转码"

    if any(tok in pix_fmt for tok in ("422", "444", "12le", "12be", "16le", "16be", "gbr", "rgb", "bgr")):
        return False, f"像素格式 {pix_fmt} 需转码"

    is_10bit = ("10le" in pix_fmt or "10be" in pix_fmt or "p010" in pix_fmt
                or "high 10" in vprofile or "hi10" in vprofile)
    if vcodec in ("h264", "vp8") and is_10bit:
        return False, f"{vcodec.upper()} 10-bit 需转码"

    if any(tok in vprofile for tok in ("4:2:2", "4:4:4")):
        return False, f"视频配置 {vprofile} 需转码"

    return True, ""


def decide_quest_strategy(info: Dict[str, Any]) -> CompatPlan:
    """Classify probed media into direct / remux_audio / transcode_hdr / transcode_video."""
    if not info or not info.get("vcodec"):
        return CompatPlan(mode="direct", reason="", probed=False)

    ext = str(info.get("ext") or "").lower()
    formats = {str(x).strip().lower() for x in (info.get("formats") or []) if str(x).strip()}
    vcodec = str(info.get("vcodec") or "").lower()
    acodec = str(info.get("acodec") or "").lower()
    video_stream_index = _to_int(info.get("video_stream_index"), -1)
    audio_stream_index = _to_int(info.get("audio_stream_index"), -1)
    has_audio = bool(info.get("has_audio"))
    audio_channels = _to_int(info.get("audio_channels"))
    width = _to_int(info.get("width"))
    height = _to_int(info.get("height"))
    fps = _to_float(info.get("fps"))
    duration = _to_float(info.get("duration"))
    bit_rate = _to_int(info.get("bit_rate"))
    pix_fmt = str(info.get("pix_fmt") or "").lower()
    is_hdr = bool(info.get("is_hdr"))
    hdr_type = str(info.get("hdr_type") or "")
    color_transfer = str(info.get("color_transfer") or "").lower()
    dv_profile = _to_int(info.get("dv_profile"))
    bl_compat_id = _to_int(info.get("dv_bl_signal_compatibility_id"))
    hdr_base_transfer = str(info.get("hdr_base_transfer") or "").lower()
    if is_hdr and not hdr_base_transfer:
        if color_transfer == "arib-std-b67" or hdr_type == "hlg" or bl_compat_id == 4:
            hdr_base_transfer = "arib-std-b67"
        else:
            hdr_base_transfer = "smpte2084"

    common = dict(
        vcodec=vcodec,
        acodec=acodec,
        video_stream_index=video_stream_index,
        audio_stream_index=audio_stream_index,
        audio_channels=audio_channels,
        has_audio=has_audio,
        ext=ext,
        width=width,
        height=height,
        fps=fps,
        duration=duration,
        bit_rate=bit_rate,
        pix_fmt=pix_fmt,
        is_hdr=is_hdr,
        hdr_type=hdr_type,
        hdr_base_transfer=hdr_base_transfer,
        color_transfer=color_transfer,
        dv_profile=dv_profile,
        probed=True,
    )

    if is_hdr:
        label = {"dovi": "杜比视界", "hdr10": "HDR10", "hlg": "HLG"}.get(hdr_type, "HDR")
        return CompatPlan(mode="transcode_hdr", reason=f"{label} 色调映射转 SDR", **common)

    video_ok, video_reason = _is_quest_hw_sdr_video(info)
    if not video_ok:
        return CompatPlan(mode="transcode_video", reason=video_reason, **common)

    # Check BOTH detected container format_name (when available) and extension.
    ext_ok = ext in QUEST_DIRECT_EXTS
    format_ok = (not formats) or bool(formats & QUEST_DIRECT_FORMATS)
    container_ok = ext_ok and format_ok
    audio_ok = (not has_audio) or (acodec in QUEST_DIRECT_ACODECS)
    if container_ok and audio_ok:
        return CompatPlan(mode="direct", reason="", **common)

    container_tag = ",".join(sorted(formats)) if (formats and not format_ok) else f".{ext}"
    if vcodec in MPEGTS_COPY_VCODECS:
        if not audio_ok and not container_ok:
            reason = f"重封装 {container_tag} 并转 AAC ({acodec})"
        elif not audio_ok:
            reason = f"视频直拷 + 音轨转 AAC ({acodec})"
        else:
            reason = f"容器重封装 ({container_tag})"
        return CompatPlan(mode="remux_audio", reason=reason, **common)

    reason = f"{vcodec.upper()} + {acodec or container_tag} 兼容转码"
    return CompatPlan(mode="transcode_video", reason=reason, **common)


def plan_playback(
    path: str,
    cfg: Optional[Dict[str, Any]] = None,
    *,
    cache_only: bool = False,
    timeout: float = DEFAULT_PROBE_TIMEOUT_SEC,
) -> CompatPlan:
    info = probe_media(path, cfg, cache_only=cache_only, timeout=timeout)
    return decide_quest_strategy(info)


def _list_compiled_encoders(ffmpeg: str) -> set[str]:
    with _ENC_LOCK:
        cached = _COMPILED_ENC_CACHE.get(ffmpeg)
        if cached is not None:
            return set(cached)
    found: set[str] = set()
    try:
        proc = subprocess.run(
            [ffmpeg, "-nostdin", "-hide_banner", "-encoders"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=6,
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode == 0 and proc.stdout:
            for line in proc.stdout.decode("utf-8", "replace").splitlines():
                parts = line.strip().split()
                if len(parts) >= 2 and parts[0].startswith("V") and len(parts[0]) >= 6:
                    found.add(parts[1])
    except (OSError, subprocess.SubprocessError):
        found = set()
    with _ENC_LOCK:
        _COMPILED_ENC_CACHE[ffmpeg] = set(found)
    return found


def _probe_encoder_works(ffmpeg: str, encoder: str) -> bool:
    try:
        proc = subprocess.run(
            [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
             "-frames:v", "1", "-c:v", encoder, "-pix_fmt", "yuv420p", "-f", "null", "-"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            creationflags=_CREATE_NO_WINDOW,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _is_encoder_usable(ffmpeg: str, encoder: str) -> bool:
    with _ENC_LOCK:
        cached_map = _ENC_CACHE.get(ffmpeg)
        if cached_map is not None and encoder in cached_map:
            return cached_map[encoder]
    compiled = _list_compiled_encoders(ffmpeg)
    if compiled and encoder not in compiled:
        ok = False
    else:
        ok = _probe_encoder_works(ffmpeg, encoder)
    with _ENC_LOCK:
        _ENC_CACHE.setdefault(ffmpeg, {})[encoder] = ok
    return ok


def _detect_encoders(ffmpeg: str) -> Dict[str, bool]:
    return {enc: _is_encoder_usable(ffmpeg, enc) for enc in _ALL_ENCODERS}


def select_video_encoder(plan: CompatPlan, ffmpeg: str, *, allow_hw: bool = True) -> str:
    if plan.mode == "remux_audio":
        return "copy"
    need_hevc = plan.width > 4096 or plan.height > 4096
    candidates: list[str] = []
    if need_hevc:
        if allow_hw:
            candidates.extend(_HW_HEVC_ENCODERS)
            # _build_video_filter scales >4096 inputs down to <=3840x2160, so H.264 HW encoders remain valid.
            candidates.extend(_HW_H264_ENCODERS)
        candidates.extend(_SW_HEVC_ENCODERS)
        candidates.extend(_SW_H264_ENCODERS)
    else:
        if allow_hw:
            candidates.extend(_HW_H264_ENCODERS)
            candidates.append("hevc_nvenc")
        candidates.extend(_SW_H264_ENCODERS)
    for enc in candidates:
        if _is_encoder_usable(ffmpeg, enc):
            return enc
    compiled = _list_compiled_encoders(ffmpeg)
    if need_hevc and "libx265" in compiled:
        return "libx265"
    if "libx264" in compiled:
        return "libx264"
    if "libopenh264" in compiled:
        return "libopenh264"
    return "libx265" if need_hevc else "libx264"


def _fallback_encoders_for(primary: str, plan: CompatPlan, ffmpeg: str) -> list[str]:
    if primary == "copy":
        return []
    if primary in _HEVC_ENCODERS:
        pool = ("libx265", "libx264", "h264_mf", "libopenh264")
    elif primary == "h264_mf":
        pool = ("libx264", "libopenh264")
    elif primary in _HW_H264_ENCODERS:
        pool = ("libx264", "h264_mf", "libopenh264")
    elif primary == "libx264":
        pool = ("libopenh264",)
    else:
        pool = ()
    fallbacks: list[str] = []
    for enc in pool:
        if enc != primary and _is_encoder_usable(ffmpeg, enc):
            fallbacks.append(enc)
    return fallbacks


def _build_video_filter(plan: CompatPlan) -> str:
    filters: list[str] = []
    if plan.mode == "transcode_hdr":
        src_trc = plan.hdr_base_transfer or ("arib-std-b67" if plan.hdr_type == "hlg" else "smpte2084")
        if plan.width > 3840 or plan.height > 2160:
            filters.append("scale=w='min(iw,3840)':h='min(ih,2160)':force_original_aspect_ratio=decrease:force_divisible_by=2")
        filters.append(f"setparams=color_primaries=bt2020:color_trc={src_trc}:colorspace=bt2020nc")
        filters.append("zscale=t=linear:npl=100")
        filters.append("format=gbrpf32le")
        filters.append("zscale=p=bt709")
        filters.append("tonemap=tonemap=hable:desat=0")
        filters.append("zscale=t=bt709:m=bt709:r=tv")
        filters.append("format=yuv420p")
    else:
        if plan.width > 4096 or plan.height > 4096:
            filters.append("scale=w='min(iw,3840)':h='min(ih,2160)':force_original_aspect_ratio=decrease:force_divisible_by=2")
        elif (plan.width % 2 != 0) or (plan.height % 2 != 0):
            filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
        filters.append("format=yuv420p")
    return ",".join(filters)


def build_ffmpeg_command(
    src: str,
    plan: CompatPlan,
    out_dir: Path,
    ffmpeg: str,
    encoder: str,
    *,
    generation: int = 1,
) -> list[str]:
    v_map = f"0:{plan.video_stream_index}" if plan.video_stream_index >= 0 else "0:V:0"
    cmd: list[str] = [
        ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-fflags", "+genpts",
        "-i", str(src),
        "-map", v_map,
    ]
    if plan.has_audio:
        a_map = f"0:{plan.audio_stream_index}" if plan.audio_stream_index >= 0 else "0:a:0?"
        cmd.extend(["-map", a_map])
    else:
        cmd.append("-an")
    cmd.append("-sn")

    if plan.mode == "remux_audio":
        cmd.extend(["-c:v", "copy", "-avoid_negative_ts", "make_zero"])
    else:
        vf = _build_video_filter(plan)
        if vf:
            cmd.extend(["-vf", vf])
        fps = plan.fps if 5.0 <= plan.fps <= 120.0 else 30.0
        gop = max(24, min(240, int(round(fps * HLS_SEGMENT_SECONDS))))
        if plan.width >= 2560 or plan.height >= 1440:
            target_br, max_br = "18M", "28M"
        elif plan.width >= 1280 or plan.height >= 720:
            target_br, max_br = "10M", "18M"
        else:
            target_br, max_br = "6M", "12M"

        if encoder == "h264_nvenc":
            cmd.extend([
                "-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "19",
                "-b:v", "0", "-maxrate", "35M", "-bufsize", "70M",
                "-profile:v", "high", "-forced-idr", "1", "-pix_fmt", "yuv420p",
            ])
        elif encoder == "hevc_nvenc":
            cmd.extend([
                "-c:v", "hevc_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "20",
                "-b:v", "0", "-maxrate", "35M", "-bufsize", "70M",
                "-forced-idr", "1", "-pix_fmt", "yuv420p",
            ])
        elif encoder == "h264_qsv":
            cmd.extend([
                "-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "20",
                "-maxrate", "35M", "-bufsize", "70M", "-g", str(gop), "-pix_fmt", "yuv420p",
            ])
        elif encoder == "hevc_qsv":
            cmd.extend([
                "-c:v", "hevc_qsv", "-preset", "veryfast", "-global_quality", "21",
                "-maxrate", "35M", "-bufsize", "70M", "-g", str(gop), "-pix_fmt", "yuv420p",
            ])
        elif encoder == "h264_amf":
            cmd.extend([
                "-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "20", "-qp_p", "20",
                "-maxrate", "35M", "-bufsize", "70M", "-g", str(gop), "-pix_fmt", "yuv420p",
            ])
        elif encoder == "hevc_amf":
            cmd.extend([
                "-c:v", "hevc_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "21", "-qp_p", "21",
                "-maxrate", "35M", "-bufsize", "70M", "-g", str(gop), "-pix_fmt", "yuv420p",
            ])
        elif encoder == "h264_mf":
            cmd.extend([
                "-c:v", "h264_mf", "-rate_control", "quality", "-quality", "75",
                "-b:v", target_br, "-maxrate", max_br, "-g", str(gop), "-pix_fmt", "yuv420p",
            ])
        elif encoder == "hevc_mf":
            cmd.extend([
                "-c:v", "hevc_mf", "-rate_control", "quality", "-quality", "75",
                "-b:v", target_br, "-maxrate", max_br, "-g", str(gop), "-pix_fmt", "yuv420p",
            ])
        elif encoder == "libopenh264":
            cmd.extend([
                "-c:v", "libopenh264", "-b:v", target_br, "-maxrate", max_br,
                "-g", str(gop), "-pix_fmt", "yuv420p",
            ])
        elif encoder == "libx265":
            cmd.extend([
                "-c:v", "libx265", "-preset", "veryfast", "-crf", "21",
                "-pix_fmt", "yuv420p",
            ])
        else:
            cmd.extend([
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                "-maxrate", "28M", "-bufsize", "56M",
                "-profile:v", "high", "-pix_fmt", "yuv420p",
            ])
        vui_bsf = (
            "hevc_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1:video_full_range_flag=0"
            if encoder in _HEVC_ENCODERS
            else "h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1:video_full_range_flag=0"
        )
        cmd.extend([
            "-force_key_frames", f"expr:gte(t,n_forced*{HLS_SEGMENT_SECONDS})",
            "-color_primaries", "bt709", "-color_trc", "bt709",
            "-colorspace", "bt709", "-color_range", "tv",
            "-bsf:v", vui_bsf,
        ])

    if plan.has_audio:
        can_copy_audio = (
            plan.acodec in HLS_COPY_ACODECS
            and 1 <= plan.audio_channels <= 2
            and plan.mode == "remux_audio"
        )
        if can_copy_audio:
            cmd.extend(["-c:a", "copy"])
        else:
            cmd.extend([
                "-c:a", "aac", "-ac", "2", "-ar", "48000", "-b:a", "256k",
                "-af", "aresample=48000:async=1",
            ])

    seg_pattern = str(out_dir / f"g{generation}_seg_%05d.ts")
    playlist = str(out_dir / "index.m3u8")
    cmd.extend([
        "-f", "hls",
        "-hls_time", str(HLS_SEGMENT_SECONDS),
        "-hls_list_size", "0",
        "-hls_playlist_type", "event",
        "-hls_segment_type", "mpegts",
        "-hls_flags", "independent_segments+temp_file",
        "-hls_segment_filename", seg_pattern,
        playlist,
    ])
    return cmd


def _job_key(src: str, plan: CompatPlan) -> str:
    try:
        st = Path(src).stat()
        stamp = f"{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        stamp = "0:0"
    raw = (
        f"v2|{src}|{stamp}|{plan.mode}|{plan.vcodec}|{plan.acodec}|"
        f"{plan.video_stream_index}|{plan.audio_stream_index}|{plan.hdr_type}|{plan.hdr_base_transfer}"
    )
    return hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:20]


def _dir_size(path: Path) -> int:
    total = 0
    try:
        for entry in path.rglob("*"):
            if entry.is_file():
                try:
                    total += entry.stat().st_size
                except OSError:
                    continue
    except OSError:
        pass
    return total


def _protected_keys_locked(extra: Optional[set[str]] = None) -> set[str]:
    now = time.monotonic()
    for k, until in list(_SERVED_UNTIL.items()):
        if until <= now:
            _SERVED_UNTIL.pop(k, None)
    keep = {k for k, j in _JOBS.items() if not j.is_finished()}
    keep.update(_SERVED_UNTIL.keys())
    if extra:
        keep.update(extra)
    return keep


def _mark_served(key: str) -> None:
    with _JOBS_LOCK:
        _SERVED_UNTIL[key] = time.monotonic() + SERVED_PROTECTION_TTL_SEC


def _enforce_cache_and_disk(cfg: Dict[str, Any], *, keep_keys: set[str]) -> None:
    root = _compat_root()
    root.mkdir(parents=True, exist_ok=True)
    stream_cfg = cfg.get("stream") or {}
    limit_mb = _to_int(stream_cfg.get("compat_cache_mb") or stream_cfg.get("remux_cache_mb"), DEFAULT_COMPAT_CACHE_MB)
    limit_bytes = max(0, limit_mb) * 1024 * 1024

    try:
        entries = [d for d in root.iterdir() if d.is_dir() and d.name not in keep_keys]
    except OSError:
        entries = []
    entries.sort(key=lambda d: d.stat().st_mtime if d.exists() else 0)

    if limit_bytes > 0:
        total = sum(_dir_size(d) for d in root.iterdir() if d.is_dir())
        for d in entries:
            if total <= limit_bytes:
                break
            sz = _dir_size(d)
            if _recycle_inside(d, root):
                total = max(0, total - sz)

    try:
        free = shutil.disk_usage(root).free
    except OSError:
        free = MIN_FREE_DISK_BYTES
    if free < MIN_FREE_DISK_BYTES:
        for d in entries:
            if not d.exists():
                continue
            _recycle_inside(d, root)
            try:
                if shutil.disk_usage(root).free >= MIN_FREE_DISK_BYTES:
                    break
            except OSError:
                break
        try:
            if shutil.disk_usage(root).free < HARD_MIN_FREE_DISK_BYTES:
                raise CompatDiskFullError("缓存所在磁盘可用空间不足，无法启动兼容转码流")
        except OSError:
            pass


def _reap_and_preempt_jobs_locked(protected_key: str, *, selection_seq: int = 0) -> list[_CompatJob]:
    """Reap finished/idle jobs and preempt older unfinished job(s) for single-headset zapping."""
    now = time.monotonic()
    to_cancel: list[_CompatJob] = []
    for key, job in list(_JOBS.items()):
        if job.is_finished():
            _JOBS.pop(key, None)
            continue
        if key == protected_key:
            continue
        if (now - job.last_access) > IDLE_UNFINISHED_TIMEOUT_SEC:
            _JOBS.pop(key, None)
            _SERVED_UNTIL.pop(key, None)
            to_cancel.append(job)

    # Single-headset player: only a newer (or unsequenced) playback selection may preempt an active
    # unfinished transcode; late playlist refreshes from an abandoned movie never cancel a newer one.
    if protected_key not in _JOBS:
        others = [
            (key, job) for key, job in _JOBS.items()
            if key != protected_key and not job.is_finished()
            and (selection_seq == 0 or selection_seq >= job.selection_seq)
        ]
        others.sort(key=lambda item: (item[1].selection_seq, item[1].last_access))
        limit = max(0, MAX_CONCURRENT_JOBS - 1)
        while len(others) > limit:
            old_key, old_job = others.pop(0)
            _JOBS.pop(old_key, None)
            _SERVED_UNTIL.pop(old_key, None)
            to_cancel.append(old_job)
    return to_cancel


def _check_runtime_disk_guard(job: _CompatJob, cfg: Dict[str, Any]) -> bool:
    root = _compat_root()
    try:
        free = shutil.disk_usage(root).free
    except OSError:
        return True
    if free < HARD_MIN_FREE_DISK_BYTES:
        try:
            with _JOBS_LOCK:
                keep = _protected_keys_locked({job.key})
            _enforce_cache_and_disk(cfg, keep_keys=keep)
        except CompatDiskFullError:
            return False
        try:
            return shutil.disk_usage(root).free >= HARD_MIN_FREE_DISK_BYTES
        except OSError:
            return False
    return True


def _run_job(job: _CompatJob, cfg: Dict[str, Any]) -> None:
    attempts = [job.encoder]
    attempts.extend(_fallback_encoders_for(job.encoder, job.plan, job.ffmpeg))

    last_err = ""
    try:
        for attempt_idx, enc in enumerate(attempts):
            if job.cancelled:
                return
            if attempt_idx > 0:
                # Never restart or replace an already published EVENT playlist under RFC 8216.
                with job.lock:
                    if job.published:
                        break
                    job.encoder = enc
                    job.generation = _next_generation()
                job.out_dir.mkdir(parents=True, exist_ok=True)
            cmd = build_ffmpeg_command(
                job.src, job.plan, job.out_dir, job.ffmpeg, enc, generation=job.generation,
            )
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                    creationflags=_CREATE_NO_WINDOW,
                )
            except OSError as exc:
                last_err = str(exc)
                continue

            with job.lock:
                if job.cancelled:
                    _terminate_proc(proc)
                    return
                job.proc = proc
                job.status = "running"

            stderr_chunks: list[bytes] = []

            def _drain_stderr(p: subprocess.Popen) -> None:
                if p.stderr is None:
                    return
                try:
                    while True:
                        chunk = p.stderr.read(4096)
                        if not chunk:
                            break
                        if sum(len(c) for c in stderr_chunks) < 8192:
                            stderr_chunks.append(chunk)
                except OSError:
                    pass

            drainer = threading.Thread(target=_drain_stderr, args=(proc,), daemon=True)
            drainer.start()

            next_disk_check = time.monotonic() + DISK_CHECK_INTERVAL_SEC
            disk_aborted = False
            while proc.poll() is None:
                if job.cancelled:
                    _terminate_proc(proc)
                    return
                if job.has_initial_segment():
                    job.event.set()
                now = time.monotonic()
                if (now - job.last_access) > IDLE_UNFINISHED_TIMEOUT_SEC:
                    logger.info("Stopping idle unfinished compat job %s", job.key)
                    job.cancel()
                    return
                if now >= next_disk_check:
                    next_disk_check = now + DISK_CHECK_INTERVAL_SEC
                    if not _check_runtime_disk_guard(job, cfg):
                        logger.warning("Aborting compat job %s due to low disk free space", job.key)
                        disk_aborted = True
                        _terminate_proc(proc)
                        break
                time.sleep(0.08)

            drainer.join(timeout=1.0)
            rc = proc.returncode
            with job.lock:
                job.proc = None

            if job.cancelled:
                return
            if disk_aborted:
                with job.lock:
                    job.disk_full = True
                    job.status = "failed"
                    job.error = "缓存所在磁盘可用空间不足，已停止兼容流生成"
                    published = job.published
                    err_msg = job.error
                if published:
                    with _JOBS_LOCK:
                        _FAILED_PUBLISHED[(job.key, job.selection_seq)] = (
                            time.monotonic() + FAILED_PUBLISHED_TTL_SEC,
                            True,
                            err_msg,
                        )
                job.event.set()
                return
            if rc == 0 and job.playlist_path.is_file():
                try:
                    job.done_marker.write_text(
                        json.dumps({
                            "mode": job.plan.mode,
                            "encoder": enc,
                            "generation": job.generation,
                            "ts": time.time(),
                        }),
                        encoding="utf-8",
                    )
                except OSError:
                    pass
                with job.lock:
                    job.status = "done"
                job.event.set()
                try:
                    with _JOBS_LOCK:
                        keep = _protected_keys_locked({job.key})
                    _enforce_cache_and_disk(cfg, keep_keys=keep)
                except Exception:  # noqa: BLE001
                    pass
                return

            err_text = b"".join(stderr_chunks).decode("utf-8", "replace").strip()
            last_err = err_text[-400:] if err_text else f"ffmpeg exited with code {rc}"
            logger.warning("Compat job %s attempt (%s) failed: %s", job.key, enc, last_err)

        with job.lock:
            if not job.cancelled:
                job.status = "failed"
                job.error = last_err or "兼容转码失败"
                published = job.published
                err_msg = job.error
                disk_full = job.disk_full
            else:
                published = False
                err_msg = ""
                disk_full = False
        if published:
            with _JOBS_LOCK:
                _FAILED_PUBLISHED[(job.key, job.selection_seq)] = (
                    time.monotonic() + FAILED_PUBLISHED_TTL_SEC,
                    bool(disk_full),
                    err_msg,
                )
        job.event.set()
    finally:
        # Never retain finished jobs in _JOBS so cache eviction can reclaim completed dirs.
        with _JOBS_LOCK:
            if _JOBS.get(job.key) is job:
                _JOBS.pop(job.key, None)


def _playlist_ready_metrics(data: bytes) -> tuple[float, bool]:
    text = data.decode("utf-8", "ignore")
    ready = 0.0
    complete = False
    for line in text.splitlines():
        s = line.strip()
        if s == "#EXT-X-ENDLIST":
            complete = True
        else:
            m = EXTINF_RE.match(s)
            if m:
                ready += _to_float(m.group(1))
    return ready, complete


def get_compat_status(path: str, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return non-mutating generation progress for a compat HLS stream."""
    cfg = cfg if cfg is not None else config.load_config()
    plan = plan_playback(path, cfg)
    if plan.mode == "direct":
        return {
            "status": "direct",
            "complete": True,
            "ready_seconds": plan.duration,
            "total_seconds": plan.duration,
            "mode": "direct",
            "reason": "",
        }
    key = _job_key(path, plan)
    out_dir = _compat_root() / key
    playlist = out_dir / "index.m3u8"
    done_marker = out_dir / "done.json"

    with _JOBS_LOCK:
        job = _JOBS.get(key)
        if job is not None:
            job.touch()
    _mark_served(key)

    ready_seconds = 0.0
    has_endlist = False
    if playlist.is_file():
        try:
            ready_seconds, has_endlist = _playlist_ready_metrics(playlist.read_bytes())
        except OSError:
            pass
    complete = bool(done_marker.is_file() and has_endlist)
    if complete:
        status = "done"
    elif job is not None:
        status = job.status
    else:
        status = "idle"

    total_seconds = max(plan.duration, ready_seconds)
    return {
        "status": status,
        "complete": bool(complete),
        "ready_seconds": round(ready_seconds, 3),
        "total_seconds": round(total_seconds, 3),
        "mode": plan.mode,
        "reason": plan.reason,
    }


def is_compat_cached(path: str, plan: CompatPlan) -> bool:
    """Return True if a completed compat HLS cache already exists on disk (read-only check)."""
    if plan.mode == "direct":
        return False
    out_dir = _compat_root() / _job_key(path, plan)
    return (out_dir / "done.json").is_file() and (out_dir / "index.m3u8").is_file()


def ensure_compat_playlist(
    path: str,
    cfg: Optional[Dict[str, Any]] = None,
    *,
    wait_timeout: float = 15.0,
    selection_seq: int = 0,
    selection_epoch: str = "",
) -> tuple[bytes, CompatPlan]:
    """Ensure progressive compat HLS playlist is ready and return an immutable snapshot."""
    global _ACTIVE_SELECTION_SEQ
    cfg = cfg if cfg is not None else config.load_config()
    plan = plan_playback(path, cfg)
    if plan.mode == "direct":
        raise CompatStreamError("该片源支持原画直放，无需兼容流")

    key = _job_key(path, plan)
    root = _compat_root()
    out_dir = root / key
    playlist = out_dir / "index.m3u8"
    done_marker = out_dir / "done.json"

    # Fast path: completed disk cache hit (safe under AVM_READ_ONLY too, without mutating mtime).
    if done_marker.is_file() and playlist.is_file():
        try:
            data = playlist.read_bytes()
            if b"#EXT-X-ENDLIST" in data:
                _mark_served(key)
                if not config.read_only():
                    try:
                        os.utime(out_dir, None)
                    except OSError:
                        pass
                return data, plan
        except OSError:
            pass

    if config.read_only():
        raise CompatReadOnlyError("只读验证模式下禁止生成新的兼容转码缓存")

    # Pre-restart tickets from an older AVM process must never raise this process's active sequence.
    from_prior_process = bool(selection_epoch) and selection_epoch != _PROCESS_EPOCH
    effective_seq = 0 if from_prior_process else max(0, int(selection_seq or 0))

    ffmpeg, _ = _resolve_ffmpeg(cfg)
    to_cancel: list[_CompatJob] = []
    need_start = False
    with _JOBS_LOCK:
        now = time.monotonic()
        for fk, (exp, _, _) in list(_FAILED_PUBLISHED.items()):
            if exp <= now:
                _FAILED_PUBLISHED.pop(fk, None)
        failed_entry = _FAILED_PUBLISHED.get((key, effective_seq))
        if failed_entry is not None:
            _, was_disk_full, err_msg = failed_entry
            if was_disk_full:
                raise CompatDiskFullError(err_msg)
            raise CompatStreamError(err_msg)

        job = _JOBS.get(key)
        if job is not None and job.is_finished():
            _JOBS.pop(key, None)
            job = None

        if from_prior_process and _ACTIVE_SELECTION_SEQ > 0 and job is None:
            raise CompatStaleRequestError("已切换到新影片，重启前旧兼容流刷新已忽略")
        if effective_seq > 0 and effective_seq < _ACTIVE_SELECTION_SEQ and job is None:
            raise CompatStaleRequestError("已切换到新影片，旧兼容流刷新已忽略")
        if not from_prior_process and effective_seq > _ACTIVE_SELECTION_SEQ:
            _ACTIVE_SELECTION_SEQ = effective_seq

        to_cancel = _reap_and_preempt_jobs_locked(key, selection_seq=effective_seq)
        job = _JOBS.get(key)
        if job is not None and job.is_finished():
            _JOBS.pop(key, None)
            job = None
        if job is None:
            encoder = select_video_encoder(plan, ffmpeg)
            gen = _next_generation()
            job = _CompatJob(key, path, plan, out_dir, ffmpeg, encoder, gen, selection_seq=effective_seq)
            _JOBS[key] = job
            need_start = True
        else:
            if effective_seq > job.selection_seq:
                job.selection_seq = effective_seq
        job.touch()
    _mark_served(key)

    for old in to_cancel:
        old.cancel()

    if need_start:
        try:
            with _JOBS_LOCK:
                keep = _protected_keys_locked({key})
            _enforce_cache_and_disk(cfg, keep_keys=keep)
            if out_dir.exists() and not done_marker.is_file():
                _recycle_inside(out_dir, root)
            out_dir.mkdir(parents=True, exist_ok=True)
        except BaseException as exc:
            with job.lock:
                job.status = "failed"
                job.disk_full = isinstance(exc, CompatDiskFullError)
                job.error = str(exc)
            job.event.set()
            with _JOBS_LOCK:
                if _JOBS.get(key) is job:
                    _JOBS.pop(key, None)
            raise
        if not job.cancelled:
            t = threading.Thread(target=_run_job, args=(job, cfg), daemon=True, name=f"compat-{key[:8]}")
            t.start()

    deadline = time.monotonic() + max(1.0, wait_timeout)
    while time.monotonic() < deadline:
        job.touch()
        _mark_served(key)
        snap = job.read_playlist_snapshot() if job.has_initial_segment() else None
        # Linearize first-publication against terminal failed/cancelled transitions under job.lock
        # so an already-failed job can never publish a snapshot with an empty _FAILED_PUBLISHED entry.
        with job.lock:
            status = job.status
            disk_full = job.disk_full
            err_msg = job.error
            if status in ("starting", "running", "done") and snap:
                job.published = True
                return snap, plan
        if status == "failed":
            if disk_full:
                raise CompatDiskFullError(err_msg or "磁盘空间不足")
            raise CompatStreamError(err_msg or "兼容转码失败")
        if status == "cancelled":
            raise CompatStreamError("兼容转码已取消")
        job.event.wait(timeout=0.1)

    raise CompatStreamError("兼容流起播超时")


def resolve_compat_segment(path: str, segment: str, cfg: Optional[Dict[str, Any]] = None, *, wait_timeout: float = 5.0) -> Path:
    """Resolve and validate a single compat HLS segment belonging to `path`."""
    if not SEGMENT_NAME_RE.match(segment or ""):
        raise ValueError("非法的分片文件名")
    cfg = cfg if cfg is not None else config.load_config()
    plan = plan_playback(path, cfg)
    if plan.mode == "direct":
        raise FileNotFoundError("非兼容流媒体")
    key = _job_key(path, plan)
    out_dir = _compat_root() / key
    seg_path = out_dir / segment

    with _JOBS_LOCK:
        job = _JOBS.get(key)
        if job is not None:
            job.touch()
    _mark_served(key)

    deadline = time.monotonic() + max(0.5, wait_timeout)
    while True:
        if seg_path.is_file():
            try:
                if seg_path.stat().st_size > 0:
                    return seg_path
            except OSError:
                pass
        if config.read_only() or job is None or job.is_finished() or time.monotonic() >= deadline:
            break
        time.sleep(0.05)

    if seg_path.is_file():
        return seg_path
    raise FileNotFoundError(f"分片尚不可用: {segment}")


def shutdown() -> None:
    """Terminate all active compat FFmpeg processes cleanly on server shutdown."""
    global _ACTIVE_SELECTION_SEQ
    with _JOBS_LOCK:
        jobs = list(_JOBS.values())
        _JOBS.clear()
        _SERVED_UNTIL.clear()
        _FAILED_PUBLISHED.clear()
        _ACTIVE_SELECTION_SEQ = 0
    for job in jobs:
        job.cancel()


atexit.register(shutdown)
