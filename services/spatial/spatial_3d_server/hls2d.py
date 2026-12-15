"""Zero-transcode 2D HLS-fMP4 (`sidx` byte-range) builder, fMP4 duration patcher, and 2D seekable cache."""

from __future__ import annotations

import hashlib
import logging
import math
import re
import secrets
import struct
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Protocol

from .cache_manager import DEFAULT_MIN_DOWNLOAD_FREE_BYTES, ensure_disk_headroom
from .recycle import recycle_inside_cache

logger = logging.getLogger(__name__)

_QUALITY_ALIASES: dict[str, int] = {
    "8k": 4320,
    "4320p": 4320,
    "4320": 4320,
    "4k": 2160,
    "2160p": 2160,
    "2160": 2160,
    "2k": 1440,
    "1440p": 1440,
    "1440": 1440,
    "1080p": 1080,
    "1080": 1080,
    "720p": 720,
    "720": 720,
    "480p": 480,
    "480": 480,
    "360p": 360,
    "360": 360,
}


def parse_quality_height(quality: str | None = None, max_height: int | None = None) -> int | None:
    """Parse optional `quality` (e.g. '4k', '1440p', '1080p', 'auto') or `max_height` into pixel height."""
    if max_height is not None and int(max_height) > 0:
        return int(max_height)
    raw = (quality or "").strip().lower()
    if not raw or raw in {"auto", "best", "default"}:
        return None
    if raw in _QUALITY_ALIASES:
        return _QUALITY_ALIASES[raw]
    m = re.search(r"(\d{3,4})", raw)
    if m:
        val = int(m.group(1))
        if 144 <= val <= 4320:
            return val
    return None


def quality_tier_id(height: int) -> str:
    if height >= 4320:
        return "4320p"
    if height >= 2160:
        return "2160p"
    if height >= 1440:
        return "1440p"
    if height >= 1080:
        return "1080p"
    if height >= 720:
        return "720p"
    if height >= 480:
        return "480p"
    if height >= 360:
        return "360p"
    return f"{max(144, int(height))}p"


def format_quality_label(height: int, fps: float | int | None = None) -> str:
    base = (
        "8K" if height >= 4320
        else "4K" if height >= 2160
        else "2K" if height >= 1440
        else f"{height}P"
    )
    fps_val = int(round(float(fps or 0)))
    if fps_val >= 48:
        return f"{base} {fps_val}fps"
    return base


def _iter_mp4_boxes(buf: bytes, start: int = 0, end: int | None = None):
    """Yield `(box_start, header_size, box_end, box_type)` for top-level ISO-BMFF boxes."""
    limit = len(buf) if end is None else min(len(buf), end)
    pos = start
    while pos + 8 <= limit:
        size32, box_type = struct.unpack_from(">I4s", buf, pos)
        header = 8
        if size32 == 1:
            if pos + 16 > limit:
                break
            size = struct.unpack_from(">Q", buf, pos + 8)[0]
            header = 16
        elif size32 == 0:
            size = limit - pos
        else:
            size = size32
        if size < header or pos + size > limit:
            break
        yield pos, header, pos + size, box_type
        pos += size


