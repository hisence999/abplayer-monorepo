from __future__ import annotations

import abc
import base64
import json
import os
import re
import sqlite3
import subprocess
from contextlib import closing
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from uuid import UUID

from .config import avm_db_path
from . import bili_http
from .models import AvmFileKey, SourceKind

_AVM_QUEST_TICKET_RE = re.compile(r"/api/quest/media/([A-Za-z0-9_-]+)\.[a-f0-9]{64}$", re.IGNORECASE)
_AVM_STREAM_ID_RE = re.compile(r"/api/stream/(\d+)$", re.IGNORECASE)
_AVM_URI_RE = re.compile(r"avm:(?://)?(?:movie/)?(\d+)(?::(\d+))?", re.IGNORECASE)
_SPATIAL_MEDIA_ID_RE = re.compile(r"/api/spatial/media/([a-f0-9]{8,32})(?:/|$)", re.IGNORECASE)


def _library_id(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT value FROM meta WHERE key = 'library_id'").fetchone()
    return str(UUID(str(row[0]))) if row else ""


def _library_matches(actual: str) -> bool:
    expected = os.getenv("SPATIAL_AVM_LIBRARY_ID", "").strip().lower()
    return bool(actual and actual == expected)


def avm_identity() -> tuple[str, str, bool]:
    """Open only the configured database. Never initialize a missing AVM library."""
    path = avm_db_path().absolute()
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.25)) as conn:
            actual = _library_id(conn)
    except (sqlite3.Error, OSError, ValueError):
        actual = ""
    return str(path), actual, _library_matches(actual)


def parse_avm_uri(raw_uri: str) -> AvmFileKey | None:
    path = (raw_uri or "").strip().partition("?")[0].partition("#")[0].rstrip("/")
    match = _AVM_URI_RE.fullmatch(path)
    if match:
        return AvmFileKey(int(match[1]), int(match[2]) if match[2] else None)
    match = _AVM_STREAM_ID_RE.search(path)
    if match:
        return AvmFileKey(int(match[1]))
    ticket = _AVM_QUEST_TICKET_RE.search(path)
    if ticket:
        payload_b64 = ticket[1]
        try:
            padded = payload_b64 + "=" * (-len(payload_b64) % 4)
            data = json.loads(base64.urlsafe_b64decode(padded))
            if isinstance(data, dict) and type(data.get("movie")) is int:
                if "file" not in data or type(data["file"]) is int:
                    return AvmFileKey(data["movie"], data.get("file"))
        except ValueError:
            pass
    return None


@dataclass(frozen=True)
class AvmLocalFile:
    key: AvmFileKey
    path: Path
    title: str


