# -*- coding: utf-8 -*-
"""存储根探针：判断媒体库目录当前是否真的可用。

外接盘或 NAS 没挂上时，配置里的根还在，目录却读不到。这时不能把该根下的影片
标成缺失，否则宽限期一过记录会被清掉。只有状态 ok 的根才参与缺失判定。
"""
from __future__ import annotations

import ntpath
import os
import sqlite3
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence

STATE_OK = "ok"
STATE_OFFLINE = "offline"
STATE_SUSPICIOUS = "suspicious"


@dataclass
class RootState:
    path: str
    state: str = STATE_OK
    reason: str = ""
    entries: int = 0
    checked_at: str = ""
    last_ok_at: str = ""

    @property
    def usable(self) -> bool:
        return self.state == STATE_OK

    def to_dict(self) -> Dict[str, Any]:
        return {
            "path": self.path,
            "state": self.state,
            "reason": self.reason,
            "entries": int(self.entries or 0),
            "checked_at": self.checked_at,
            "last_ok_at": self.last_ok_at,
            "usable": self.usable,
        }


def norm_win_path(path: str) -> str:
    """仅作匹配键，保留数据库和系统调用使用的原始路径。"""
    if not path:
        return ""
    return ntpath.normcase(ntpath.normpath(str(path))).replace("\\", "/")


def normalize_prefix(path: str) -> str:
    return norm_win_path(path).rstrip("/")


def under_any(path: str, prefixes: Sequence[str]) -> bool:
    if not path or not prefixes:
        return False
    lp = normalize_prefix(path)
    return any(lp == p or lp.startswith(p + "/") for p in prefixes)


def probe_root(path: str) -> RootState:
    """只检查存在、能枚举、非空。空目录视为挂载失败，不自动判缺失。"""
    p = str(path or "").strip()
    if not p:
        return RootState(p, STATE_OFFLINE, "未配置路径")
    if not os.path.isdir(p):
        return RootState(p, STATE_OFFLINE, "目录不存在（磁盘未挂载或盘符已变）")
    try:
        n = 0
        with os.scandir(p) as it:
            for _ in it:
                n += 1
                break
    except OSError as e:
        return RootState(p, STATE_OFFLINE, "无法读取目录（%s）" % type(e).__name__)
    if n == 0:
        return RootState(p, STATE_SUSPICIOUS, "目录为空（挂载失败或换了盘？）")
    return RootState(p, STATE_OK, "")


def probe_roots(roots: Optional[Iterable[str]],
                conn: Optional[sqlite3.Connection] = None) -> Dict[str, RootState]:
    out: Dict[str, RootState] = {}
    for r in roots or []:
        key = str(r or "").strip()
        if not key:
            continue
        out[key] = probe_root(key)
    if conn is not None:
        try:
            save_states(conn, out)
        except sqlite3.Error:
            pass
    return out


def usable_prefixes(states: Dict[str, RootState]) -> List[str]:
    return [normalize_prefix(p) for p, s in states.items() if s.usable]


def down_prefixes(states: Dict[str, RootState]) -> List[str]:
    return [normalize_prefix(p) for p, s in states.items() if not s.usable]


def save_states(conn: sqlite3.Connection, states: Dict[str, RootState]) -> None:
    for path, st in states.items():
        conn.execute(
            """INSERT INTO storage_roots(path, state, reason, entries, checked_at, last_ok_at)
                   VALUES (?, ?, ?, ?, datetime('now','localtime'),
                           CASE WHEN ? = 'ok' THEN datetime('now','localtime') ELSE '' END)
               ON CONFLICT(path) DO UPDATE SET
                   state      = excluded.state,
                   reason     = excluded.reason,
                   entries    = excluded.entries,
                   checked_at = excluded.checked_at,
                   last_ok_at = CASE WHEN excluded.state = 'ok'
                                     THEN excluded.checked_at
                                     ELSE storage_roots.last_ok_at END""",
            (path, st.state, st.reason, int(st.entries or 0), st.state),
        )


def load_states(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT path, state, reason, entries, checked_at, last_ok_at "
        "FROM storage_roots ORDER BY path"
    ).fetchall()
    return [dict(r) for r in rows]