def parse_mp4_sidx(buf: bytes, sidx_file_offset: int = 0) -> list[tuple[int, int, float]]:
    """Parse an ISO-BMFF `sidx` box into `[(byte_offset, byte_length, duration_seconds), ...]`."""
    if len(buf) < 32:
        return []
    box_start = 0
    size32, box_type = struct.unpack_from(">I4s", buf, 0)
    header = 8
    if size32 == 1 and len(buf) >= 16:
        box_size = struct.unpack_from(">Q", buf, 8)[0]
        header = 16
    else:
        box_size = size32
    if box_type != b"sidx" or box_size < 32 or box_size > len(buf):
        return []

    pos = box_start + header
    version = buf[pos]
    pos += 4  # version + flags
    _ref_id, timescale = struct.unpack_from(">II", buf, pos)
    pos += 8
    if timescale == 0:
        return []
    if version == 0:
        if pos + 8 > box_size:
            return []
        _ept, first_offset = struct.unpack_from(">II", buf, pos)
        pos += 8
    else:
        if pos + 16 > box_size:
            return []
        _ept, first_offset = struct.unpack_from(">QQ", buf, pos)
        pos += 16
    if pos + 4 > box_size:
        return []
    _reserved, ref_count = struct.unpack_from(">HH", buf, pos)
    pos += 4

    segments: list[tuple[int, int, float]] = []
    cur_offset = sidx_file_offset + box_size + first_offset
    for _ in range(ref_count):
        if pos + 12 > box_size:
            break
        w0, sub_dur, _w2 = struct.unpack_from(">III", buf, pos)
        pos += 12
        ref_type = (w0 >> 31) & 1
        ref_size = w0 & 0x7FFFFFFF
        if ref_type == 0 and ref_size > 0 and sub_dur > 0:
            segments.append((cur_offset, ref_size, sub_dur / float(timescale)))
        cur_offset += ref_size
    return segments


def parse_range_tuple(spec: str | dict[str, Any] | None) -> tuple[int, int] | None:
    """Parse `'0-1081'` or `{'start': '0', 'end': '1081'}` into inclusive `(start, end)` ints."""
    if not spec:
        return None
    if isinstance(spec, dict):
        try:
            s = int(spec.get("start"))
            e = int(spec.get("end"))
            if 0 <= s <= e:
                return (s, e)
        except (TypeError, ValueError):
            return None
    if isinstance(spec, str):
        m = re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", spec)
        if m:
            s, e = int(m.group(1)), int(m.group(2))
            if 0 <= s <= e:
                return (s, e)
    return None


def probe_mp4_sidx_segments(
    fetch_range: Callable[[int, int], bytes],
    *,
    init_range: tuple[int, int] | None = None,
    index_range: tuple[int, int] | None = None,
) -> tuple[tuple[int, int], list[tuple[int, int, float]]] | None:
    """
    Locate the MP4 init segment `(init_start, init_len)` and `sidx` media segments via 1-2 tiny Range fetches.
    Returns `((init_start, init_len), segments)` or `None` if the track is not a `sidx`-indexed fMP4.
    """
    if init_range and index_range:
        sidx_start, sidx_end = index_range
        sidx_bytes = fetch_range(sidx_start, sidx_end)
        segs = parse_mp4_sidx(sidx_bytes, sidx_file_offset=sidx_start)
        if segs:
            return ((init_range[0], init_range[1] - init_range[0] + 1), segs)

    # Scan the opening 16 KB to find ftyp + moov + sidx automatically (works for YouTube mp4_dash).
    head = fetch_range(0, 16383)
    if len(head) < 32:
        return None
    pos = 0
    init_end = 0
    sidx_start: int | None = None
    sidx_size: int | None = None
    while pos + 8 <= len(head):
        size32, box_type = struct.unpack_from(">I4s", head, pos)
        header = 8
        if size32 == 1 and pos + 16 <= len(head):
            size = struct.unpack_from(">Q", head, pos + 8)[0]
            header = 16
        else:
            size = size32
        if size < header:
            break
        if box_type in {b"ftyp", b"moov"}:
            init_end = pos + size
        elif box_type == b"sidx":
            sidx_start = pos
            sidx_size = size
            break
        elif box_type in {b"moof", b"mdat"}:
            break
        pos += size

    if init_end <= 0 or sidx_start is None or sidx_size is None or sidx_size > 2 * 1024 * 1024:
        return None

    if sidx_start + sidx_size <= len(head):
        sidx_bytes = head[sidx_start : sidx_start + sidx_size]
    else:
        sidx_bytes = fetch_range(sidx_start, sidx_start + sidx_size - 1)
    segs = parse_mp4_sidx(sidx_bytes, sidx_file_offset=sidx_start)
    if not segs:
        return None
    return ((0, init_end), segs)


