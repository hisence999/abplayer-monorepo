"""Quest playback: original files and a media/session-scoped signed ticket."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import mimetypes
import subprocess
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import quest_compat, store
from .config import ensure_access_token, ffmpeg_path, load_config
from .db import db, library_id, query_one
from .folders import pc_file
from .multipart import select_playlist

router = APIRouter(prefix="/api/quest")
TICKET_TTL = 24 * 60 * 60
_preview_slots = threading.BoundedSemaphore(2)


@router.get("/verify")
def verify_pairing(request: Request):
    """配对验证只接受头部令牌。ADB 反向隧道不应通过本机豁免。"""
    provided = request.headers.getlist("X-Access-Token")
    if len(provided) != 1 or not hmac.compare_digest(provided[0].encode(), ensure_access_token().encode()):
        raise HTTPException(401, "电脑片库访问令牌无效")
    return {"ok": True, "library_id": library_id()}


class PlaybackRequest(BaseModel):
    file_id: int | None = Field(default=None, gt=0, strict=True)
    start_at: float | None = Field(default=None, ge=0, le=31536000, allow_inf_nan=False)
    player: str = "internal"


class PlaybackState(BaseModel):
    file_id: int | None = Field(default=None, gt=0, strict=True)
    position: float = Field(ge=0, le=31536000, allow_inf_nan=False)
    duration: float = Field(default=0, ge=0, le=31536000, allow_inf_nan=False)
    watched_sec: float = Field(default=0, ge=0, le=TICKET_TTL, allow_inf_nan=False)
    ended: bool = False
    finished: bool = False
    is_last_part: bool | None = None


def _signature(payload: str) -> str:
    return hmac.new(ensure_access_token().encode(), ("quest-v1:" + payload).encode(), hashlib.sha256).hexdigest()


def _ticket(data: dict) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode().rstrip("=")
    return payload + "." + _signature(payload)


def _verify(ticket: str) -> dict:
    try:
        if len(ticket) > 4096:
            raise ValueError()
        payload, signature = ticket.split(".")
        if not hmac.compare_digest(signature, _signature(payload)):
            raise ValueError()
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        if data["exp"] <= time.time():
            raise ValueError()
        for key in ("movie", "file", "session"):
            if not isinstance(data[key], int) or data[key] <= 0:
                raise ValueError()
        if data.get("library_id") != library_id() or data["file"] not in data["files"]:
            raise ValueError()
        return data
    except (ValueError, KeyError, TypeError):
        raise HTTPException(401, "播放凭证无效或已过期，请重新打开影片") from None


def _part_playback_fields(
    path: str,
    filename: str,
    signed_ticket: str,
    player: str,
    cfg: dict,
    *,
    cache_only: bool = False,
) -> dict:
    base_media_path = f"/api/quest/media/{signed_ticket}"
    preview_path = f"{base_media_path}/preview.jpg"
    default_mime = mimetypes.guess_type(filename)[0] or "video/*"
    if player != "internal":
        return {
            "media_path": base_media_path,
            "preview_path": preview_path,
            "compat_status_path": "",
            "compat_ready": False,
            "mime_type": default_mime,
            "compat_mode": "direct",
            "compat_reason": "",
            "hdr": False,
            "bitrate_bps": 0,
            "duration": 0.0,
        }
    plan = quest_compat.plan_playback(path, cfg, cache_only=cache_only)
    use_compat = plan.mode != "direct"
    return {
        "media_path": f"{base_media_path}/compat/index.m3u8" if use_compat else base_media_path,
        "preview_path": preview_path,
        "compat_status_path": f"{base_media_path}/compat/status" if use_compat else "",
        "compat_ready": quest_compat.is_compat_cached(path, plan) if use_compat else False,
        "mime_type": "application/vnd.apple.mpegurl" if use_compat else default_mime,
        "compat_mode": plan.mode,
        "compat_reason": plan.reason,
        "hdr": plan.is_hdr,
        "bitrate_bps": plan.bit_rate,
        "duration": round(plan.duration, 3) if plan.duration > 0 else 0.0,
    }


@router.post("/playback/{movie_id}")
def create_playback(movie_id: int, body: PlaybackRequest):
    if body.player not in ("internal", "skybox"):
        raise HTTPException(422, "未知播放器")
    with db() as conn:
        movie = store.playback_movie(conn, movie_id)
        if not movie:
            raise HTTPException(404, "找不到影片")
        progress = movie.get("progress") or {}
        resume_file = progress.get("file_id") if not progress.get("finished") else None
        playlist, target, gaps = select_playlist(movie, body.file_id, check_disk=True)
        if gaps:
            raise HTTPException(409, "分段不完整，缺失段号 " + ", ".join(map(str, gaps)))
        if not target:
            raise HTTPException(404, "找不到可播放的原文件")
        resume_here = not progress.get("finished") and (
            resume_file == target["id"] or (resume_file is None and not body.file_id))
        position = body.start_at if body.start_at is not None else (progress.get("position", 0) if resume_here else 0)
        sid = store.start_session(conn, movie_id, position, "quest" if body.player == "internal" else "skybox")
    cfg = load_config()
    scope = {"movie": movie_id, "session": sid, "exp": int(time.time()) + TICKET_TTL,
             "library_id": library_id(), "files": [f["id"] for f in playlist],
             "compat_epoch": quest_compat.process_epoch(),
             "compat_seq": quest_compat.next_selection_seq()}
    tickets = [_ticket({**scope, "file": f["id"]}) for f in playlist]
    start_index = playlist.index(target)
    # Probe only the requested target synchronously (keeps cold playback well below Quest's 8s timeout).
    part_meta = [
        _part_playback_fields(f["path"], f["filename"], signed, body.player, cfg, cache_only=(idx != start_index))
        for idx, (f, signed) in enumerate(zip(playlist, tickets))
    ]
    if body.player == "internal" and len(playlist) > 1:
        siblings = [f["path"] for idx, f in enumerate(playlist) if idx != start_index]
        quest_compat.warm_probe_async(siblings, cfg)
    current = part_meta[start_index]
    return {
        "library_id": scope["library_id"], "version_key": target["version_key"], "start_index": start_index,
        "movie_id": movie_id, "file_id": target["id"], "session_id": sid,
        "title": movie.get("title") or target["filename"], "filename": target["filename"],
        "media_path": current["media_path"], "preview_path": current["preview_path"],
        "compat_status_path": current["compat_status_path"],
        "compat_ready": current["compat_ready"],
        "state_path": f"/api/quest/state/{tickets[start_index]}",
        "scrub_preview": True,
        "mime_type": current["mime_type"],
        "compat_mode": current["compat_mode"], "compat_reason": current["compat_reason"],
        "hdr": current["hdr"], "bitrate_bps": current["bitrate_bps"], "duration": current["duration"],
        "position": position, "vr": bool(movie.get("vr")),
        "files": [{"file_id": f["id"], "filename": f["filename"], "size": f["size"] or 0,
                   "resolution": f["resolution"], "part_number": f["part_number"],
                   "media_path": meta["media_path"], "preview_path": meta["preview_path"],
                   "compat_status_path": meta["compat_status_path"],
                   "compat_ready": meta["compat_ready"],
                   "mime_type": meta["mime_type"], "compat_mode": meta["compat_mode"],
                   "compat_reason": meta["compat_reason"], "hdr": meta["hdr"],
                   "bitrate_bps": meta["bitrate_bps"], "duration": meta["duration"]}
                  for f, meta in zip(playlist, part_meta)],
    }


@router.post("/folder-playback/{file_id}")
def create_folder_playback(file_id: int, body: PlaybackRequest):
    """Reuse the playback transport, without creating an AVM movie or watch session."""
    if body.file_id not in (None, file_id) or body.player not in ("internal", "skybox"):
        raise HTTPException(422, "文件与请求不匹配")
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = pc_file(conn, file_id)
        session = row["session"] + 1
        position = row["position"] if body.start_at is None else body.start_at
        conn.execute("UPDATE pc_entries SET session=?,position=?,watched_sec=0,closed=0 WHERE id=?",
                     (session, position, row["id"]))
    cfg = load_config()
    scope = {"pc": True, "movie": file_id, "file": file_id, "files": [file_id], "session": session,
             "library_id": library_id(), "exp": int(time.time()) + TICKET_TTL,
             "compat_epoch": quest_compat.process_epoch(),
             "compat_seq": quest_compat.next_selection_seq()}
    signed = _ticket(scope)
    filename = Path(row["path"]).name
    meta = _part_playback_fields(row["path"], filename, signed, body.player, cfg)
    return {"library_id": scope["library_id"], "movie_id": file_id, "file_id": file_id,
            "version_key": f"pc-{file_id}", "session_id": session, "start_index": 0,
            "filename": filename, "title": filename,
            "media_path": meta["media_path"], "preview_path": meta["preview_path"],
            "compat_status_path": meta["compat_status_path"],
            "compat_ready": meta["compat_ready"],
            "scrub_preview": True,
            "mime_type": meta["mime_type"],
            "compat_mode": meta["compat_mode"], "compat_reason": meta["compat_reason"],
            "hdr": meta["hdr"], "bitrate_bps": meta["bitrate_bps"], "duration": meta["duration"],
            "state_path": "/api/quest/state/" + signed, "position": position,
            "files": [{"file_id": file_id, "filename": filename, "size": row["size"],
                       "part_number": 1, "media_path": meta["media_path"],
                       "preview_path": meta["preview_path"],
                       "compat_status_path": meta["compat_status_path"],
                       "compat_ready": meta["compat_ready"],
                       "mime_type": meta["mime_type"],
                       "compat_mode": meta["compat_mode"], "compat_reason": meta["compat_reason"],
                       "hdr": meta["hdr"], "bitrate_bps": meta["bitrate_bps"],
                       "duration": meta["duration"]}]}


def _media_path_and_ticket(ticket: str) -> tuple[str, dict]:
    data = _verify(ticket)
    with db() as conn:
        if data.get("pc"):
            row = pc_file(conn, data["file"])
        else:
            row = query_one(conn, "SELECT path FROM movie_files WHERE id=? AND movie_id=? AND missing=0", (data["file"], data["movie"]))
    if not row or not Path(row["path"]).is_file():
        raise HTTPException(404, "原文件已不可用")
    return row["path"], data


def _media_path(ticket: str) -> str:
    path, _ = _media_path_and_ticket(ticket)
    return path


@router.get("/media/{ticket}")
@router.head("/media/{ticket}")
def media(ticket: str):
    path = _media_path(ticket)
    # FileResponse handles Range/If-Range; never substitute the browser remux cache.
    return FileResponse(path, media_type=mimetypes.guess_type(path)[0] or "application/octet-stream",
                        headers={"Cache-Control": "private, no-store"})


@router.get("/media/{ticket}/compat/index.m3u8")
@router.head("/media/{ticket}/compat/index.m3u8")
def compat_playlist(ticket: str):
    path, data = _media_path_and_ticket(ticket)
    selection_seq = int(data.get("compat_seq") or 0)
    selection_epoch = str(data.get("compat_epoch") or "")
    try:
        playlist_bytes, _ = quest_compat.ensure_compat_playlist(
            path, load_config(), selection_seq=selection_seq, selection_epoch=selection_epoch,
        )
    except quest_compat.CompatReadOnlyError as exc:
        raise HTTPException(403, str(exc)) from None
    except quest_compat.CompatStaleRequestError as exc:
        raise HTTPException(409, str(exc)) from None
    except quest_compat.CompatDiskFullError as exc:
        raise HTTPException(507, str(exc)) from None
    except quest_compat.CompatStreamError as exc:
        raise HTTPException(503, str(exc)) from None
    return Response(
        content=playlist_bytes,
        media_type="application/vnd.apple.mpegurl",
        headers={"Cache-Control": "private, no-store"},
    )


@router.get("/media/{ticket}/compat/status")
def compat_status(ticket: str):
    path = _media_path(ticket)
    return quest_compat.get_compat_status(path, load_config())


@router.get("/media/{ticket}/compat/{segment}")
@router.head("/media/{ticket}/compat/{segment}")
def compat_segment(ticket: str, segment: str):
    path = _media_path(ticket)
    try:
        seg_path = quest_compat.resolve_compat_segment(path, segment, load_config())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except FileNotFoundError as exc:
        raise HTTPException(404, str(exc)) from None
    return FileResponse(
        str(seg_path),
        media_type="video/mp2t",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get("/media/{ticket}/preview.jpg")
def scrub_preview(ticket: str, ms: int = Query(ge=0, le=31536000000)):
    """Use the playing file's ticket, including its version and part. Never populate the gallery."""
    path = _media_path(ticket)
    if not _preview_slots.acquire(blocking=False):
        raise HTTPException(429, "预览繁忙")
    try:
        result = subprocess.run(
            [ffmpeg_path(load_config()), "-nostdin", "-v", "error", "-threads", "2",
             "-ss", f"{ms / 1000:.3f}", "-i", path, "-map", "0:V:0", "-an", "-sn", "-frames:v", "1",
             "-vf", "scale=320:180:force_original_aspect_ratio=decrease,pad=320:180:(ow-iw)/2:(oh-ih)/2",
             "-c:v", "mjpeg", "-threads", "1", "-q:v", "5", "-f", "image2pipe", "pipe:1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        raise HTTPException(503, "暂时无法提取画面") from None
    finally:
        _preview_slots.release()
    if result.returncode or not result.stdout:
        raise HTTPException(404, "该时间没有画面")
    return Response(result.stdout, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


@router.post("/state/{ticket}")
def playback_state(ticket: str, body: PlaybackState):
    data = _verify(ticket)
    files = data["files"]
    file_id = body.file_id if body.file_id is not None else (files[0] if len(files) == 1 else None)
    if file_id not in files:
        raise HTTPException(422, "请提交当前播放会话中的 file_id")
    finished = body.finished and file_id == files[-1] and body.is_last_part is not False
    if data.get("pc"):
        with db() as conn:
            row = pc_file(conn, file_id)
            updated = conn.execute(
                "UPDATE pc_entries SET position=?,watched_sec=?,closed=? "
                "WHERE id=? AND session=? AND closed=0 AND watched_sec<=?",
                (0 if finished else body.position, body.watched_sec, body.ended or finished,
                 row["id"], data["session"], body.watched_sec))
            return {"ok": True, "ignored": not updated.rowcount}
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        session = query_one(conn, "SELECT * FROM watch_sessions WHERE id=? AND movie_id=?", (data["session"], data["movie"]))
        if not session:
            raise HTTPException(404, "播放会话不存在")
        if not query_one(conn, "SELECT 1 FROM movie_files WHERE id=? AND movie_id=?", (file_id, data["movie"])):
            raise HTTPException(404, "分段已不属于该影片")
        # Snapshots contain cumulative playback time, so retries do not add it twice.
        if session["ended_at"] or body.watched_sec < (session["watched_sec"] or 0):
            return {"ok": True, "ignored": True}
        if body.watched_sec > 0 and not session["watched_sec"]:
            store.mark_played(conn, data["movie"])
        newer = query_one(conn, "SELECT id FROM watch_sessions WHERE movie_id=? AND id>? AND watched_sec>0 LIMIT 1", (data["movie"], data["session"]))
        if body.watched_sec > 0 and not newer:
            store.set_watch_progress(conn, data["movie"], body.position, body.duration,
                                     file_id=file_id, finished=finished)
        if body.ended:
            store.end_session(conn, data["session"], body.position, body.watched_sec, int(finished))
        else:
            store.update_session(conn, data["session"], body.watched_sec, None)
    return {"ok": True}
