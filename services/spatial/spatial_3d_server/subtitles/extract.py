from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

import requests

from .timeline import SubtitleError, digest, language, make_track, parse_vtt

# These describe the subtitle track. An explicitly requested transcription can still read the media.
UNUSABLE_TRACK = {"login_required", "empty_track", "invalid_encoding", "invalid_track"}


def _stat(path: Path) -> tuple[int, int]:
    st = path.stat()
    return st.st_size, st.st_mtime_ns


@dataclass(frozen=True)
class Source:
    kind: str
    uri: str
    page: int
    key: str
    bvid: str | None = None
    cid: int | None = None

    @classmethod
    def parse(cls, raw: str) -> Source:
        raw = raw.strip()
        if not raw:
            raise SubtitleError("invalid_source", "A media file or video URL is required")
        # Bare filesystem paths may contain a video ID in the filename.
        if Path(raw).is_absolute() or raw.lower().startswith("file:///"):
            if raw.lower().startswith("file:///"):
                from urllib.request import url2pathname

                raw = url2pathname(urlsplit(raw).path)
            path = Path(raw).resolve()
            if not path.is_file():
                raise SubtitleError("source_missing", "Media file does not exist", 404)
            return cls("local", str(path), 1, digest("file", os.path.normcase(str(path)), _stat(path)))
        from ..sources import parse_avm_uri, resolve_avm_local_file

        if parse_avm_uri(raw) is not None:
            avm_path, _ = resolve_avm_local_file(raw)
            if avm_path is None or not avm_path.is_file():
                raise SubtitleError("source_missing", "Local library media file does not exist", 404)
            path = avm_path.resolve()
            return cls("local", str(path), 1, digest("file", os.path.normcase(str(path)), _stat(path)))
        from ..online_feeds import extract_clean_uri

        kind, uri, page = extract_clean_uri(raw)
        host = (urlsplit(uri).hostname or "").lower()
        allowed = {
            "bilibili": {"www.bilibili.com", "bilibili.com", "b23.tv", "bili2233.cn"},
        }
        if kind not in allowed or host not in allowed[kind]:
            raise SubtitleError(
                "invalid_source", "Use a local absolute path or Bilibili video"
            )
        if kind == "bilibili" and page > 1 and host in {"b23.tv", "bili2233.cn"}:
            uri = uri.split("?")[0] + f"?p={page}"
        return cls(kind, uri, page, digest(kind, uri, page))


def identify(online, src: Source) -> Source:
    if src.kind != "bilibili":
        return src
    auth, feeds = online()
    try:
        info = feeds.bilibili.resolve_video_info(
            src.uri, page=src.page, user_cookies=auth.get_requests_cookies("bilibili"), strict_page=True
        )
    except ValueError as exc:
        raise SubtitleError("invalid_part", "Requested Bilibili part does not exist", 404) from exc
    except (OSError, RuntimeError) as exc:
        raise SubtitleError("provider_error", "Could not identify this Bilibili video part", 502) from exc
    bvid, cid = info["bvid"], info["cid"]
    url = f"https://www.bilibili.com/video/{bvid}" + (f"?p={src.page}" if src.page > 1 else "")
    return replace(src, uri=url, key=digest("bilibili", bvid, cid), bvid=bvid, cid=cid)


@dataclass
class Candidate:
    lang: str
    kind: str
    ref: object
    fmt: str = ""


def _rank(c: Candidate, preferred: list[str]):
    lang = language(c.lang)
    for i, pref in enumerate(preferred):
        pref = language(pref)
        if lang.split("-")[0] == pref.split("-")[0]:
            break
    else:
        i, pref = len(preferred), ""
    return (
        i,
        lang != pref if "-" in pref else False,
        c.kind == "platform_asr",
        c.kind == "embedded",
        {"vtt": 0, "srt": 1, "ass": 2}.get(c.fmt, 3),
    )


_TEXT_CODECS = {
    "ass",
    "ssa",
    "subrip",
    "webvtt",
    "mov_text",
    "text",
    "microdvd",
    "mpl2",
    "sami",
    "subviewer",
    "subviewer1",
    "jacosub",
    "realtext",
    "ttml",
}