def build_hls_media_playlist(
    track_uri: str,
    init_start: int,
    init_len: int,
    segments: list[tuple[int, int, float]],
) -> str:
    """Build a spec-compliant HLS v7 fMP4 VOD media playlist using `#EXT-X-BYTERANGE`."""
    if not segments:
        raise ValueError("Cannot build HLS playlist without segments")
    target_dur = max(1, int(math.ceil(max(dur for _, _, dur in segments))))
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:7",
        f"#EXT-X-TARGETDURATION:{target_dur}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:VOD",
        "#EXT-X-INDEPENDENT-SEGMENTS",
        f'#EXT-X-MAP:URI="{track_uri}",BYTERANGE="{init_len}@{init_start}"',
    ]
    for offset, length, dur in segments:
        lines.append(f"#EXTINF:{dur:.6f},")
        lines.append(f"#EXT-X-BYTERANGE:{length}@{offset}")
        lines.append(track_uri)
    lines.append("#EXT-X-ENDLIST")
    return "\n".join(lines) + "\n"


def build_hls_master_playlist(
    *,
    video_playlist_uri: str,
    bandwidth: int,
    width: int,
    height: int,
    fps: float | None = None,
    video_codecs: str = "",
    audio_playlist_uri: str | None = None,
    audio_codecs: str = "",
) -> str:
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:7",
        "#EXT-X-INDEPENDENT-SEGMENTS",
    ]
    audio_attr = ""
    if audio_playlist_uri:
        lines.append(
            f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="Default",DEFAULT=YES,AUTOSELECT=YES,URI="{audio_playlist_uri}"'
        )
        audio_attr = ',AUDIO="aud"'

    codecs = ",".join(c for c in (video_codecs.strip(), audio_codecs.strip() if audio_playlist_uri else "") if c)
    attrs = [f"BANDWIDTH={max(256000, int(bandwidth or 2500000))}"]
    if width > 0 and height > 0:
        attrs.append(f"RESOLUTION={width}x{height}")
    if fps and fps > 0:
        attrs.append(f"FRAME-RATE={fps:.3f}")
    if codecs:
        attrs.append(f'CODECS="{codecs}"')
    lines.append(f"#EXT-X-STREAM-INF:{','.join(attrs)}{audio_attr}")
    lines.append(video_playlist_uri)
    return "\n".join(lines) + "\n"


