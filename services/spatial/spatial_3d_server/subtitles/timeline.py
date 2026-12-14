from __future__ import annotations

import hashlib
import html
import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path


class SubtitleError(Exception):
    def __init__(self, code: str, message: str, http: int = 422):
        super().__init__(message)
        self.code = code
        self.http = http


def digest(*values) -> str:
    data = json.dumps(values, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def language(tag: str) -> str:
    tag = (tag or "und").strip().replace("_", "-").lower().removeprefix("ai-").removesuffix("-orig")
    aliases = {
        "chi": "zh",
        "zho": "zh",
        "chs": "zh-hans",
        "cht": "zh-hant",
        "jpn": "ja",
        "jp": "ja",
        "eng": "en",
    }
    parts = aliases.get(tag, tag).split("-")
    return "-".join([parts[0]] + [p.title() if len(p) == 4 else p.upper() for p in parts[1:]])


_TIME = r"(?:(\d{2,}):)?(\d{2}):(\d{2})[.,](\d{3})"
_TIMINGS = re.compile(r"^" + _TIME + r"[ \t]+-->[ \t]+" + _TIME + r"(?:[ \t].*)?$")
_VTT_TAG = re.compile(r"</?(?:b|i|u|c|v|lang|ruby|rt)(?=[. >])[^>]*>|<[\d:.]+>", re.I)


def _ms(groups) -> int:
    h, m, s, ms = (int(x or 0) for x in groups)
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def parse_vtt(text: str) -> list[tuple[int, int, str]]:
    rows = []
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    for block in re.split(r"\n[ \t]*\n", text):
        lines = block.strip().splitlines()
        if not lines or lines[0] in {"STYLE", "REGION"} or re.match(r"^NOTE(?:\s|$)", lines[0]):
            continue
        for i, line in enumerate(lines[:2]):
            match = _TIMINGS.match(line.strip())
            if match:
                raw = "\n".join(lines[i + 1 :])
                rows.append(
                    (_ms(match.groups()[:4]), _ms(match.groups()[4:]), html.unescape(_VTT_TAG.sub("", raw)))
                )
                break
    return rows


def make_track(source: str, kind: str, lang: str, rows, *, recipe: str = "") -> dict:
    timed = []
    for start, end, text in rows:
        start, end = max(0, int(start)), int(end)
        text = "\n".join(line.strip() for line in str(text).splitlines() if line.strip())
        if text and end > start:
            timed.append((start, end, text))
    timed.sort(key=lambda row: row[0])  # Overlapping speakers remain separate cues.
    cues = [dict(id=str(i), start_ms=a, end_ms=b, text=t) for i, (a, b, t) in enumerate(timed, 1)]
    return dict(
        version=1,
        id=digest(source, kind, lang, recipe, cues),
        source_id=source,
        kind=kind,
        language=language(lang),
        cues=cues,
    )


def _timestamp(ms: int) -> str:
    sec, milli = divmod(ms, 1000)
    minutes, sec = divmod(sec, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{sec:02}.{milli:03}"


def webvtt(track: dict) -> str:
    lines = ["WEBVTT", ""]
    for cue in track["cues"]:
        lines.extend(
            [
                cue["id"],
                f"{_timestamp(cue['start_ms'])} --> {_timestamp(cue['end_ms'])}",
                html.escape(cue["text"], quote=False),
            ]
        )
        if cue.get("translation"):
            lines.append(html.escape(cue["translation"], quote=False))
        lines.append("")
    return "\n".join(lines) + "\n"


def descriptor(track: dict) -> dict:
    base = f"/api/spatial/subtitles/tracks/{track['id']}"
    return {k: track[k] for k in ("id", "source_id", "kind", "language")} | {
        "cue_count": len(track["cues"]),
        "vtt_url": base + ".vtt",
        "json_url": base + ".json",
    }


class TrackStore:
    def __init__(self, directory: Path):
        self.directory = directory

    def _connect(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.directory / "tracks.sqlite3", timeout=10)
        db.execute("CREATE TABLE IF NOT EXISTS tracks (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS lookup (key TEXT PRIMARY KEY, id TEXT NOT NULL, saved REAL NOT NULL)"
        )
        db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
        return db

    def save(self, track: dict, *keys: str) -> dict:
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT OR IGNORE INTO tracks VALUES (?,?)",
                (track["id"], json.dumps(track, ensure_ascii=False)),
            )
            db.executemany(
                "INSERT OR REPLACE INTO lookup VALUES (?,?,?)",
                [(key, track["id"], time.time()) for key in keys],
            )
        return track

    def get(self, track_id: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT payload FROM tracks WHERE id=?", (track_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def cached(self, key: str, ttl: float | None = None) -> dict | None:
        since = 0 if ttl is None else time.time() - ttl
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT payload FROM lookup JOIN tracks USING(id) WHERE key=? AND saved>=?", (key, since)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def save_job(self, state: dict):
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO jobs VALUES (?,?)", (state["id"], json.dumps(state)))

    def job(self, job_id: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT payload FROM jobs WHERE id=?", (job_id,)).fetchone()
        return json.loads(row[0]) if row else None
