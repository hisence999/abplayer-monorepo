"""Resolve Bilibili 2D previews and 3D source downloads via WBI playurl (HTML5/DASH) + yt-dlp fallback."""

from __future__ import annotations

import base64
import errno
import hashlib
import json
import logging
import random
import re
import string
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
import secrets

import requests
from . import bili_http

from .hls2d import (
    Preview2DCache,
    format_quality_label,
    parse_range_tuple,
    patch_fmp4_moov_duration,
    quality_tier_id,
)
from .cache_manager import (
    DEFAULT_MIN_DOWNLOAD_FREE_BYTES,
    DISK_FULL_USER_MESSAGE,
    disk_headroom_watchdog,
    ensure_disk_headroom,
    is_no_space_error,
    stderr_indicates_no_space,
)
from .recycle import recycle_inside_cache
from .media_streams import MediaRead, MediaRouteError, ffmpeg_inputs

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
)

_BILI_BV_RE = re.compile(r"(BV1[A-Za-z0-9]{9})")
_BILI_AV_RE = re.compile(r"\bav(\d{4,12})\b", re.IGNORECASE)

_WBI_MIXIN_TAB = (
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
)

Progress = Callable[[float, float], None]


def is_allowed_bilibili_media_url(raw_url: str) -> bool:
    try:
        bili_http.checked_url(raw_url)
        return True
    except bili_http.BlockedURL:
        return False


class BiliTrackExpired(MediaRouteError):
    """All usable CDN candidates failed and at least one rejected its signed URL."""


def bili_range_length(requested: str, status: int, content_range: str) -> int | None:
    """Return the length of a matching single 206 range, including a range clipped at EOF."""
    want = re.fullmatch(r"bytes=(\d*)-(\d*)", requested.strip(), re.I)
    got = re.fullmatch(r"bytes\s+(\d+)-(\d+)/(\d+|\*)", content_range.strip(), re.I)
    if status != 206 or not want or not got:
        return None
    start, end = int(got[1]), int(got[2])
    total = int(got[3]) if got[3] != "*" else None
    if start > end or (total is not None and end >= total):
        return None
    if want[1]:
        if start != int(want[1]):
            return None
        if want[2]:
            last = int(want[2])
            if end != (min(last, total - 1) if total is not None else last):
                return None
    elif not want[2] or total is None or (start, end) != (max(0, total - int(want[2])), total - 1):
        return None
    return end - start + 1


def _open_bili_track(
    urls: list[str],
    headers: dict[str, str],
    byte_range: str | None = None,
) -> MediaRead:
    req_headers = dict(headers)
    if byte_range:
        req_headers["Range"] = byte_range

    last_err = "B站上游媒体连接失败"
    expired_status = None
    for candidate in urls:
        url = candidate
        for _ in range(5):
            if not is_allowed_bilibili_media_url(url):
                last_err = "B站媒体地址不在允许的 CDN 域名范围内"
                break
            try:
                response = bili_http.get(url, headers=req_headers, timeout=20, stream=True, follow=False)
            except (OSError, bili_http.BlockedURL) as exc:
                last_err = f"B站 CDN 连接失败 ({type(exc).__name__})"
                break

            if response.is_redirect and response.headers.get("Location"):
                url = urllib.parse.urljoin(url, response.headers["Location"])
                response.close()
                continue

            forwarded = {
                key: response.headers[key]
                for key in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges")
                if key in response.headers
            }
            forwarded.setdefault("Accept-Ranges", "bytes")

            if byte_range and response.status_code == 416:
                response.close()
                forwarded.pop("Content-Length", None)
                return MediaRead(416, forwarded, iter(()), lambda: None)

            mime = response.headers.get("Content-Type", "").split(";")[0].lower()
            if response.status_code not in (200, 206) or not (
                mime.startswith(("video/", "audio/")) or mime in {"application/octet-stream", ""}
            ):
                code = response.status_code
                response.close()
                last_err = f"B站 CDN 返回异常状态 (HTTP {code})"
                if code in (403, 404, 410):
                    expired_status = code
                break

            chunk_size = 65536
            if byte_range:
                length = bili_range_length(byte_range, response.status_code, forwarded.get("Content-Range", ""))
                if length is None:
                    response.close()
                    last_err = "B站 CDN 未返回匹配的 206 Content-Range"
                    break
                chunk_size = min(chunk_size, length)
            chunks = response.iter_content(chunk_size)
            try:
                first = next(chunks, b"")
            except requests.RequestException as exc:
                response.close()
                last_err = f"B站 CDN 读取失败 ({type(exc).__name__})"
                break
            except BaseException:
                response.close()
                raise
            if not first or first.lstrip().lower().startswith((b"<html", b"<!doctype html", b"{")):
                response.close()
                last_err = "B站 CDN 未返回有效音视频流"
                break

            def body():
                try:
                    yield first
                    yield from chunks
                finally:
                    response.close()

            return MediaRead(response.status_code, forwarded, body(), response.close)

    if expired_status is not None:
        raise BiliTrackExpired(f"B站 CDN 媒体地址失效 (HTTP {expired_status})")
    raise MediaRouteError(last_err)


@contextmanager
def _bili_local_inputs(track_url_lists: list[list[str]], headers: dict[str, str]):
    """Expose Bilibili CDN tracks on loopback with Range support & automatic backup CDN failover."""
    prefix = "/" + secrets.token_urlsafe(16) + "/"
    paths = {prefix + str(i): urls for i, urls in enumerate(track_url_lists)}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in paths:
                self.send_error(404)
                return
            try:
                media = _open_bili_track(paths[self.path], headers, self.headers.get("Range"))
            except MediaRouteError:
                self.send_error(502)
                return
            try:
                self.send_response(media.status)
                for key, value in media.headers.items():
                    self.send_header(key, value)
                self.end_headers()
                for chunk in media.body:
                    self.wfile.write(chunk)
            except (OSError, requests.RequestException):
                pass
            finally:
                media.close()

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        thread.start()
        try:
            yield [f"http://127.0.0.1:{server.server_port}{p}" for p in paths]
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def _staging(output: Path):
    output.parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix=".bilibili-", dir=output.parent))
    try:
        yield directory
    finally:
        for attempt in range(2):
            try:
                recycle_inside_cache(directory, output.parent)
                break
            except Exception as exc:
                if attempt == 0:
                    time.sleep(0.1)
                    continue
                logger.warning("Deferred cleanup of staging dir %s: %s", directory.name, exc)