def patch_fmp4_moov_duration(initial_chunk: bytes, duration_seconds: float) -> bytes:
    """
    Patch `mvhd` and inject/update `mvex/mehd` inside the opening `ftyp+moov` chunk of a fragmented MP4
    so Media3 ExoPlayer immediately knows total duration (`getDuration() > 0`) on live fMP4 streams.
    Returns `initial_chunk` unchanged if duration is non-positive or `moov` is not completely present.
    """
    if not initial_chunk or duration_seconds <= 0 or not math.isfinite(duration_seconds):
        return initial_chunk

    moov_span: tuple[int, int, int] | None = None
    for b_start, b_hdr, b_end, b_type in _iter_mp4_boxes(initial_chunk):
        if b_type == b"moov":
            moov_span = (b_start, b_hdr, b_end)
            break
    if moov_span is None:
        return initial_chunk

    moov_start, moov_hdr, moov_end = moov_span
    if moov_hdr != 8:
        return initial_chunk

    moov_body = bytearray(initial_chunk[moov_start + 8 : moov_end])
    mvhd_timescale = 1000
    mvex_span: tuple[int, int] | None = None

    for c_start, c_hdr, c_end, c_type in _iter_mp4_boxes(bytes(moov_body)):
        if c_type == b"mvhd" and c_hdr == 8 and c_end - c_start >= 28:
            ver = moov_body[c_start + 8]
            if ver == 0 and c_end - c_start >= 28:
                mvhd_timescale = struct.unpack_from(">I", moov_body, c_start + 20)[0] or 1000
                dur_units = min(0xFFFFFFFE, max(1, int(round(duration_seconds * mvhd_timescale))))
                struct.pack_into(">I", moov_body, c_start + 24, dur_units)
            elif ver == 1 and c_end - c_start >= 40:
                mvhd_timescale = struct.unpack_from(">I", moov_body, c_start + 28)[0] or 1000
                dur_units = max(1, int(round(duration_seconds * mvhd_timescale)))
                struct.pack_into(">Q", moov_body, c_start + 32, dur_units)
        elif c_type == b"mvex" and c_hdr == 8:
            mvex_span = (c_start, c_end)

    if mvex_span is not None:
        mv_start, mv_end = mvex_span
        mv_body = bytearray(moov_body[mv_start + 8 : mv_end])
        mehd_units = max(1, int(round(duration_seconds * mvhd_timescale)))
        mehd_box = struct.pack(">I4sIQ", 20, b"mehd", 0x01000000, mehd_units)
        existing_mehd = None
        for m_start, _m_hdr, m_end, m_type in _iter_mp4_boxes(bytes(mv_body)):
            if m_type == b"mehd":
                existing_mehd = (m_start, m_end)
                break
        if existing_mehd is not None:
            new_mv_body = bytes(mv_body[: existing_mehd[0]]) + mehd_box + bytes(mv_body[existing_mehd[1] :])
        else:
            new_mv_body = mehd_box + bytes(mv_body)
        new_mvex = struct.pack(">I4s", 8 + len(new_mv_body), b"mvex") + new_mv_body
        moov_body = bytearray(bytes(moov_body[:mv_start]) + new_mvex + bytes(moov_body[mv_end:]))

    new_moov = struct.pack(">I4s", 8 + len(moov_body), b"moov") + bytes(moov_body)
    return initial_chunk[:moov_start] + new_moov + initial_chunk[moov_end:]


@dataclass
class Hls2DSession:
    sid: str
    source: str
    uri: str
    height: int
    label: str
    codec: str
    master_m3u8: str
    video_m3u8: str
    audio_m3u8: str | None
    video_urls: list[str]
    audio_urls: list[str]
    headers: dict[str, str]
    proxies: dict[str, str] | None = None
    allowed_origins: set[str] | None = None
    origin: str = ""
    created_at: float = field(default_factory=time.monotonic)
    last_access_at: float = field(default_factory=time.monotonic)
    refresh_lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)


