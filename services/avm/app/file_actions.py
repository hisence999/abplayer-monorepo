"""媒体清理。删除范围仅来自本次明确提交的 ID，不从保留项反推。"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from . import dedupe, store
from .config import read_only
from .db import query_one


def _send_to_trash(path: str) -> None:
    if os.name == "nt":
        # Windows 旧 API 在非本地卷上可能直接删除。只使用支持回收标志的原生实现。
        from win32file import DRIVE_FIXED, GetDriveType, GetVolumePathName
        from send2trash.win.modern import send2trash
        if GetDriveType(GetVolumePathName(path)) != DRIVE_FIXED:
            raise OSError("此存储位置不支持安全回收")
    else:
        from send2trash import send2trash
    send2trash(path)
    try:
        os.lstat(path)
    except FileNotFoundError:
        return
    raise OSError("系统未将文件移入回收站")


def _valid_id(value) -> bool:
    return type(value) is int and 0 < value < (1 << 63)


def _row(conn, file_id: int) -> dict | None:
    return query_one(conn, "SELECT * FROM movie_files WHERE id=?", (file_id,))


def _forget(conn, row: dict) -> None:
    mid = row["movie_id"]
    conn.execute("DELETE FROM movie_files WHERE id=?", (row["id"],))
    conn.execute("DELETE FROM watch_progress WHERE movie_id=? AND file_id=?", (mid, row["id"]))
    if conn.execute("SELECT 1 FROM movie_files WHERE movie_id=? LIMIT 1", (mid,)).fetchone():
        store.refresh_aggregate(conn, mid)
    else:
        store.delete_movie(conn, mid)


def delete_selected(conn: sqlite3.Connection, payload: dict, *, records_only: bool = False) -> dict:
    if read_only():
        raise ValueError("当前为只读验证模式")
    allowed = {"target_file_ids", "expected_paths"}
    if not records_only:
        allowed.update({"kind", "keep_file_id", "to_recycle_bin"})
    if payload.keys() - allowed:
        raise ValueError("包含不支持的删除参数")
    ids = payload.get("target_file_ids")
    if (not isinstance(ids, list) or not ids or not all(map(_valid_id, ids))
            or len(ids) != len(set(ids))):
        raise ValueError("target_file_ids 必须是明确、非空且无重复的文件 ID 列表")
    paths = payload.get("expected_paths")
    if paths is not None and (not isinstance(paths, list) or len(paths) != len(ids)):
        raise ValueError("预览路径与目标数量不一致")
    recycle = payload.get("to_recycle_bin", True)
    if type(recycle) is not bool:
        raise ValueError("to_recycle_bin 必须为布尔值")
    kind, keep_id = payload.get("kind"), payload.get("keep_file_id")
    keep = None
    if "kind" in payload or "keep_file_id" in payload:
        if kind not in ("exact", "version") or not _valid_id(keep_id) or keep_id in ids:
            raise ValueError("必须指定有效的去重类型和独立的保留文件")
        keep = _row(conn, keep_id)
        if not keep or keep["missing"]:
            raise ValueError("保留文件不存在或已标记缺失")
        if kind == "exact" and (not keep["quick_hash"] or not keep["size"]):
            raise ValueError("缺少有效内容指纹")
        try:
            keep_stamp = dedupe.file_stamp(keep)
            if kind == "exact":
                keep_digest = dedupe.content_hash(keep, keep_stamp)
        except OSError as exc:
            raise ValueError(f"保留文件无法核验：{exc}") from exc

    # 校验整批操作的语义与预览，碰撞、跨组或目标变化均在首个物理操作前拒绝。
    plan, deleted, failed = [], [], []
    for index, fid in enumerate(ids):
        row = _row(conn, fid)
        if not row or row["missing"] != int(records_only):
            raise ValueError("目标不存在或缺失状态已变化，请刷新后重试")
        if paths is not None and row["path"] != paths[index]:
            raise ValueError("预览后的文件路径已变更，请刷新后重试")
        if kind == "version" and row["movie_id"] != keep["movie_id"]:
            raise ValueError("目标与保留文件不属于同一影片")
        if kind == "exact" and (row["quick_hash"] != keep["quick_hash"] or row["size"] != keep["size"]):
            raise ValueError("文件大小或内容指纹不一致")
        try:
            stamp = None if records_only else dedupe.file_stamp(row)
            if keep and os.path.samefile(row["path"], keep["path"]):
                raise ValueError("目标与保留文件指向同一文件")
            if kind == "exact" and dedupe.content_hash(row, stamp) != keep_digest:
                raise ValueError("完整内容校验失败，文件不是精确重复")
            plan.append((row, stamp))
        except OSError as exc:
            failed.append({"id": fid, "path": row["path"], "error": str(exc)})

    for row, stamp in plan:
        fid, path = row["id"], row["path"]
        try:
            # 每个文件独立事务。先验证写权限，预删记录，回收错误即回滚该项。
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                if _row(conn, fid) != row:
                    raise OSError("数据库记录已变化")
                _forget(conn, row)
                if not records_only:
                    if keep and (_row(conn, keep_id) != keep or dedupe.file_stamp(keep) != keep_stamp):
                        raise OSError("保留文件已变化")
                    if dedupe.file_stamp(row) != stamp:
                        raise OSError("目标文件已变化")
                    if recycle:
                        _send_to_trash(path)
                    else:
                        Path(path).unlink()  # 仅显式 to_recycle_bin=false
            deleted.append(fid)
        except Exception as exc:
            failed.append({"id": fid, "path": path, "error": str(exc)})
    return {"ok": not failed, "deleted_ids": deleted, "failed": failed}