class BilibiliMedia:
    """Bilibili direct stream & download engine (WBI + spi playurl primary, yt-dlp fallback)."""

    def __init__(self, ffmpeg: str, ffprobe: str) -> None:
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self._lock = threading.Lock()
        self._buvid_cookies: dict[str, str] = {}
        self._wbi_keys: tuple[str, str, float] | None = None
        self._dash_cache: dict[tuple[str, int, str], tuple[float, dict[str, Any]]] = {}
        self._info_cache: dict[tuple[str, int, str], tuple[float, dict[str, Any]]] = {}

    def clear_auth_cache(self) -> None:
        with self._lock:
            self._buvid_cookies.clear()
            self._wbi_keys = None
            self._dash_cache.clear()
            self._info_cache.clear()

    @staticmethod
    def _auth_tag(cookies: dict[str, str]) -> str:
        sess = str(cookies.get("SESSDATA") or "")
        return hashlib.sha1(sess.encode("utf-8")).hexdigest()[:8] if sess else "guest"

    @staticmethod
    def _headers() -> dict[str, str]:
        return {
            "User-Agent": DEFAULT_USER_AGENT,
            "Referer": "https://www.bilibili.com/",
            "Origin": "https://www.bilibili.com",
        }

    def ensure_cookies(self, user_cookies: dict[str, str] | None = None) -> dict[str, str]:
        cookies = dict(user_cookies or {})
        if "buvid3" not in cookies:
            with self._lock:
                if not self._buvid_cookies:
                    try:
                        resp = requests.get(
                            "https://api.bilibili.com/x/frontend/finger/spi",
                            headers=self._headers(),
                            timeout=3.0,
                        )
                        data = (resp.json() or {}).get("data") or {}
                        if data.get("b_3"):
                            self._buvid_cookies["buvid3"] = str(data["b_3"])
                        if data.get("b_4"):
                            self._buvid_cookies["buvid4"] = str(data["b_4"])
                    except Exception as exc:
                        logger.debug("Bilibili spi fetch fallback: %s", type(exc).__name__)
                        self._buvid_cookies["buvid3"] = "SPATIAL3D-QUEST-BUVID3-INFOC"
                cookies.update(self._buvid_cookies)
        return cookies

    def _get_wbi_mixin_key(self, cookies: dict[str, str]) -> str | None:
        now = time.time()
        with self._lock:
            if self._wbi_keys and (now - self._wbi_keys[2]) < 1800:
                raw = self._wbi_keys[0] + self._wbi_keys[1]
                return "".join(raw[i] for i in _WBI_MIXIN_TAB if i < len(raw))[:32]
        try:
            resp = requests.get(
                "https://api.bilibili.com/x/web-interface/nav",
                headers=self._headers(),
                cookies=cookies,
                timeout=3.0,
            )
            wbi_img = ((resp.json() or {}).get("data") or {}).get("wbi_img") or {}
            img_url = str(wbi_img.get("img_url") or "")
            sub_url = str(wbi_img.get("sub_url") or "")
            img_key = img_url.rsplit("/", 1)[-1].split(".")[0] if img_url else ""
            sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0] if sub_url else ""
            if len(img_key) >= 16 and len(sub_key) >= 16:
                with self._lock:
                    self._wbi_keys = (img_key, sub_key, now)
                raw = img_key + sub_key
                return "".join(raw[i] for i in _WBI_MIXIN_TAB if i < len(raw))[:32]
        except Exception as exc:
            logger.debug("Bilibili WBI nav key fetch failed: %s", type(exc).__name__)
        return None

    @staticmethod
    def _random_dm_str(min_len: int, max_len: int) -> str:
        alphabet = string.ascii_letters + string.digits + " ,.-_/"
        length = random.randint(min_len, max_len)
        raw = "".join(random.choice(alphabet) for _ in range(length)).encode("ascii")
        return base64.b64encode(raw).decode("ascii").rstrip("=")

    @staticmethod
    def _is_pcdn_url(raw_url: str) -> bool:
        try:
            host = (urllib.parse.urlsplit(raw_url).hostname or "").lower()
        except ValueError:
            return False
        return (
            "mcdn.bilivideo." in host
            or host == "szbdyd.com"
            or host.endswith(".szbdyd.com")
            or ".pcdn." in host
        )

    @staticmethod
    def _is_dolby_vision_track(v: dict[str, Any]) -> bool:
        if int(v.get("id") or 0) == 126:
            return True
        codecs = str(v.get("codecs") or "").strip().lower()
        return codecs.startswith(("dvh1", "dvhe", "dav1"))

    def sign_wbi_params(self, params: dict[str, Any], cookies: dict[str, str]) -> dict[str, Any]:
        mixin_key = self._get_wbi_mixin_key(cookies)
        if not mixin_key:
            return dict(params)
        signed = dict(params)
        signed["wts"] = int(time.time())
        filtered = {
            k: "".join(c for c in str(v) if c not in "!'()*")
            for k, v in sorted(signed.items())
        }
        query_str = urllib.parse.urlencode(filtered, quote_via=urllib.parse.quote)
        filtered["w_rid"] = hashlib.md5((query_str + mixin_key).encode("utf-8")).hexdigest()
        return filtered

    def _resolve_short_url(self, uri: str) -> str:
        return bili_http.expand_short_url(uri)

    def resolve_video_info(
        self,
        uri: str,
        page: int = 1,
        user_cookies: dict[str, str] | None = None,
        *,
        strict_page: bool = False,
    ) -> dict[str, Any]:
        """Resolve canonical bvid, aid, cid, title, and duration from BV/av/URL/short-link."""
        resolved_uri = self._resolve_short_url(uri.strip())
        cookies = self.ensure_cookies(user_cookies)

        params: dict[str, str] = {}
        bv_m = _BILI_BV_RE.search(resolved_uri)
        av_m = _BILI_AV_RE.search(resolved_uri)
        if bv_m:
            params["bvid"] = bv_m.group(1)
        elif av_m:
            params["aid"] = av_m.group(1)
        else:
            raise MediaRouteError("无法识别 B 站视频 BV/av 编号")

        try:
            resp = requests.get(
                "https://api.bilibili.com/x/web-interface/view",
                params=params,
                headers=self._headers(),
                cookies=cookies,
                timeout=6.0,
            )
            payload = resp.json() or {}
        except (requests.RequestException, ValueError) as exc:
            raise MediaRouteError(f"B 站视频信息查询失败: {type(exc).__name__}") from exc

        if payload.get("code") != 0 or not isinstance(payload.get("data"), dict):
            msg = str(payload.get("message") or f"code={payload.get('code')}")
            raise MediaRouteError(f"B 站视频不可用: {msg}")

        data = payload["data"]
        bvid = str(data.get("bvid") or params.get("bvid") or "")
        aid = int(data.get("aid") or 0)
        cid = int(data.get("cid") or 0)
        title = str(data.get("title") or bvid or resolved_uri)
        duration = float(data.get("duration") or 0.0)
        pages = data.get("pages") or []
        if strict_page and page > 1 and (not isinstance(pages, list) or page > len(pages)):
            raise ValueError("Requested Bilibili part does not exist")
        if isinstance(pages, list) and 1 <= page <= len(pages):
            p_obj = pages[page - 1]
            if isinstance(p_obj, dict):
                cid = int(p_obj.get("cid") or cid)
                duration = float(p_obj.get("duration") or duration)
        if not cid:
            raise MediaRouteError("B 站视频缺少有效 cid")
        return {
            "bvid": bvid,
            "aid": aid,
            "cid": cid,
            "title": title,
            "duration": duration,
            "canonical_uri": f"https://www.bilibili.com/video/{bvid}" + (f"?p={page}" if page > 1 else ""),
        }

    def _fetch_playurl_once(
        self,
        bvid: str,
        cid: int,
        cookies: dict[str, str],
        *,
        dash: bool,
        qn: int | None = None,
    ) -> dict[str, Any]:
        is_logged_in = bool((cookies or {}).get("SESSDATA"))
        req_qn = int(qn) if qn is not None else ((127 if is_logged_in else 120) if dash else 80)
        base_params: dict[str, Any] = {
            "bvid": bvid,
            "cid": cid,
            "qn": req_qn,
            "fourk": 1 if dash else 0,
        }
        if dash:
            # Align with PiliPlus / Bilibili web: fnval=4048 enables DASH + 4K/HDR/AV1;
            # try_look=1 is strictly for guest 1080P trial and must be omitted when logged in.
            base_params.update(
                {
                    "fnval": 4048,
                    "fnver": 0,
                    "voice_balance": 0,
                    "gaia_source": "pre-load",
                    "isGaiaAvoided": "true",
                    "web_location": 1315873,
                    "dm_img_list": "[]",
                    "dm_img_str": self._random_dm_str(16, 64),
                    "dm_cover_img_str": self._random_dm_str(32, 128),
                    "dm_img_inter": '{"ds":[],"wh":[0,0,0],"of":[0,0,0]}',
                }
            )
            if not is_logged_in:
                base_params["try_look"] = 1
        else:
            # Direct single-file MP4 (`durl`) fallback for legacy / guest single-file playback.
            base_params.update({"fnval": 1, "platform": "html5", "high_quality": 1})

        last_err = "B 站 playurl 接口无响应"
        for attempt in range(2):
            signed = self.sign_wbi_params(base_params, cookies)
            try:
                resp = requests.get(
                    "https://api.bilibili.com/x/player/wbi/playurl",
                    params=signed,
                    headers=self._headers(),
                    cookies=cookies,
                    timeout=6.0,
                )
            except requests.RequestException as exc:
                last_err = f"B 站取流接口异常 ({type(exc).__name__})"
                break
            status = getattr(resp, "status_code", 200)
            if status in (403, 412):
                last_err = f"B 站取流签名被拒 (HTTP {status})"
                if attempt == 0:
                    with self._lock:
                        self._wbi_keys = None
                    continue
                break
            try:
                payload = resp.json() or {}
            except ValueError as exc:
                last_err = f"B 站取流接口异常 ({type(exc).__name__})"
                break
            api_code = payload.get("code")
            if api_code == 0 and isinstance(payload.get("data"), dict):
                return payload["data"]
            last_err = f"B 站取流返回错误 ({api_code}: {payload.get('message', '')})"
            if attempt == 0 and api_code in (-403, -352):
                with self._lock:
                    self._wbi_keys = None
                continue
            break

        try:
            resp = requests.get(
                "https://api.bilibili.com/x/player/playurl",
                params=base_params,
                headers=self._headers(),
                cookies=cookies,
                timeout=6.0,
            )
            payload = resp.json() or {}
            if payload.get("code") == 0 and isinstance(payload.get("data"), dict):
                return payload["data"]
            last_err = f"B 站取流返回错误 ({payload.get('code')}: {payload.get('message', '')})"
        except (requests.RequestException, ValueError) as exc:
            last_err = f"B 站取流接口异常 ({type(exc).__name__})"
        raise MediaRouteError(last_err)

    @classmethod
    def _is_playable_dash_video(cls, v: Any) -> bool:
        return isinstance(v, dict) and not cls._is_dolby_vision_track(v) and bool(cls._collect_urls(v))

    @classmethod
    def _find_missing_4k_supplement_qns(cls, data: dict[str, Any]) -> list[int]:
        dash = data.get("dash")
        if not isinstance(dash, dict):
            return []
        videos = [v for v in (dash.get("video") or []) if isinstance(v, dict)]
        if not videos:
            return []
        present_playable_ids = {int(v.get("id") or 0) for v in videos if cls._is_playable_dash_video(v)}
        highest_id = max((int(v.get("id") or 0) for v in videos), default=0)
        supported_ids: set[int] = set()
        for sf in data.get("support_formats") or []:
            if isinstance(sf, dict) and sf.get("quality"):
                supported_ids.add(int(sf["quality"]))
        accept_ids = {int(q) for q in (data.get("accept_quality") or []) if isinstance(q, int) or str(q).isdigit()}
        advertised = supported_ids | accept_ids
        missing: list[int] = []
        for candidate in (120, 116, 112):
            if candidate in advertised and candidate not in present_playable_ids:
                # Always allow a targeted 4K SDR (120) check when logged in and advertised,
                # plus PiliPlus missingVideoQualityBelowHighest / accept_quality supplementation.
                if candidate == 120 or candidate < highest_id or candidate in accept_ids:
                    missing.append(candidate)
        return missing[:2]

    @classmethod
    def _merge_dash_videos(cls, target_data: dict[str, Any], extra_data: dict[str, Any]) -> None:
        t_dash = target_data.get("dash")
        e_dash = extra_data.get("dash")
        if not isinstance(t_dash, dict) or not isinstance(e_dash, dict):
            return
        t_videos = t_dash.setdefault("video", [])
        if not isinstance(t_videos, list):
            return
        index_by_key: dict[tuple[int, int], int] = {}
        for idx, v in enumerate(t_videos):
            if isinstance(v, dict):
                key = (int(v.get("id") or 0), int(v.get("codecid") or 0))
                if key not in index_by_key or not cls._is_playable_dash_video(t_videos[index_by_key[key]]):
                    index_by_key[key] = idx
        for v in e_dash.get("video") or []:
            if not isinstance(v, dict):
                continue
            key = (int(v.get("id") or 0), int(v.get("codecid") or 0))
            if key not in index_by_key:
                index_by_key[key] = len(t_videos)
                t_videos.append(v)
                continue
            existing_idx = index_by_key[key]
            existing = t_videos[existing_idx]
            if not cls._is_playable_dash_video(existing) and cls._is_playable_dash_video(v):
                t_videos[existing_idx] = v
            elif cls._is_playable_dash_video(existing) and cls._is_playable_dash_video(v):
                extra_urls = [u for u in cls._collect_urls(v) if u not in cls._collect_urls(existing)]
                if extra_urls:
                    backups = existing.get("backupUrl") if isinstance(existing.get("backupUrl"), list) else []
                    existing["backupUrl"] = list(dict.fromkeys([*backups, *extra_urls]))

    def _fetch_playurl(
        self,
        bvid: str,
        cid: int,
        cookies: dict[str, str],
        *,
        dash: bool,
    ) -> dict[str, Any]:
        data = self._fetch_playurl_once(bvid, cid, cookies, dash=dash)
        if dash and (cookies or {}).get("SESSDATA") and isinstance(data.get("dash"), dict):
            for missing_qn in self._find_missing_4k_supplement_qns(data):
                try:
                    extra = self._fetch_playurl_once(bvid, cid, cookies, dash=True, qn=missing_qn)
                    self._merge_dash_videos(data, extra)
                except MediaRouteError:
                    continue
        return data

    def _get_cached_video_info(
        self,
        uri: str,
        page: int,
        cookies: dict[str, str],
    ) -> dict[str, Any]:
        key = (uri.strip(), int(page), self._auth_tag(cookies))
        now = time.monotonic()
        with self._lock:
            cached = self._info_cache.get(key)
            if cached and now - cached[0] < 300.0:
                return cached[1]
        info = self.resolve_video_info(uri, page=page, user_cookies=cookies)
        with self._lock:
            if len(self._info_cache) > 128:
                self._info_cache.clear()
            self._info_cache[key] = (now, info)
        return info

    def _get_cached_dash_playurl(
        self,
        bvid: str,
        cid: int,
        cookies: dict[str, str],
        *,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        key = (bvid, int(cid), self._auth_tag(cookies))
        now = time.monotonic()
        if not force_refresh:
            with self._lock:
                cached = self._dash_cache.get(key)
                if cached and now - cached[0] < 240.0:
                    return cached[1]
        data = self._fetch_playurl(bvid, cid, cookies, dash=True)
        if isinstance(data.get("dash"), dict):
            with self._lock:
                if len(self._dash_cache) > 128:
                    self._dash_cache.clear()
                self._dash_cache[key] = (now, data)
        return data

    def invalidate_cache(self, bvid: str = "", cid: int = 0) -> None:
        with self._lock:
            if not bvid:
                self._dash_cache.clear()
                return
            self._dash_cache = {k: v for k, v in self._dash_cache.items() if k[0] != bvid or (cid and k[1] != cid)}

    @classmethod
    def _collect_urls(cls, entry: dict[str, Any]) -> list[str]:
        raw: list[str] = []
        for key in ("url", "baseUrl", "base_url"):
            val = entry.get(key)
            if isinstance(val, str) and val.strip():
                raw.append(val.strip())
        for key in ("backup_url", "backupUrl"):
            b_list = entry.get(key)
            if isinstance(b_list, list):
                for item in b_list:
                    if isinstance(item, str) and item.strip():
                        raw.append(item.strip())
        allowed = list(dict.fromkeys(u for u in raw if is_allowed_bilibili_media_url(u)))
        allowed.sort(key=lambda u: 1 if cls._is_pcdn_url(u) else 0)
        return allowed

    @staticmethod
    def _parse_fps(raw_fps: Any) -> float:
        if isinstance(raw_fps, (int, float)):
            return float(raw_fps)
        s = str(raw_fps or "").strip()
        if not s:
            return 0.0
        if "/" in s:
            num, den = s.split("/", 1)
            try:
                d = float(den)
                return float(num) / d if d > 0 else 0.0
            except ValueError:
                return 0.0
        try:
            return float(s)
        except ValueError:
            return 0.0

    @staticmethod
    def _codec_short(v: dict[str, Any]) -> str:
        c = str(v.get("codecs") or "").lower()
        if c.startswith("avc"):
            return "avc1"
        if c.startswith(("hev", "hvc")):
            return "hevc"
        if c.startswith("av01"):
            return "av01"
        cid = int(v.get("codecid") or 0)
        return "avc1" if cid == 7 else ("hevc" if cid == 12 else ("av01" if cid == 13 else "unknown"))

    @classmethod
    def _video_rank(cls, v: dict[str, Any]) -> tuple[int, int, int, int, int]:
        h = int(v.get("height") or 0)
        fps = int(round(cls._parse_fps(v.get("frameRate") or v.get("frame_rate"))))
        qn = int(v.get("id") or 0)
        # Prefer SDR over HDR/HDR Vivid/Dolby Vision at the same resolution so Quest/SDR pipelines avoid PQ/DV tinting.
        sdr_pref = 0 if (cls._is_dolby_vision_track(v) or qn in (125, 129)) else 1
        # Prefer AVC (codecid=7) > HEVC (codecid=12) > AV1 (codecid=13) for universal HW decode
        cid = int(v.get("codecid") or 0)
        codec_pref = 3 if cid == 7 else (2 if cid == 12 else 1)
        bw = int(v.get("bandwidth") or 0)
        return (h, sdr_pref, 1 if fps >= 48 else 0, codec_pref, bw)

    @classmethod
    def _pick_dash_entry(
        cls,
        data: dict[str, Any],
        max_height: int | None = 1080,
    ) -> tuple[dict[str, Any], dict[str, Any] | None] | None:
        dash = data.get("dash")
        if not isinstance(dash, dict):
            return None
        all_videos = [v for v in (dash.get("video") or []) if isinstance(v, dict) and cls._collect_urls(v)]
        audios = [a for a in (dash.get("audio") or []) if isinstance(a, dict) and cls._collect_urls(a)]
        if not all_videos:
            return None
        # Never feed Dolby Vision (dvh1/dvhe/dav1, qn=126) into SDR/FFmpeg pipelines.
        videos = [v for v in all_videos if not cls._is_dolby_vision_track(v)]
        if not videos:
            return None

        cap = int(max_height) if max_height and int(max_height) > 0 else 4320
        capped = [v for v in videos if int(v.get("height") or 0) <= cap]
        if capped:
            best_v = max(capped, key=cls._video_rank)
        else:
            best_v = min(videos, key=lambda v: (int(v.get("height") or 99999), -cls._video_rank(v)[3]))
        best_a = max(audios, key=lambda a: int(a.get("bandwidth") or 0), default=None) if audios else None
        return (best_v, best_a)

    @classmethod
    def _pick_dash_tracks(cls, data: dict[str, Any], max_height: int = 1080) -> tuple[list[str], list[str]] | None:
        picked = cls._pick_dash_entry(data, max_height=max_height)
        if not picked:
            return None
        best_v, best_a = picked
        v_urls = cls._collect_urls(best_v)
        a_urls = cls._collect_urls(best_a) if best_a else []
        return (v_urls, a_urls)

    def list_qualities(
        self,
        uri: str,
        page: int = 1,
        user_cookies: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Return deduplicated playable quality tiers for the UI quality switcher (highest first)."""
        cookies = self.ensure_cookies(user_cookies)
        info = self._get_cached_video_info(uri, page, cookies)
        tiers_by_h: dict[int, dict[str, Any]] = {}
        try:
            dash_data = self._get_cached_dash_playurl(info["bvid"], info["cid"], cookies)
            dash = dash_data.get("dash") or {}
            raw_videos = [v for v in (dash.get("video") or []) if isinstance(v, dict) and self._collect_urls(v)]
            for v in (v for v in raw_videos if not self._is_dolby_vision_track(v)):
                h = int(v.get("height") or 0)
                if h <= 0:
                    continue
                prev = tiers_by_h.get(h)
                if prev is None or self._video_rank(v) > self._video_rank(prev):
                    tiers_by_h[h] = v
        except MediaRouteError:
            pass

        qualities: list[dict[str, Any]] = []
        for h in sorted(tiers_by_h.keys(), reverse=True):
            v = tiers_by_h[h]
            fps = self._parse_fps(v.get("frameRate") or v.get("frame_rate"))
            qualities.append(
                {
                    "id": quality_tier_id(h),
                    "label": format_quality_label(h, fps),
                    "height": h,
                    "width": int(v.get("width") or 0),
                    "fps": int(round(fps)) if fps > 0 else 0,
                    "codec": self._codec_short(v),
                    "bitrate": int(v.get("bandwidth") or 0),
                }
            )
        if not qualities:
            qualities.append(
                {"id": "720p", "label": "720P", "height": 720, "width": 1280, "fps": 30, "codec": "avc1", "bitrate": 0}
            )
        return {
            "source": "bilibili",
            "uri": info["canonical_uri"],
            "title": info["title"],
            "duration_seconds": info["duration"],
            "default_quality": qualities[0]["id"],
            "qualities": qualities,
        }

    def resolve_hls2d_tracks(
        self,
        uri: str,
        page: int = 1,
        user_cookies: dict[str, str] | None = None,
        max_height: int | None = None,
        *,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Resolve DASH fMP4 tracks + SegmentBase byte-range hints for zero-transcode 2D HLS."""
        cookies = self.ensure_cookies(user_cookies)
        info = self._get_cached_video_info(uri, page, cookies)
        dash_data = self._get_cached_dash_playurl(info["bvid"], info["cid"], cookies, force_refresh=force_refresh)
        picked = self._pick_dash_entry(dash_data, max_height=max_height or 4320)
        if not picked:
            raise MediaRouteError("B 站未返回可用的 DASH 音视频轨")
        best_v, best_a = picked
        v_sb = best_v.get("segment_base") or best_v.get("SegmentBase") or {}
        a_sb = (best_a.get("segment_base") or best_a.get("SegmentBase") or {}) if best_a else {}
        h = int(best_v.get("height") or 0)
        fps = self._parse_fps(best_v.get("frameRate") or best_v.get("frame_rate"))
        return {
            "source": "bilibili",
            "uri": info["canonical_uri"],
            "bvid": info["bvid"],
            "cid": info["cid"],
            "duration_seconds": float(info["duration"] or (dash_data.get("dash") or {}).get("duration") or 0.0),
            "headers": self._headers(),
            "video_urls": self._collect_urls(best_v),
            "audio_urls": self._collect_urls(best_a) if best_a else [],
            "video_init_range": parse_range_tuple(v_sb.get("initialization") or v_sb.get("Initialization")),
            "video_index_range": parse_range_tuple(v_sb.get("index_range") or v_sb.get("indexRange")),
            "audio_init_range": parse_range_tuple(a_sb.get("initialization") or a_sb.get("Initialization")),
            "audio_index_range": parse_range_tuple(a_sb.get("index_range") or a_sb.get("indexRange")),
            "width": int(best_v.get("width") or 0),
            "height": h,
            "fps": fps,
            "bandwidth": int(best_v.get("bandwidth") or 0) + int((best_a or {}).get("bandwidth") or 0),
            "video_codecs": str(best_v.get("codecs") or ""),
            "audio_codecs": str((best_a or {}).get("codecs") or ""),
            "codec": self._codec_short(best_v),
            "label": format_quality_label(h, fps),
        }

    def resolve_direct_durl(
        self,
        bvid_or_uri: str,
        page: int = 1,
        user_cookies: dict[str, str] | None = None,
    ) -> tuple[str, int, float, str]:
        """Return `(stream_url, size_bytes, duration_seconds, title)` for direct HTML5 MP4 playback."""
        cookies = self.ensure_cookies(user_cookies)
        info = self.resolve_video_info(bvid_or_uri, page=page, user_cookies=cookies)
        data = self._fetch_playurl(info["bvid"], info["cid"], cookies, dash=False)
        durl_list = data.get("durl") or []
        if isinstance(durl_list, list) and durl_list and isinstance(durl_list[0], dict):
            first = durl_list[0]
            urls = self._collect_urls(first)
            if urls:
                size = int(first.get("size") or 0)
                dur = float(first.get("length") or 0) / 1000.0 or info["duration"]
                return urls[0], size, dur, info["title"]
        return "", 0, info["duration"], info["title"]

    def _mux_dash_to_cache(
        self,
        v_urls: list[str],
        a_urls: list[str],
        dest: Path,
        headers: dict[str, str],
        cache: Preview2DCache,
    ) -> Path:
        with _staging(dest) as stage_dir:
            v_part = stage_dir / "video.m4s"
            a_part = stage_dir / "audio.m4s"
            stage_mp4 = stage_dir / "preview.mp4"
            if a_urls:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    fv = pool.submit(self._download_stream_to_file, v_urls, v_part, headers)
                    fa = pool.submit(self._download_stream_to_file, a_urls, a_part, headers)
                    fv.result()
                    fa.result()
                mux_cmd = [
                    self.ffmpeg, "-nostdin", "-v", "error", "-y",
                    "-i", str(v_part), "-i", str(a_part),
                    "-map", "0:v:0", "-map", "1:a:0?",
                    "-c", "copy", "-strict", "-2",
                    "-movflags", "+faststart", str(stage_mp4),
                ]
            else:
                self._download_stream_to_file(v_urls, v_part, headers)
                mux_cmd = [
                    self.ffmpeg, "-nostdin", "-v", "error", "-y",
                    "-i", str(v_part),
                    "-map", "0:v:0", "-map", "0:a:0?",
                    "-c", "copy", "-strict", "-2",
                    "-movflags", "+faststart", str(stage_mp4),
                ]
            mux_need = (v_part.stat().st_size if v_part.exists() else 0) + (a_part.stat().st_size if a_part.exists() else 0)
            ensure_disk_headroom(stage_dir, DEFAULT_MIN_DOWNLOAD_FREE_BYTES, extra_needed=mux_need)
            res = subprocess.run(mux_cmd, capture_output=True, timeout=60)
            if res.returncode != 0 or not stage_mp4.is_file() or stage_mp4.stat().st_size == 0:
                if stderr_indicates_no_space(res.stderr):
                    raise OSError(errno.ENOSPC, DISK_FULL_USER_MESSAGE)
                raise MediaRouteError("B 站 2D 1080P 缓存合流失败")
            stage_mp4.replace(dest)
        cache.enforce_quota(keep=dest)
        return dest

    def preview(
        self,
        uri: str,
        page: int = 1,
        user_cookies: dict[str, str] | None = None,
        byte_range: str | None = None,
        max_height: int | None = None,
        preview_cache: Preview2DCache | None = None,
    ) -> dict[str, Any]:
        """Open a 2D live playback stream (1080P+ DASH primary with fast seekable cache, durl fallback)."""
        cookies = self.ensure_cookies(user_cookies)
        headers = self._headers()
        info = self._get_cached_video_info(uri, page, cookies)
        eff_cap = int(max_height) if max_height and int(max_height) > 0 else 4320

        auth_scope = self._auth_tag(cookies)
        # 0. Fast hit on 2D seekable disk cache (instant 200/206 Range seeking at full 1080P+, scoped by auth)
        if preview_cache is not None:
            cached = preview_cache.get_existing("bilibili", info["canonical_uri"], max_height, auth_scope=auth_scope)
            if cached is not None:
                return {
                    "source": "bilibili",
                    "cached_path": cached,
                    "stream_url": str(cached),
                    "quality_height": max_height or 1080,
                    "quality_label": format_quality_label(max_height or 1080),
                    "quality_codec": "mp4",
                }

        # 1. Try WBI DASH first so 2D playback gets full 1080P (or higher if VIP) instead of 720P HTML5 durl.
        dash_data: dict[str, Any] | None = None
        picked: tuple[dict[str, Any], dict[str, Any] | None] | None = None
        try:
            dash_data = self._get_cached_dash_playurl(info["bvid"], info["cid"], cookies)
            picked = self._pick_dash_entry(dash_data, max_height=eff_cap)
        except MediaRouteError as exc:
            logger.debug("Bilibili DASH preview lookup failed for %s: %s", info["bvid"], type(exc).__name__)

        # If caller explicitly asked <=720p or DASH is unavailable (or guest DASH is worse than 720p durl), use durl.
        dash_h = int(picked[0].get("height") or 0) if picked else 0
        want_durl_fallback = (
            picked is None
            or (max_height is not None and max_height <= 720 and dash_h <= 720)
            or (not cookies.get("SESSDATA") and dash_h < 720)
        )
        if want_durl_fallback:
            try:
                durl_data = dash_data if (dash_data and dash_data.get("durl")) else self._fetch_playurl(
                    info["bvid"], info["cid"], cookies, dash=False
                )
                durl_list = durl_data.get("durl") or []
                if isinstance(durl_list, list) and durl_list and isinstance(durl_list[0], dict):
                    urls = self._collect_urls(durl_list[0])
                    if urls:
                        media = _open_bili_track(urls, headers, byte_range)
                        qn_h = 720 if int(durl_data.get("quality") or 0) >= 64 else 480
                        media.headers.setdefault("X-Spatial-Quality-Height", str(qn_h))
                        media.headers.setdefault("X-Spatial-Quality-Label", format_quality_label(qn_h))
                        media.headers.setdefault("X-Spatial-Quality-Codec", "avc1")
                        return {"source": "bilibili", "stream_url": urls[0], "response": media}
            except MediaRouteError as exc:
                if picked is None:
                    raise
                logger.debug("Bilibili durl fallback skipped for %s: %s", info["bvid"], type(exc).__name__)

        if not picked:
            raise MediaRouteError("B 站未返回可用的 MP4 或 DASH 音视频轨")

        best_v, best_a = picked
        v_urls = self._collect_urls(best_v)
        a_urls = self._collect_urls(best_a) if best_a else []
        v_h = int(best_v.get("height") or 0)
        v_fps = self._parse_fps(best_v.get("frameRate") or best_v.get("frame_rate"))
        v_codec = self._codec_short(best_v)
        v_label = format_quality_label(v_h, v_fps)
        duration = float(info.get("duration") or (dash_data or {}).get("dash", {}).get("duration") or 0.0)
        total_bw = int(best_v.get("bandwidth") or 0) + int((best_a or {}).get("bandwidth") or 0)
        est_bytes = (total_bw * duration) / 8.0 if (total_bw > 0 and duration > 0) else 0.0

        # 2. For small/medium 1080P videos (<= 65 MB), parallel-download + lossless faststart mux into 2D cache
        #    so ExoPlayer ProgressiveMediaSource gets instant Range seeking + resume + zero re-work on replay.
        disable_tee = False
        if preview_cache is not None and 0 < est_bytes <= 65 * 1024 * 1024:
            cache_key = preview_cache.key_for("bilibili", info["canonical_uri"], max_height, auth_scope=auth_scope)
            dest = preview_cache.path_for(cache_key)
            with preview_cache.lock_for(cache_key):
                if not (dest.is_file() and dest.stat().st_size > 1024):
                    try:
                        self._mux_dash_to_cache(v_urls, a_urls, dest, headers, preview_cache)
                    except Exception as exc:
                        if is_no_space_error(exc):
                            disable_tee = True
                        logger.debug("Bilibili fast 2D cache skipped for %s: %s", info["bvid"], type(exc).__name__)
                if dest.is_file() and dest.stat().st_size > 1024:
                    return {
                        "source": "bilibili",
                        "cached_path": dest,
                        "stream_url": v_urls[0],
                        "quality_height": v_h,
                        "quality_label": v_label,
                        "quality_codec": v_codec,
                    }

        # 3. Stream live 1080P+ DASH remuxed into fragmented MP4 with duration header patched.
        #    Large videos (> 65 MB) are teed write-through to disk on playback and promoted on clean EOF,
        #    without spawning an unsolicited background full-download if the user exits early.
        cache_key = preview_cache.key_for("bilibili", info["canonical_uri"], max_height, auth_scope=auth_scope) if preview_cache is not None else None
        tracks = [v_urls, a_urls] if a_urls else [v_urls]
        if len(tracks) == 1:
            media = _open_bili_track(v_urls, headers, byte_range)
            media.headers["X-Spatial-Quality-Height"] = str(v_h)
            media.headers["X-Spatial-Quality-Label"] = v_label
            media.headers["X-Spatial-Quality-Codec"] = v_codec
            return {"source": "bilibili", "stream_url": v_urls[0], "response": media}

        stack = ExitStack()
        try:
            local_urls = stack.enter_context(_bili_local_inputs(tracks, headers))
            cmd = ffmpeg_inputs(self.ffmpeg, local_urls) + [
                "-movflags",
                "+frag_keyframe+empty_moov+default_base_moof",
                "-f",
                "mp4",
                "pipe:1",
            ]
            proc = stack.enter_context(subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL))
            stack.callback(lambda: proc.kill() if proc.poll() is None else None)
            assert proc.stdout is not None
            first = proc.stdout.read(65536)
            if b"ftyp" not in first[:64]:
                raise MediaRouteError("B 站 DASH 分轨封装 MP4 失败")
            if duration > 0:
                first = patch_fmp4_moov_duration(first, duration)
        except BaseException:
            stack.close()
            raise

        tee = preview_cache.open_tee(cache_key, self.ffmpeg) if (cache_key and not disable_tee) else None
        finished = [False]

        def _finish(completed: bool) -> None:
            if finished[0]:
                return
            finished[0] = True
            if tee is not None:
                tee.finish(completed)

        def body():
            completed = False
            try:
                if tee is not None:
                    tee.write(first)
                yield first
                for chunk in iter(lambda: proc.stdout.read(65536), b""):
                    if tee is not None:
                        tee.write(chunk)
                    yield chunk
                completed = proc.wait(timeout=10) == 0
            finally:
                stack.close()
                _finish(completed)

        gen = body()

        def close() -> None:
            try:
                gen.close()
            except ValueError:
                return
            stack.close()
            _finish(False)

        return {
            "source": "bilibili",
            "stream_url": v_urls[0],
            "response": MediaRead(
                200,
                {
                    "Content-Type": "video/mp4",
                    "Accept-Ranges": "none",
                    "X-Spatial-Quality-Height": str(v_h),
                    "X-Spatial-Quality-Label": v_label,
                    "X-Spatial-Quality-Codec": v_codec,
                },
                body=gen,
                close=close,
            ),
        }

    def _verify(self, path: Path, expected_duration: float = 0.0) -> None:
        if not path.is_file() or path.stat().st_size == 0:
            raise MediaRouteError("B 站下载未生成视频文件")
        check = subprocess.run(
            [
                self.ffprobe,
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type:format=duration,format_name",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            timeout=20,
        )
        try:
            data = json.loads(check.stdout)
            duration = float(data["format"]["duration"])
            kinds = {s["codec_type"] for s in data["streams"]}
        except (ValueError, KeyError, TypeError):
            raise MediaRouteError("B 站下载产物无法解析媒体信息") from None
        if check.returncode or "video" not in kinds or duration <= 0:
            raise MediaRouteError("B 站下载产物缺少有效视频轨")
        if expected_duration and duration + max(2.0, min(6.0, expected_duration * 0.03)) < expected_duration:
            raise MediaRouteError("B 站下载产物时长不完整")

    def _download_stream_to_file(
        self,
        urls: list[str],
        dest: Path,
        headers: dict[str, str],
        *,
        on_chunk: Callable[[int, int], None] | None = None,
        cancel: threading.Event | None = None,
    ) -> int:
        last_err = "B 站媒体流下载失败"
        for url in urls:
            if not is_allowed_bilibili_media_url(url):
                continue
            try:
                with bili_http.get(url, headers=headers, stream=True, timeout=30) as resp:
                    if resp.status_code not in (200, 206):
                        last_err = f"B 站 CDN HTTP {resp.status_code}"
                        continue
                    total = int(resp.headers.get("Content-Length") or 0)
                    existing = dest.stat().st_size if dest.exists() else 0
                    ensure_disk_headroom(dest.parent, DEFAULT_MIN_DOWNLOAD_FREE_BYTES, extra_needed=max(0, total - existing))
                    written = 0
                    next_disk_check = 8 * 1024 * 1024
                    with dest.open("wb") as fp:
                        for chunk in resp.iter_content(chunk_size=262144):
                            if cancel is not None and cancel.is_set():
                                raise InterruptedError("B 站下载已取消")
                            if chunk:
                                fp.write(chunk)
                                written += len(chunk)
                                if written >= next_disk_check:
                                    ensure_disk_headroom(dest.parent, DEFAULT_MIN_DOWNLOAD_FREE_BYTES)
                                    next_disk_check = written + 8 * 1024 * 1024
                                if on_chunk:
                                    on_chunk(written, total)
                    if written > 0 and (not total or resp.headers.get("Content-Encoding") or written == total):
                        return written
                    last_err = "B 站媒体流下载被截断"
            except InterruptedError:
                raise
            except requests.RequestException as exc:
                last_err = f"B 站 CDN 连接中断 ({type(exc).__name__})"
                continue
            except OSError as exc:
                if exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) == 112:
                    raise
                last_err = f"B 站文件写入失败 ({type(exc).__name__})"
                continue
        raise MediaRouteError(last_err)

    def _download_via_playurl(
        self,
        uri: str,
        output: Path,
        page: int,
        section: float | None,
        user_cookies: dict[str, str] | None,
        progress: Progress | None,
        cancel: threading.Event | None,
    ) -> float:
        started = time.monotonic()
        cookies = self.ensure_cookies(user_cookies)
        headers = self._headers()
        info = self.resolve_video_info(uri, page=page, user_cookies=cookies)
        duration = info["duration"]

        # Logged-in users prefer 1080p DASH; guests check if HTML5 durl offers higher quality (720p vs 480p DASH).
        tracks: list[list[str]] = []
        dash_tracks: list[list[str]] = []
        dash_max_h = 0
        try:
            dash_data = self._fetch_playurl(info["bvid"], info["cid"], cookies, dash=True)
            picked = self._pick_dash_tracks(dash_data, max_height=1080)
            if picked:
                v_urls, a_urls = picked
                dash_tracks = [v_urls, a_urls] if a_urls else [v_urls]
                dash_videos = (dash_data.get("dash") or {}).get("video") or []
                dash_max_h = max((int(v.get("height") or 0) for v in dash_videos if isinstance(v, dict) and int(v.get("height") or 0) <= 1080), default=0)
        except MediaRouteError:
            dash_tracks = []

        if cookies.get("SESSDATA") and dash_tracks:
            tracks = dash_tracks
        elif dash_tracks and dash_max_h >= 720:
            tracks = dash_tracks
        else:
            try:
                durl_data = self._fetch_playurl(info["bvid"], info["cid"], cookies, dash=False)
                durl_list = durl_data.get("durl") or []
                durl_qn = int(durl_data.get("quality") or 0)
                if isinstance(durl_list, list) and durl_list and isinstance(durl_list[0], dict):
                    urls = self._collect_urls(durl_list[0])
                    if urls and (not dash_tracks or durl_qn >= 64):
                        tracks = [urls]
            except MediaRouteError:
                pass
            if not tracks:
                tracks = dash_tracks

        if not tracks:
            raise MediaRouteError("B 站 playurl 未返回可用音视频轨")

        with _staging(output) as stage_dir:
            stage_mp4 = stage_dir / "source.mp4"

            if section and section > 0:
                # Range-backed FFmpeg head slice: grabs only the opening `section` seconds without downloading full file.
                with _bili_local_inputs(tracks, headers) as local_urls:
                    cmd = [self.ffmpeg, "-nostdin", "-v", "error", "-y"]
                    for local_url in local_urls:
                        cmd.extend(["-http_proxy", "", "-rw_timeout", "20000000", "-i", local_url])
                    if len(local_urls) > 1:
                        cmd.extend(["-map", "0:v:0", "-map", "1:a:0?"])
                    else:
                        cmd.extend(["-map", "0:v:0", "-map", "0:a:0?"])
                    cmd.extend(["-t", f"{section:.2f}", "-c", "copy", "-movflags", "+faststart", str(stage_mp4)])
                    with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as proc:
                        stderr_chunks: list[bytes] = []
                        assert proc.stderr is not None
                        stderr_reader = threading.Thread(
                            target=lambda: stderr_chunks.append(proc.stderr.read()), daemon=True
                        )
                        stderr_reader.start()
                        try:
                            last_disk_check = time.monotonic()
                            while proc.poll() is None:
                                if cancel is not None and cancel.is_set():
                                    raise InterruptedError("B 站预热下载已取消")
                                now_mono = time.monotonic()
                                if now_mono - last_disk_check >= 1.0:
                                    last_disk_check = now_mono
                                    ensure_disk_headroom(stage_dir, DEFAULT_MIN_DOWNLOAD_FREE_BYTES)
                                time.sleep(0.15)
                        finally:
                            if proc.poll() is None:
                                proc.kill()
                            stderr_reader.join(timeout=2.0)
                        if proc.returncode:
                            if stderr_indicates_no_space(b"".join(stderr_chunks)):
                                raise OSError(errno.ENOSPC, DISK_FULL_USER_MESSAGE)
                            raise MediaRouteError("B 站预热片段封装失败")
            elif len(tracks) == 1:
                def _single_chunk(done: int, total: int) -> None:
                    if progress and total > 0:
                        spd = done / max(0.05, time.monotonic() - started)
                        progress(min(0.98, done / total), spd)

                self._download_stream_to_file(tracks[0], stage_mp4, headers, on_chunk=_single_chunk, cancel=cancel)
            else:
                v_part = stage_dir / "video.m4s"
                a_part = stage_dir / "audio.m4s"

                def _v_chunk(done: int, total: int) -> None:
                    if progress and total > 0:
                        spd = done / max(0.05, time.monotonic() - started)
                        progress(min(0.82, 0.82 * (done / total)), spd)

                v_bytes = self._download_stream_to_file(tracks[0], v_part, headers, on_chunk=_v_chunk, cancel=cancel)

                def _a_chunk(done: int, total: int) -> None:
                    if progress and total > 0:
                        spd = (v_bytes + done) / max(0.05, time.monotonic() - started)
                        progress(min(0.96, 0.82 + 0.14 * (done / total)), spd)

                self._download_stream_to_file(tracks[1], a_part, headers, on_chunk=_a_chunk, cancel=cancel)

                mux_need = (v_part.stat().st_size if v_part.exists() else 0) + (a_part.stat().st_size if a_part.exists() else 0)
                ensure_disk_headroom(stage_dir, DEFAULT_MIN_DOWNLOAD_FREE_BYTES, extra_needed=mux_need)

                mux_cmd = [
                    self.ffmpeg,
                    "-nostdin",
                    "-v",
                    "error",
                    "-y",
                    "-i",
                    str(v_part),
                    "-i",
                    str(a_part),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0?",
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(stage_mp4),
                ]
                with subprocess.Popen(mux_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as proc:
                    stderr_chunks: list[bytes] = []
                    assert proc.stderr is not None
                    stderr_reader = threading.Thread(
                        target=lambda: stderr_chunks.append(proc.stderr.read()), daemon=True
                    )
                    stderr_reader.start()
                    deadline = time.monotonic() + 180.0
                    last_disk_check = time.monotonic()
                    try:
                        while proc.poll() is None:
                            if cancel is not None and cancel.is_set():
                                raise InterruptedError("B 站下载已取消")
                            now_mono = time.monotonic()
                            if now_mono > deadline:
                                raise subprocess.TimeoutExpired(mux_cmd, 180)
                            if now_mono - last_disk_check >= 1.0:
                                last_disk_check = now_mono
                                ensure_disk_headroom(stage_dir, DEFAULT_MIN_DOWNLOAD_FREE_BYTES)
                            time.sleep(0.15)
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                        stderr_reader.join(timeout=2.0)
                    if proc.returncode != 0:
                        if stderr_indicates_no_space(b"".join(stderr_chunks)):
                            raise OSError(errno.ENOSPC, DISK_FULL_USER_MESSAGE)
                        raise MediaRouteError("B 站 DASH 音视频合流失败")

            expected = min(section, duration) if (section and duration) else (section or duration)
            self._verify(stage_mp4, expected_duration=expected)
            if cancel is not None and cancel.is_set():
                raise InterruptedError("B 站下载已取消")
            stage_mp4.replace(output)

        speed = output.stat().st_size / max(0.1, time.monotonic() - started)
        if progress:
            progress(1.0, speed)
        return speed

    def _download_via_yt_dlp(
        self,
        uri: str,
        output: Path,
        page: int,
        section: float | None,
        cookie_text: str,
        progress: Progress | None,
        cancel: threading.Event | None,
    ) -> float:
        started = time.monotonic()
        fmt = (
            "bestvideo[height<=1080][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
            "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"
        )
        with _staging(output) as stage_dir:
            stage_mp4 = stage_dir / "source.mp4"
            cmd = [
                sys.executable,
                "-B",
                str(Path(__file__).with_name("yt_dlp_worker.py")),
                "--no-playlist",
                "--newline",
                "--progress",
                "--retries",
                "3",
                "--fragment-retries",
                "3",
                "--socket-timeout",
                "10",
                "--merge-output-format",
                "mp4",
                "-f",
                fmt,
                "-o",
                str(stage_mp4),
            ]
            if Path(self.ffmpeg).exists():
                cmd.extend(["--ffmpeg-location", str(Path(self.ffmpeg).parent)])
            if page > 1:
                cmd.extend(["--playlist-items", str(page)])
            if section and section > 0:
                cmd.extend(["--download-sections", f"*0-{int(round(section))}"])
            cmd.extend(["--", uri])

            pct_re = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")
            speed_re = re.compile(r"at\s+(\d+(?:\.\d+)?)(KiB|MiB|GiB|B)/s", re.IGNORECASE)
            unit_mult = {"b": 1.0, "kib": 1024.0, "mib": 1024.0**2, "gib": 1024.0**3}
            measured_speed = 0.0

            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="ignore",
            )
            assert proc.stdout is not None and proc.stdin is not None
            tail_lines: list[str] = []
            try:
                with disk_headroom_watchdog(stage_dir, proc, DEFAULT_MIN_DOWNLOAD_FREE_BYTES) as watchdog:
                    with proc.stdin:
                        proc.stdin.write(cookie_text)
                    for line in proc.stdout:
                        if cancel is not None and cancel.is_set():
                            watchdog.terminate_tree()
                            raise InterruptedError("B 站 yt-dlp 下载已取消")
                        tail_lines.append(line)
                        if len(tail_lines) > 30:
                            del tail_lines[:-30]
                        m_spd = speed_re.search(line)
                        if m_spd:
                            measured_speed = float(m_spd.group(1)) * unit_mult.get(m_spd.group(2).lower(), 1024.0)
                        m_pct = pct_re.search(line)
                        if m_pct and progress:
                            progress(min(0.99, float(m_pct.group(1)) / 100.0), measured_speed)
                    ret = proc.wait(timeout=300)
                if watchdog.triggered:
                    raise OSError(errno.ENOSPC, DISK_FULL_USER_MESSAGE)
            finally:
                if proc.poll() is None:
                    proc.kill()

            if ret != 0 or not stage_mp4.is_file() or stage_mp4.stat().st_size == 0:
                if stderr_indicates_no_space("".join(tail_lines)):
                    raise OSError(errno.ENOSPC, DISK_FULL_USER_MESSAGE)
                raise MediaRouteError("B 站 yt-dlp 兜底下载失败")
            self._verify(stage_mp4, expected_duration=0.0)
            if cancel is not None and cancel.is_set():
                raise InterruptedError("B 站下载已取消")
            stage_mp4.replace(output)

        speed = output.stat().st_size / max(0.1, time.monotonic() - started)
        if progress:
            progress(1.0, speed)
        return speed

    def download(
        self,
        uri: str,
        output: Path,
        page: int = 1,
        section: float | None = None,
        user_cookies: dict[str, str] | None = None,
        cookie_text: str = "",
        progress: Progress | None = None,
        cancel: threading.Event | None = None,
    ) -> float:
        """Download Bilibili video atomically: WBI playurl (DASH/durl) primary, yt-dlp fallback."""
        first_err: str | None = None
        try:
            return self._download_via_playurl(uri, output, page, section, user_cookies, progress, cancel)
        except InterruptedError:
            raise
        except Exception as exc:
            if is_no_space_error(exc):
                raise OSError(errno.ENOSPC, DISK_FULL_USER_MESSAGE) from exc
            first_err = type(exc).__name__
            logger.info("Bilibili direct playurl download fallback to yt-dlp: %s", first_err)

        try:
            return self._download_via_yt_dlp(uri, output, page, section, cookie_text, progress, cancel)
        except InterruptedError:
            raise
        except Exception as exc:
            if is_no_space_error(exc):
                raise OSError(errno.ENOSPC, DISK_FULL_USER_MESSAGE) from exc
            raise MediaRouteError(f"B 站取流失败：{first_err}；yt-dlp：{type(exc).__name__}") from None