class Hls2DSessionStore:
    """In-memory TTL registry for active zero-transcode 2D HLS-fMP4 sessions."""

    def __init__(
        self,
        ttl_seconds: float = 900.0,
        max_sessions: int = 64,
        max_age_seconds: float | None = None,  # Accepted for callers using the former absolute age limit.
    ) -> None:
        self._ttl = ttl_seconds
        self._max = max_sessions
        self._lock = threading.Lock()
        self._sessions: dict[str, Hls2DSession] = {}
        self._by_key: dict[tuple[str, str, int | None], str] = {}
        self._generation = 0

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    def _prune_locked(self, now: float) -> None:
        expired = [
            sid
            for sid, sess in self._sessions.items()
            if now - sess.last_access_at > self._ttl
        ]
        for sid in expired:
            self._sessions.pop(sid, None)
        if expired:
            self._by_key = {k: v for k, v in self._by_key.items() if v in self._sessions}
        while len(self._sessions) > self._max:
            oldest_sid = min(self._sessions, key=lambda s: self._sessions[s].last_access_at)
            self._sessions.pop(oldest_sid, None)
            self._by_key = {k: v for k, v in self._by_key.items() if v != oldest_sid}

    def get(self, sid: str) -> Hls2DSession | None:
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            sess = self._sessions.get(sid)
            if sess is not None:
                sess.last_access_at = now
            return sess

    def get_by_key(self, source: str, uri: str, max_height: int | None) -> Hls2DSession | None:
        now = time.monotonic()
        with self._lock:
            self._prune_locked(now)
            sid = self._by_key.get((source, uri, max_height))
            if not sid:
                return None
            sess = self._sessions.get(sid)
            if sess is not None:
                sess.last_access_at = now
            return sess

    def put(
        self,
        key: tuple[str, str, int | None],
        session: Hls2DSession,
        *,
        expected_generation: int | None = None,
    ) -> Hls2DSession | None:
        now = time.monotonic()
        with self._lock:
            if expected_generation is not None and expected_generation != self._generation:
                return None
            session.last_access_at = now
            self._sessions[session.sid] = session
            self._by_key[key] = session.sid
            self._prune_locked(now)
            return session

    def invalidate(self, sid: str) -> None:
        with self._lock:
            self._sessions.pop(sid, None)
            self._by_key = {k: v for k, v in self._by_key.items() if v != sid}

    def clear(self) -> int:
        with self._lock:
            self._generation += 1
            count = len(self._sessions)
            self._sessions.clear()
            self._by_key.clear()
            return count

    @staticmethod
    def new_sid() -> str:
        return secrets.token_urlsafe(12)


class PreviewIndex(Protocol):
    def preview_entries(self) -> dict[str, tuple[float, int]]: ...
    def preview_committed(self, name: str, size: int, mtime: float) -> None: ...
    def previews_removed(self, names: list[str]) -> int: ...