def registered_file(path: Path) -> Path | None:
    """A recorded path may not be redirected by a later symlink or junction."""
    try:
        if path.is_absolute() and path.resolve(strict=True) == path and path.is_file():
            return path
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def is_avm_path(path: Path) -> bool:
    try:
        with closing(sqlite3.connect(avm_db_path().absolute().as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
            conn.execute("BEGIN")
            if os.getenv("SPATIAL_AVM_LIBRARY_ID") and not _library_matches(_library_id(conn)):
                return False
            return any(Path(row[0]) == path for row in conn.execute(
                "SELECT path FROM movie_files WHERE missing = 0 AND path = ? COLLATE NOCASE", (str(path),)))
    except (sqlite3.Error, OSError, ValueError):
        return False


def lookup_photo(photo_id: int, library: str) -> Path | None:
    """Resolve only a current photo grant in the managed library, never a video ID or a URL."""
    if not 0 < photo_id < 2**31 or not _library_matches(library):
        return None
    try:
        uri = avm_db_path().absolute().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
            conn.execute("BEGIN")
            if _library_id(conn) != library:
                return None
            row = conn.execute(
                "SELECT e.path,r.path,e.size,e.mtime_ns FROM photo_entries e JOIN photo_roots r "
                "ON r.id=e.root_id WHERE e.id=? AND e.folder_id IS NULL", (photo_id,)).fetchone()
        if row:
            path, root = Path(row[0]), Path(row[1])
            if (path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
                    and path.is_relative_to(root) and registered_file(path)):
                info = path.stat()
                if (info.st_size, info.st_mtime_ns) == row[2:]:
                    return path
    except (sqlite3.Error, OSError, ValueError):
        pass
    return None


def _shared_pc_file(conn: sqlite3.Connection, key: AvmFileKey) -> AvmLocalFile | None:
    # PC handles live outside movie_files. Never accept a bare path or
    # substitute an AVM movie of the same number after a share was removed.
    if key.file_id != key.movie_id or key.file_id >= 1 << 31:
        return None
    row = conn.execute(
        "SELECT e.path, e.size, e.mtime_ns, r.path AS root FROM pc_entries e "
        "JOIN pc_roots r ON r.id=e.root_id WHERE e.id=? AND e.folder_id IS NULL",
        (key.file_id - (1 << 30),)).fetchone()
    if row:
        path, root = Path(row["path"]), Path(row["root"])
        if path.is_relative_to(root) and registered_file(path):
            info = path.stat()
            if (info.st_size, info.st_mtime_ns) == (row["size"], row["mtime_ns"]):
                return AvmLocalFile(key, path, path.name)
    return None


def lookup_avm_file(key: AvmFileKey, *, legacy_single_file: bool = False) -> AvmLocalFile | None:
    query = ("SELECT mf.id, mf.path, mf.filename, m.title, m.code "
             "FROM movie_files mf LEFT JOIN movies m ON m.id = mf.movie_id "
             "WHERE mf.movie_id = ? AND mf.missing = 0 ")
    try:
        db_uri = avm_db_path().absolute().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(db_uri, uri=True, timeout=2.0)) as conn:
            conn.row_factory = sqlite3.Row
            # Check the managed binding and resolve the media in the same SQLite snapshot.
            conn.execute("BEGIN")
            if os.getenv("SPATIAL_AVM_LIBRARY_ID") and not _library_matches(_library_id(conn)):
                return None
            if key.movie_id >= 1 << 30:
                return _shared_pc_file(conn, key)
            if key.file_id is not None:
                row = conn.execute(query + "AND mf.id = ?", (key.movie_id, key.file_id)).fetchone()
            else:
                if legacy_single_file:
                    # Old movie-only job.json did not record which version/part was rendered.
                    count = conn.execute(
                        "SELECT COUNT(*) FROM movie_files WHERE movie_id = ?", (key.movie_id,)
                    ).fetchone()[0]
                    if count > 1:
                        return None
                columns = {r["name"] for r in conn.execute("PRAGMA table_info(movie_files)")}
                order = "mf.id ASC"
                if {"preferred", "part", "size"} <= columns:
                    order = "mf.preferred DESC, mf.part ASC, mf.size DESC, mf.id ASC"
                row = conn.execute(query + "ORDER BY " + order + " LIMIT 1", (key.movie_id,)).fetchone()
            if row is None or not row["path"]:
                return None
            path = Path(row["path"])
            if registered_file(path):
                return AvmLocalFile(AvmFileKey(key.movie_id, row["id"]), path,
                                    str(row["title"] or row["code"] or row["filename"] or path.stem).strip())
    except (sqlite3.Error, OSError, ValueError, OverflowError):
        return None
    return None


def resolve_avm_local_file(raw_uri: str) -> tuple[Path | None, str | None]:
    key = parse_avm_uri(raw_uri)
    file = lookup_avm_file(key) if key else None
    return (file.path, file.title) if file else (None, None)


def unwrap_spatial_stream_uri(raw_uri: str, cache_dir: Path | None = None) -> tuple[str, str | None]:
    """
    If `raw_uri` is a `:8790` 2D stream proxy URL (`/api/spatial/stream2d?source=...&uri=...`)
    or an existing `:8790` media asset URL (`/api/spatial/media/<job_id>/...`), unwrap it to the
    underlying canonical URI or local cached file path.
    Returns `(unwrapped_uri, source_hint)`.
    """
    text = (raw_uri or "").strip()
    if not text:
        return text, None

    if "/api/spatial/stream2d" in text:
        try:
            parsed = urlparse(text)
            qs = parse_qs(parsed.query)
            inner_uri = (qs.get("uri") or [""])[0].strip()
            inner_src = (qs.get("source") or [""])[0].strip().lower() or None
            if parsed.path.rstrip("/") == "/api/spatial/stream2d" and inner_uri:
                return unquote(inner_uri), inner_src
        except Exception:
            pass

    if cache_dir is not None:
        m_job = _SPATIAL_MEDIA_ID_RE.match(urlparse(text).path)
        if m_job:
            jid = m_job.group(1)
            jdir = cache_dir.resolve() / jid
            if jdir.resolve() != jdir:
                raise ValueError("缓存目录越界")
            meta_file = jdir / "job.json"
            if registered_file(meta_file):
                try:
                    raw = json.loads(meta_file.read_text(encoding="utf-8"))
                    item = raw.get("item") or {}
                    src_uri = str(item.get("source_uri") or "").strip()
                    src_kind = str(item.get("source") or "").strip().lower() or None
                    if src_uri:
                        return src_uri, src_kind
                except Exception:
                    pass
            for fname in ("source.mp4", "head_24s.mp4"):
                cand = jdir / fname
                if registered_file(cand):
                    return str(cand), "local"

    return text, None


def remote_source(uri: str) -> str:
    """Normalize before dispatch. Never interpret a remote path as a video ID."""
    from fastapi import HTTPException
    text = uri.strip()
    try:
        if text.lower().startswith(("avm:", "http://", "https://")):
            key = parse_avm_uri(text)
            if key:
                return key.uri
            if urlparse(text).path.startswith("/api/spatial/"):
                raise ValueError
            bili_http.checked_url(text)
            return text
        if re.fullmatch(r"(?:BV1[a-zA-Z0-9]{9}|av[0-9]+)(?:\?p=[0-9]+)?", text):
            return text
    except ValueError:
        pass
    raise HTTPException(403, "仅本机可提交本地路径，远程仅支持片库影片和 B 站链接")


@dataclass(slots=True)
class SidecarTrack:
    kind: str  # e.g. "danmaku_xml", "subtitles_vtt", "subtitles_ass"
    language: str
    path: Path


@dataclass(slots=True)
class ResolvedMedia:
    source: SourceKind
    uri: str
    local_path: Path
    title: str
    duration_seconds: float
    width: int
    height: int
    fps: float
    fps_rational: str
    has_audio: bool
    sidecars: list[SidecarTrack] = field(default_factory=list)
    audio_codec: str = ""
    audio_channels: int = 0


def probe_video_file(video_path: Path, ffprobe_bin: str) -> dict:
    if not video_path.exists() or not video_path.is_file():
        raise FileNotFoundError(f"Media file does not exist: {video_path}")

    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, encoding="utf-8")
    if res.returncode != 0:
        raise ValueError(f"ffprobe failed on {video_path}: {res.stderr.strip()}")

    data = json.loads(res.stdout or "{}")
    streams = data.get("streams", [])
    fmt = data.get("format", {})

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video_stream is None:
        raise ValueError(f"No video stream found in {video_path}")

    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    has_audio = audio_stream is not None
    audio_codec = str(audio_stream.get("codec_name") or "").lower() if audio_stream is not None else ""
    audio_channels = int(audio_stream.get("channels") or 0) if audio_stream is not None else 0
    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise ValueError(f"Invalid video dimensions ({width}x{height}) in {video_path}")

    avg_rate = video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate") or "24/1"
    r_rate = video_stream.get("r_frame_rate") or avg_rate
    try:
        frac = Fraction(avg_rate) if avg_rate != "0/0" else Fraction(r_rate)
        fps = float(frac) if frac > 0 else 24.0
        fps_rational = f"{frac.numerator}/{frac.denominator}" if frac > 0 else "24/1"
    except (ValueError, ZeroDivisionError):
        fps = 24.0
        fps_rational = "24/1"

    # Padding or a longer audio track must not advertise a nonexistent video tail.
    duration = float(video_stream.get("duration") or fmt.get("duration") or 0.0)
    if duration <= 0.0:
        nb_frames = int(video_stream.get("nb_frames") or 0)
        if nb_frames > 0 and fps > 0:
            duration = nb_frames / fps

    return {
        "width": width,
        "height": height,
        "fps": round(fps, 4),
        "fps_rational": fps_rational,
        "duration_seconds": round(duration, 3),
        "has_audio": has_audio,
        "audio_codec": audio_codec,
        "audio_channels": audio_channels,
    }