def _run(args: list[str], data: bytes | None = None) -> bytes:
    try:
        p = subprocess.run(args, input=data, capture_output=True, timeout=90, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SubtitleError("media_tool_error", "FFmpeg/FFprobe is unavailable or timed out", 503) from exc
    if p.returncode:
        raise SubtitleError("invalid_media", "The media tool could not read this file or subtitle track")
    return p.stdout


def _decode(raw: bytes, lang: str) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    tag = language(lang)
    if tag.startswith("ja"):
        fallback = "cp932"
    elif tag in {"zh-Hant", "zh-TW", "zh-HK"}:
        fallback = "cp950"
    elif tag.startswith("en"):
        fallback = "cp1252"
    else:
        fallback = "gb18030"
    for enc in ("utf-8-sig", os.getenv("SPATIAL_SUBTITLE_ENCODING") or fallback):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            pass
    raise SubtitleError("invalid_encoding", "Set SPATIAL_SUBTITLE_ENCODING for this subtitle file")


def _local_tracks(cfg, src):
    path = Path(src.uri)
    streams = json.loads(
        _run(
            [
                cfg.ffprobe_bin,
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-show_entries",
                "stream=index,codec_type,codec_name:stream_tags=language",
                "-of",
                "json",
                str(path),
            ]
        )
    ).get("streams", [])
    if not any(s.get("codec_type") in {"video", "audio"} for s in streams):
        raise SubtitleError("invalid_media", "The source has no video or audio stream")
    candidates = []
    for p in sorted(path.parent.iterdir(), key=lambda f: f.name.casefold()):
        ext = p.suffix.lower().lstrip(".")
        if ext not in {"vtt", "srt", "ass"} or not p.is_file():
            continue
        stem, base = p.stem.casefold(), path.stem.casefold()
        if stem == base:
            tag = "und"
        elif stem.startswith(base + "."):
            parts = stem[len(base) + 1 :].split(".")
            tags = [
                s
                for s in parts
                if s not in {"sdh", "cc", "forced", "default"}
                and re.fullmatch(r"[a-z]{2,3}(?:[-_][a-z0-9]{2,8})*", s)
            ]
            if not tags and not all(s in {"sdh", "cc", "forced", "default"} for s in parts):
                continue
            tag = tags[0] if tags else "und"
        else:
            continue
        candidates.append(Candidate(tag, "sidecar", p, ext))
    bitmap = False
    for s in streams:
        if s.get("codec_type") == "subtitle":
            if s.get("codec_name") in _TEXT_CODECS:
                candidates.append(
                    Candidate(
                        s.get("tags", {}).get("language", "und"), "embedded", s["index"], s["codec_name"]
                    )
                )
            else:
                bitmap = True
    return candidates, bitmap


def _fail_http(status):
    if status in (401, 403):
        raise SubtitleError("access_required", "The platform denied access to this subtitle", 403)
    if status in (412, 429):
        raise SubtitleError("rate_limited", "The subtitle provider rate-limited this request", 429)
    if status >= 400 or 300 <= status < 400:
        raise SubtitleError("provider_error", f"The subtitle provider returned HTTP {status}", 502)


def _yt_error(exc):
    text = str(exc).lower()
    if "429" in text or "too many requests" in text:
        return SubtitleError("rate_limited", "The subtitle provider rate-limited this request", 429)
    if any(w in text for w in ("sign in", "login", "private video", "403", "members-only")):
        return SubtitleError("access_required", "A permitted platform session is required", 403)
    return SubtitleError("provider_error", "The platform could not supply this media", 502)


@contextmanager
def _ydl(auth, provider, **options):
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError
    from ..online_feeds import _detect_proxy_dict

    proxy = _detect_proxy_dict() or {}
    opts = dict(
        noplaylist=True,
        quiet=True,
        no_warnings=True,
        cachedir=False,
        socket_timeout=12,
        retries=2,
        extractor_retries=1,
        **options,
    )
    if proxy:
        opts["proxy"] = proxy.get("https") or proxy.get("http")
    if shutil.which("node"):
        opts["js_runtimes"] = {"node": {}}
    try:
        with YoutubeDL(opts) as ydl:
            cookies = auth.get_netscape_text(provider)
            if cookies:
                ydl.cookiejar.load(io.StringIO(cookies))
            yield ydl
    except DownloadError as exc:
        raise _yt_error(exc) from exc


def _bili(cfg_feeds, src, preferred):
    from ..online_feeds import _detect_proxy_dict

    auth, feeds = cfg_feeds()
    media = feeds.bilibili
    cookies = auth.get_requests_cookies("bilibili")
    params = media.sign_wbi_params({"bvid": src.bvid, "cid": src.cid}, cookies)
    headers = {"Referer": "https://www.bilibili.com/", "User-Agent": "Mozilla/5.0"}
    proxies = _detect_proxy_dict()
    r = requests.get(
        "https://api.bilibili.com/x/player/wbi/v2",
        params=params,
        cookies=cookies,
        headers=headers,
        proxies=proxies,
        timeout=12,
        allow_redirects=False,
    )
    _fail_http(r.status_code)
    payload = r.json()
    code = payload.get("code")
    if code in {-101, -403}:
        raise SubtitleError("access_required", "Bilibili requires a permitted session", 403)
    if code in {-352, -412, -509}:
        raise SubtitleError("rate_limited", "Bilibili rate-limited this request", 429)
    if code != 0:
        raise SubtitleError("provider_error", "Bilibili could not list subtitle tracks", 502)
    data = payload.get("data") or {}
    tracks = (data.get("subtitle") or {}).get("subtitles")
    options = [
        Candidate(
            t["lan"],
            "platform_asr" if str(t["lan"]).startswith("ai-") or t.get("ai_type") else "platform",
            t["subtitle_url"],
        )
        for t in tracks or []
        if t.get("lan") and t.get("subtitle_url")
    ]
    if not options:
        if data.get("need_login_subtitle"):
            raise SubtitleError("login_required", "Sign in to Bilibili to access this track", 401)
        if not isinstance(tracks, list):
            raise SubtitleError("provider_error", "Bilibili returned incomplete track metadata", 502)
        return None
    c = min(options, key=lambda t: _rank(t, preferred))
    url = urljoin("https://www.bilibili.com/", c.ref)
    u = urlsplit(url)
    if u.scheme != "https" or not any(
        (u.hostname or "").endswith("." + d) or u.hostname == d
        for d in ("bilibili.com", "hdslb.com", "bilivideo.com", "biliapi.net")
    ):
        raise SubtitleError("provider_error", "Unexpected Bilibili subtitle origin", 502)
    r = requests.get(url, headers=headers, proxies=proxies, timeout=15, allow_redirects=False)
    _fail_http(r.status_code)
    body = r.json()["body"]
    rows = [(round(float(v["from"]) * 1000), round(float(v["to"]) * 1000), v["content"]) for v in body]
    return make_track(src.key, c.kind, c.lang, rows)


def _read_local(cfg, store, src, c):
    key = digest(src.key, str(c.ref), _stat(c.ref) if isinstance(c.ref, Path) else c.fmt)
    cached = store.cached(key)
    if cached:
        return cached
    cmd = [cfg.ffmpeg_bin, "-v", "error"]
    raw = None
    if c.kind == "sidecar":
        raw = _decode(c.ref.read_bytes(), c.lang).encode("utf-8")
        cmd += ["-f", {"vtt": "webvtt", "srt": "srt", "ass": "ass"}[c.fmt], "-i", "pipe:0", "-map", "0:s:0"]
    else:
        cmd += [
            "-copyts",
            "-start_at_zero",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            src.uri,
            "-map",
            f"0:{c.ref}",
        ]
    vtt = (
        raw
        if c.kind == "sidecar" and c.fmt == "vtt"
        else _run(cmd + ["-c:s", "webvtt", "-f", "webvtt", "pipe:1"], raw)
    )
    track = make_track(src.key, c.kind, c.lang, parse_vtt(vtt.decode("utf-8-sig")))
    if not track["cues"]:
        raise SubtitleError("empty_track", "The selected track contains no timed text")
    return store.save(track, key)


def resolve(cfg, store, online, src: Source, preferred: list[str]):
    if src.kind == "local":
        options, bitmap = _local_tracks(cfg, src)
        if not options:
            return ("bitmap_only" if bitmap else "no_track"), None
        last = None
        for c in sorted(options, key=lambda t: _rank(t, preferred)):
            try:
                return "ready", _read_local(cfg, store, src, c)
            except SubtitleError as exc:
                if exc.code not in {"empty_track", "invalid_media", "invalid_encoding"}:
                    raise
                last = (
                    SubtitleError("invalid_track", "The subtitle track could not be decoded")
                    if exc.code == "invalid_media"
                    else exc
                )
            except (FileNotFoundError, UnicodeError):
                last = SubtitleError("invalid_track", "Subtitle file is missing or unreadable")
        raise last
    key = digest("native-v1", src.key, preferred)
    cached = store.cached(key, ttl=6 * 3600)
    if cached:
        return "ready", cached
    try:
        track = _bili(online, src, preferred)
    except SubtitleError:
        raise
    except (OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        raise SubtitleError("provider_error", "Could not retrieve the platform subtitle", 502) from exc
    if track is None:
        return "no_track", None
    if not track["cues"]:
        raise SubtitleError("empty_track", "The selected track contains no timed text")
    return "ready", store.save(track, key)


def download_audio(src, online, directory, cancelled):
    if src.kind == "local":
        return Path(src.uri)

    def check(_):
        if cancelled():
            raise InterruptedError("Cancelled")

    auth, _ = online()
    with _ydl(
        auth,
        src.kind,
        format="bestaudio/best",
        outtmpl=str(directory / "audio-source.%(ext)s"),
        progress_hooks=[check],
    ) as ydl:
        info = ydl.extract_info(src.uri, download=True)
        return Path(ydl.prepare_filename(info))