class Preview2DCache:
    """Lightweight LRU + TTL disk cache for fast seekable 2D MP4 streams (kept under `cache_dir/_preview2d`)."""

    def __init__(
        self,
        cache_dir: Path,
        max_bytes: int = 2 * 1024**3,
        ttl_seconds: float = 7200.0,
        staging_ttl_seconds: float = 600.0,
        index: PreviewIndex | None = None,
    ) -> None:
        self.root = (cache_dir / "_preview2d").resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._index = index
        self.max_bytes = max(128 * 1024 * 1024, int(max_bytes))
        self.ttl_seconds = max(0.0, float(ttl_seconds))
        self.staging_ttl_seconds = max(30.0, float(staging_ttl_seconds))
        self._lock = threading.Lock()
        self._evict_lock = threading.Lock()
        self._key_locks: dict[str, threading.Lock] = {}
        with self._evict_lock:
            self._cleanup_stale_staging_locked(time.time())

    def has_entry(self, key: str) -> bool:
        path = self.path_for(key)
        try:
            return path.is_file() and path.stat().st_size > 1024
        except OSError:
            return False

    def open_tee(self, key: str | None, ffmpeg: str) -> "PreviewTee | None":
        """Write-through tee for a live fragmented-MP4 response; promoted into the cache on clean EOF."""
        if not key or self.has_entry(key):
            return None
        try:
            return PreviewTee(self, key, ffmpeg)
        except OSError as exc:
            logger.debug("2D preview tee unavailable for %s: %s", key, exc)
            return None

    def key_for(self, source: str, uri: str, max_height: int | None, auth_scope: str = "") -> str:
        raw_str = f"{source}|{uri}|{max_height or 0}" if not auth_scope else f"{source}|{auth_scope}|{uri}|{max_height or 0}"
        return hashlib.sha1(raw_str.encode("utf-8")).hexdigest()[:20]

    def path_for(self, key: str) -> Path:
        return self.root / f"{key}.mp4"

    def lock_for(self, key: str) -> threading.Lock:
        with self._lock:
            if len(self._key_locks) > 256:
                stale_keys = [k for k, lk in self._key_locks.items() if k != key and not lk.locked()]
                for k in stale_keys[: len(stale_keys) // 2 + 1]:
                    self._key_locks.pop(k, None)
            lk = self._key_locks.get(key)
            if lk is None:
                lk = threading.Lock()
                self._key_locks[key] = lk
            return lk

    def get_existing(self, source: str, uri: str, max_height: int | None, auth_scope: str = "") -> Path | None:
        path = self.path_for(self.key_for(source, uri, max_height, auth_scope=auth_scope))
        try:
            st = path.stat()
        except OSError:
            return None
        if not path.is_file() or st.st_size <= 1024:
            return None
        if self.ttl_seconds > 0 and (time.time() - st.st_mtime) > self.ttl_seconds:
            with self._evict_lock:
                self._expire(path)
            return None
        try:
            path.touch()
            if self._index:
                self._index.preview_committed(path.name, st.st_size, time.time())
        except OSError:
            pass
        return path

    def total_usage_bytes(self) -> int:
        if self._index:
            return sum(size for _, size in self._index.preview_entries().values())
        total = 0
        for p in self.root.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    continue
        return total

    def _expire(self, path: Path) -> bool:
        removed = self._safe_recycle(path)
        if removed and self._index:
            self._index.previews_removed([path.name])
        return removed

    def _entries(self, keep: Path | None) -> dict[str, tuple[float, int]]:
        if self._index:
            # Only the newly promoted file needs probing. HTTP requests never
            # rescan every existing preview to decide whether to evict one.
            if keep is not None:
                info = keep.stat()
                self._index.preview_committed(keep.name, info.st_size, info.st_mtime)
            return self._index.preview_entries()
        entries = {}
        for path in self.root.glob("*.mp4"):
            try:
                info = path.stat()
                entries[path.name] = (info.st_mtime, info.st_size)
            except OSError:
                continue
        return entries

    def _safe_recycle(self, target: Path) -> bool:
        for attempt in range(2):
            try:
                return recycle_inside_cache(target, self.root)
            except OSError as exc:
                if attempt == 1:
                    logger.warning("Skipping locked 2D preview cache entry %s: %s", target.name, exc)
                    return False
                time.sleep(0.1)
        return False

    def _cleanup_stale_staging_locked(self, now: float) -> int:
        removed = 0
        for child in list(self.root.iterdir()):
            if not (child.name.startswith((".bilibili-", ".youtube-", ".tee-")) or child.name.endswith(".tmp")):
                continue
            try:
                age = now - child.stat().st_mtime
            except OSError:
                continue
            if age < self.staging_ttl_seconds:
                continue
            if self._safe_recycle(child):
                removed += 1
        return removed

    def enforce_quota(self, keep: Path | None = None, target_max_bytes: int | None = None) -> int:
        keep_resolved = keep.resolve() if keep is not None else None
        limit = self.max_bytes if target_max_bytes is None else max(0, int(target_max_bytes))
        now = time.time()
        with self._evict_lock:
            evicted = 0 if self._index else self._cleanup_stale_staging_locked(now)
            files: list[tuple[float, int, Path]] = []
            total = 0
            for name, (mtime, size) in self._entries(keep_resolved).items():
                p = self.root / name
                if p != keep_resolved and self.ttl_seconds > 0 and (now - mtime) > self.ttl_seconds:
                    if self._expire(p):
                        evicted += 1
                        continue
                total += size
                files.append((mtime, size, p))
            if total <= limit:
                return evicted
            files.sort(key=lambda item: item[0])
            for _mtime, sz, p in files:
                if total <= limit:
                    break
                if p == keep_resolved:
                    continue
                if self._expire(p):
                    total -= sz
                    evicted += 1
            return evicted

    def clear_all(self) -> list[str]:
        removed: list[str] = []
        with self._evict_lock:
            if self._index is None:
                self._cleanup_stale_staging_locked(time.time())
            for p in sorted(self.root.glob("*.mp4")):
                if self._safe_recycle(p):
                    removed.append(p.name)
        return removed


class PreviewTee:
    """Write-through copy of a live fragmented-MP4 2D response.

    Every byte sent to the player is appended to a hidden `.tee-*.tmp` file. When the live stream reaches a
    clean EOF the file is losslessly remuxed (`+faststart`) into the 2D cache, so re-opening the same video
    is served by FileResponse with instant start and full Range seeking. Partial streams are discarded.
    """

    MIN_BYTES = 64 * 1024

    def __init__(self, cache: Preview2DCache, key: str, ffmpeg: str) -> None:
        self.cache = cache
        self.key = key
        self.ffmpeg = ffmpeg
        self.path = cache.root / f".tee-{key}-{secrets.token_hex(4)}.tmp"
        self.limit = max(64 * 1024 * 1024, cache.max_bytes // 2)
        self.bytes = 0
        self._next_disk_check = 4 * 1024 * 1024
        self._lock = threading.Lock()
        try:
            ensure_disk_headroom(cache.root, DEFAULT_MIN_DOWNLOAD_FREE_BYTES)
            self._fp = self.path.open("wb")
            self._done = False
        except OSError as exc:
            logger.info("Skipping 2D preview disk tee due to low disk space: %s", exc)
            self._fp = None
            self._done = True

    def write(self, chunk: bytes) -> None:
        with self._lock:
            if self._done or self._fp is None:
                return
            if self.bytes + len(chunk) > self.limit:
                self._close_locked()
                self._done = True
                self.cache._safe_recycle(self.path)
                return
            try:
                if self.bytes + len(chunk) >= self._next_disk_check:
                    ensure_disk_headroom(self.cache.root, DEFAULT_MIN_DOWNLOAD_FREE_BYTES)
                    self._next_disk_check = self.bytes + len(chunk) + 4 * 1024 * 1024
                self._fp.write(chunk)
                self.bytes += len(chunk)
            except OSError as exc:
                logger.info("Stopping 2D preview disk tee on write/space error: %s", exc)
                self._close_locked()
                self._done = True
                self.cache._safe_recycle(self.path)
                return

    def _close_locked(self) -> None:
        if self._fp is not None:
            try:
                self._fp.close()
            except OSError:
                pass
            self._fp = None

    def abort(self) -> None:
        self.finish(False)

    def finish(self, completed: bool) -> None:
        with self._lock:
            if self._done:
                return
            self._done = True
            self._close_locked()
            keep = completed and self.bytes >= self.MIN_BYTES
        if not keep:
            self.cache._safe_recycle(self.path)
            return
        threading.Thread(target=self._promote, name="preview2d-tee", daemon=True).start()

    def _promote(self) -> None:
        dest = self.cache.path_for(self.key)
        stage = self.cache.root / f".tee-{self.key}-{secrets.token_hex(4)}-fs.tmp"
        try:
            with self.cache.lock_for(self.key):
                if self.cache.has_entry(self.key):
                    return
                need = self.path.stat().st_size if self.path.exists() else 0
                ensure_disk_headroom(self.cache.root, DEFAULT_MIN_DOWNLOAD_FREE_BYTES, extra_needed=need)
                res = subprocess.run(
                    [self.ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(self.path),
                     "-map", "0", "-c", "copy", "-movflags", "+faststart", "-f", "mp4", str(stage)],
                    capture_output=True,
                    timeout=180,
                )
                if res.returncode != 0 or not stage.is_file() or stage.stat().st_size <= 1024:
                    logger.warning("2D preview tee remux failed for %s", self.key)
                    return
                stage.replace(dest)
            self.cache.enforce_quota(keep=dest)
            logger.info("2D preview cache written-through: %s (%.1f MB)", dest.name, dest.stat().st_size / 1e6)
        except Exception as exc:
            logger.warning("2D preview tee promote failed for %s: %s", self.key, exc)
        finally:
            for leftover in (stage, self.path):
                if leftover.exists():
                    self.cache._safe_recycle(leftover)