def extract_cover_thumbnail(
    video_path: Path,
    output_jpg: Path,
    ffmpeg_bin: str,
    duration_seconds: float,
) -> bool:
    output_jpg.parent.mkdir(parents=True, exist_ok=True)
    seek_sec = min(max(duration_seconds * 0.15, 0.5), 8.0) if duration_seconds > 1.0 else 0.0
    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{seek_sec:.2f}",
        "-i",
        str(video_path),
        "-frames:v",
        "1",
        "-vf",
        "scale='min(960,iw)':-2",
        "-q:v",
        "3",
        str(output_jpg),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False, encoding="utf-8")
    if res.returncode == 0 and output_jpg.exists() and output_jpg.stat().st_size > 0:
        return True
    # Fallback to frame 0 if seek overshot
    cmd[5] = "0"
    res2 = subprocess.run(cmd, capture_output=True, text=True, check=False, encoding="utf-8")
    return res2.returncode == 0 and output_jpg.exists() and output_jpg.stat().st_size > 0


class SourceAdapter(abc.ABC):
    """Abstract media source resolver (local files now; Bilibili/YouTube + sidecars in Phase 2)."""

    source_kind: SourceKind

    @abc.abstractmethod
    def resolve(self, uri: str, work_dir: Path, title: str | None = None) -> ResolvedMedia:
        raise NotImplementedError


class LocalFileAdapter(SourceAdapter):
    source_kind: SourceKind = "local"

    def __init__(self, ffprobe_bin: str) -> None:
        self.ffprobe_bin = ffprobe_bin

    def resolve(self, uri: str, work_dir: Path, title: str | None = None) -> ResolvedMedia:
        cleaned = uri.strip()
        avm_path, avm_title = resolve_avm_local_file(cleaned)
        if avm_path is not None:
            path = avm_path
            title = (title or "").strip() or avm_title
        else:
            if cleaned.startswith("file:///"):
                cleaned = cleaned[len("file:///") :].replace("/", "\\")
            path = Path(cleaned)
        if not path.is_absolute():
            raise ValueError(f"Local media URI must be an absolute path: {uri!r}")
        meta = probe_video_file(path, self.ffprobe_bin)
        resolved_title = (title or "").strip() or path.stem

        sidecars: list[SidecarTrack] = []
        for ext, kind in ((".vtt", "subtitles_vtt"), (".srt", "subtitles_srt"), (".xml", "danmaku_xml")):
            candidate = path.with_suffix(ext)
            if candidate.exists():
                sidecars.append(SidecarTrack(kind=kind, language="und", path=candidate))

        return ResolvedMedia(
            source="local",
            uri=str(path),
            local_path=path,
            title=resolved_title,
            duration_seconds=meta["duration_seconds"],
            width=meta["width"],
            height=meta["height"],
            fps=meta["fps"],
            fps_rational=meta["fps_rational"],
            has_audio=meta["has_audio"],
            sidecars=sidecars,
            audio_codec=meta.get("audio_codec", ""),
            audio_channels=meta.get("audio_channels", 0),
        )


class BilibiliAdapter(SourceAdapter):
    """Bilibili source resolver (supports local cached video file or resolved work_dir media)."""

    source_kind: SourceKind = "bilibili"

    def __init__(self, ffprobe_bin: str = "ffprobe") -> None:
        self.ffprobe_bin = ffprobe_bin

    def resolve(self, uri: str, work_dir: Path, title: str | None = None) -> ResolvedMedia:
        candidate = Path(uri)
        if candidate.is_absolute() and candidate.exists() and candidate.is_file():
            meta = probe_video_file(candidate, self.ffprobe_bin)
            return ResolvedMedia(
                source="bilibili",
                uri=uri,
                local_path=candidate,
                title=(title or "").strip() or candidate.stem,
                duration_seconds=meta["duration_seconds"],
                width=meta["width"],
                height=meta["height"],
                fps=meta["fps"],
                fps_rational=meta["fps_rational"],
                has_audio=meta["has_audio"],
                audio_codec=meta.get("audio_codec", ""),
                audio_channels=meta.get("audio_channels", 0),
            )
        raise NotImplementedError(
            "BilibiliAdapter synchronous resolve requires a downloaded media file; "
            "online Bilibili URLs are resolved asynchronously by SpatialJobManager."
        )


class SourceRegistry:
    def __init__(self, ffprobe_bin: str) -> None:
        self.ffprobe_bin = ffprobe_bin
        self._adapters: dict[SourceKind, SourceAdapter] = {
            "local": LocalFileAdapter(ffprobe_bin=ffprobe_bin),
            "bilibili": BilibiliAdapter(ffprobe_bin=ffprobe_bin),
        }

    def register(self, adapter: SourceAdapter) -> None:
        self._adapters[adapter.source_kind] = adapter

    def resolve(self, source: SourceKind, uri: str, work_dir: Path, title: str | None = None) -> ResolvedMedia:
        adapter = self._adapters.get(source)
        if adapter is None:
            raise ValueError(f"Unsupported source kind: {source!r}")
        return adapter.resolve(uri=uri, work_dir=work_dir, title=title)
