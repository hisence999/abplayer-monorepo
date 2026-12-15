from __future__ import annotations

import errno
import hashlib
import html
import http.cookiejar
import io
import json
import logging
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

import psutil
import requests
from . import bili_http
from PIL import Image, ImageDraw

from .bilibili_media import BilibiliMedia
from .cache_manager import (
    DEFAULT_MIN_DOWNLOAD_FREE_BYTES,
    DISK_FULL_USER_MESSAGE,
    disk_headroom_watchdog,
    ensure_disk_headroom,
    stderr_indicates_no_space,
)
from .protected_storage import read_cookie, recycle_cookie, write_cookie
from .recycle import recycle_inside_cache

logger = logging.getLogger(__name__)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
)

# Default 1080p stream byte rate (~2.5 Mbps = 320 KB/s)
DEFAULT_1080P_MEDIA_BPS = (2.5 * 1024 * 1024) / 8.0

_BILI_BV_RE = re.compile(r"(BV1[A-Za-z0-9]{9})")
_BILI_AV_RE = re.compile(r"\b(av\d{4,12})\b", re.IGNORECASE)
_URL_RE = re.compile(r"(https?://[^\s\u3000\"'<>【】\[\]（）()]+)", re.IGNORECASE)
_PAGE_QUERY_RE = re.compile(r"(?:[?&]p=|\bp=)(\d+)", re.IGNORECASE)

_OU_3D_KEYWORDS = (
    "上下3d",
    "3d上下",
    "上下分屏",
    "over-under",
    "over under",
    "top-bottom 3d",
    "top bottom 3d",
    "3d ou",
    "ou 3d",
    "tab 3d",
)

_SBS_3D_KEYWORDS = (
    "vr180",
    "vr 180",
    "vr_180",
    "vr-180",
    "3d sbs",
    "sbs 3d",
    "左右3d",
    "3d左右",
    "左右分屏",
    "左右半宽",
    "左右全宽",
    "side by side",
    "side-by-side",
    "立体3d",
    "3d立体",
    "平行眼",
    "交叉眼",
    "half-sbs",
    "full-sbs",
    "hsbs",
    "fsbs",
    "vr3d",
    "3d vr",
    "vr 3d",
    "180° 3d",
    "180 3d",
    "【3d】",
    "[3d]",
    "裸眼3d左右",
)

_VR360_KEYWORDS = (
    "vr360",
    "vr 360",
    "vr_360",
    "vr-360",
    "360°",
    "360度",
    "360 vr",
    "360 3d",
    "360全景",
    "全景360",
    "equirectangular",
)

_VR180_KEYWORDS = (
    "vr180",
    "vr 180",
    "vr_180",
    "vr-180",
    "180°",
    "180度",
    "180 3d",
    "180° 3d",
    "180vr",
    "180全景",
    "全景180",
    "halfequirect",
)


def detect_projection(
    title: str,
    tags: list[str] | None = None,
    description: str = "",
) -> str:
    """Return suggested projection ('VR180' | 'VR360' | 'flat') from metadata."""
    combined_parts = [title or ""]
    if tags:
        combined_parts.extend(str(t) for t in tags if t)
    if description:
        combined_parts.append(description)
    haystack = " ".join(combined_parts).lower()

    for kw in _VR180_KEYWORDS:
        if kw in haystack:
            return "VR180"
    for kw in _VR360_KEYWORDS:
        if kw in haystack:
            return "VR360"
    return "flat"


def detect_native_3d(
    title: str,
    tags: list[str] | None = None,
    description: str = "",
) -> tuple[bool, str]:
    """Return (is_native_3d, suggested_stereo_mode) from video title, tags, or description."""
    combined_parts = [title or ""]
    if tags:
        combined_parts.extend(str(t) for t in tags if t)
    if description:
        combined_parts.append(description)
    haystack = " ".join(combined_parts).lower()

    for kw in _OU_3D_KEYWORDS:
        if kw in haystack:
            return True, "ou"

    for kw in _SBS_3D_KEYWORDS:
        if kw in haystack:
            return True, "sbs"

    return False, "sbs"


def _local_path(text: str) -> str | None:
    if text.lower().startswith("file:///"):
        text = urllib.parse.unquote(urllib.parse.urlsplit(text).path)
        if re.match(r"^/[A-Za-z]:/", text):
            text = text[1:].replace("/", "\\")
    # A missing or detached file is still local. Never feed its name to a BV parser.
    if Path(text).is_absolute() or re.match(r"^[A-Za-z]:[\\/]", text):
        return text
    return None


def is_direct_video_input(raw_text: str) -> bool:
    """Return True if raw_text looks like a Bilibili link, share text, or bare BV/AV ID."""
    text = (raw_text or "").strip()
    if not text or _local_path(text):
        return False
    if _BILI_BV_RE.search(text) or _BILI_AV_RE.search(text):
        return True
    lower = text.lower()
    if any(
        domain in lower
        for domain in (
            "bilibili.com/",
            "b23.tv/",
            "bili2233.cn/",
        )
    ):
        return True
    return False


def extract_clean_uri(raw_text: str) -> tuple[str, str, int]:
    """
    Extract (source_kind, canonical_uri, page_number) from raw user text, share copy, URL, or file path.
    source_kind is one of: 'bilibili' | 'local'.
    """
    text = (raw_text or "").strip()
    if not text:
        return ("local", "", 1)
    local = _local_path(text)
    if local:
        return "local", local, 1

    page_num = 1
    page_match = _PAGE_QUERY_RE.search(text)
    if page_match:
        try:
            page_num = max(1, int(page_match.group(1)))
        except ValueError:
            page_num = 1

    # 1. Extract first HTTP(S) URL if present
    url_match = _URL_RE.search(text)
    if url_match:
        candidate_url = url_match.group(1).rstrip(".,;!)）】]>\"'")
        parsed = urllib.parse.urlsplit(candidate_url)
        host = (parsed.netloc or "").lower()
        q_params = urllib.parse.parse_qs(parsed.query)
        if "p" in q_params and q_params["p"]:
            try:
                page_num = max(1, int(q_params["p"][0]))
            except ValueError:
                pass

        # Bilibili short links (b23.tv / bili2233.cn)
        if any(h in host for h in ("b23.tv", "bili2233.cn")):
            bv_in_short = _BILI_BV_RE.search(parsed.path)
            if bv_in_short:
                bvid = bv_in_short.group(1)
                suffix = f"?p={page_num}" if page_num > 1 else ""
                return ("bilibili", f"https://www.bilibili.com/video/{bvid}{suffix}", page_num)
            query = f"p={page_num}" if page_num > 1 else ""
            clean_short = urllib.parse.urlunsplit((parsed.scheme or "https", parsed.netloc, parsed.path, query, ""))
            return ("bilibili", clean_short, page_num)

        # Standard Bilibili video links
        if "bilibili.com" in host:
            bv_in_url = _BILI_BV_RE.search(candidate_url)
            if bv_in_url:
                bvid = bv_in_url.group(1)
                suffix = f"?p={page_num}" if page_num > 1 else ""
                return ("bilibili", f"https://www.bilibili.com/video/{bvid}{suffix}", page_num)
            av_in_url = _BILI_AV_RE.search(candidate_url)
            if av_in_url:
                avid = av_in_url.group(1).lower()
                suffix = f"?p={page_num}" if page_num > 1 else ""
                return ("bilibili", f"https://www.bilibili.com/video/{avid}{suffix}", page_num)
            clean_bili = urllib.parse.urlunsplit((parsed.scheme or "https", parsed.netloc, parsed.path.rstrip("/"), "", ""))
            if page_num > 1:
                clean_bili = f"{clean_bili}?p={page_num}"
            return ("bilibili", clean_bili, page_num)

    # 3. Bare Bilibili BV or av IDs (even without http://)
    bv_match = _BILI_BV_RE.search(text)
    if bv_match:
        bvid = bv_match.group(1)
        suffix = f"?p={page_num}" if page_num > 1 else ""
        return ("bilibili", f"https://www.bilibili.com/video/{bvid}{suffix}", page_num)

    av_match = _BILI_AV_RE.search(text)
    if av_match and not Path(text).drive:
        avid = av_match.group(1).lower()
        suffix = f"?p={page_num}" if page_num > 1 else ""
        return ("bilibili", f"https://www.bilibili.com/video/{avid}{suffix}", page_num)

    # 3. Bare b23.tv/xxxx without scheme
    bare_b23 = re.search(r"\b(b23\.tv/[A-Za-z0-9_-]+)", text)
    if bare_b23:
        suffix = f"?p={page_num}" if page_num > 1 else ""
        return ("bilibili", f"https://{bare_b23.group(1)}{suffix}", page_num)

    return ("local", text, 1)


def classify_ingest_strategy(
    net_speed_bps: float,
    estimated_bytes: int,
    duration_seconds: float,
) -> str:
    """
    3-Way Adaptive Network x Filesize Ingest Predictor:
      - 'full_fast'     (Case 2): small file & decent network (est_dl_sec <= 18.0 and net_rtf >= 0.85,
                                  or duration_seconds <= 45.0 and net_rtf >= 1.0)
      - 'head_first'    (Case 1): large file & fast network (net_rtf >= 1.15 and est_dl_sec > 18.0)
      - 'weak_net_full' (Case 3): large file & slow network (net_rtf < 1.15 and est_dl_sec > 18.0)
    """
    dur = max(1.0, float(duration_seconds or 0.0))
    media_bps = (float(estimated_bytes) / dur) if estimated_bytes > 0 else DEFAULT_1080P_MEDIA_BPS
    eff_bytes = float(estimated_bytes) if estimated_bytes > 0 else (media_bps * dur)
    speed = max(1.0, float(net_speed_bps or 0.0))

    net_rtf = speed / max(1.0, media_bps)
    est_dl_sec = eff_bytes / speed

    # Case 2: Small file & decent network -> download full file first (zero slice overhead)
    if (est_dl_sec <= 18.0 and net_rtf >= 0.85) or (0.0 < duration_seconds <= 45.0 and net_rtf >= 1.0):
        return "full_fast"

    # Case 1: Large file & fast network -> download opening 24s head slice first for instant GPU pre-warm
    if net_rtf >= 1.15 and est_dl_sec > 18.0:
        return "head_first"

    # Case 3: Weak network -> full cache with resume before GPU rendering
    return "weak_net_full"


def format_views_text(views: int | float | str | None, suffix: str = "播放") -> str:
    if views is None or views == "":
        return ""
    if isinstance(views, str):
        v_str = views.strip()
        if not v_str.isdigit():
            return v_str
        views = int(v_str)
    try:
        v = float(views)
    except (TypeError, ValueError):
        return str(views)
    if v <= 0:
        return ""
    if v >= 100_000_000:
        return f"{v / 100_000_000:.1f}亿{suffix}".replace(".0亿", "亿")
    if v >= 10_000:
        return f"{v / 10_000:.1f}万{suffix}".replace(".0万", "万")
    return f"{int(v)}{suffix}"


def _parse_duration_str(raw: int | float | str | None) -> float:
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return max(0.0, float(raw))
    s = str(raw).strip()
    if not s:
        return 0.0
    try:
        return max(0.0, float(s))
    except ValueError:
        pass
    parts = [p.strip() for p in s.split(":") if p.strip()]
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return 0.0
    if len(nums) == 3:
        return float(nums[0] * 3600 + nums[1] * 60 + nums[2])
    if len(nums) == 2:
        return float(nums[0] * 60 + nums[1])
    if len(nums) == 1:
        return float(nums[0])
    return 0.0


def _strip_html_tags(text: str) -> str:
    if not text:
        return ""
    return html.unescape(re.sub(r"<[^>]+>", "", text)).strip()


def _detect_proxy_dict() -> dict[str, str] | None:
    """Return requests proxies dict if HTTP_PROXY/HTTPS_PROXY, Windows Registry system proxy, or local proxy port is active."""
    env_proxy = (
        os.getenv("SPATIAL_YT_PROXY")
        or os.getenv("HTTPS_PROXY")
        or os.getenv("HTTP_PROXY")
        or os.getenv("ALL_PROXY")
    )
    if env_proxy:
        return {"http": env_proxy, "https": env_proxy}

    try:
        sys_proxies = urllib.request.getproxies()
        sys_p = sys_proxies.get("https") or sys_proxies.get("http") or sys_proxies.get("all")
        if sys_p:
            if "://" not in sys_p:
                sys_p = f"http://{sys_p}"
            return {"http": sys_p, "https": sys_p}
    except Exception:
        pass

    for port in (7897, 7890, 10809, 10808):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.04):
                proxy_url = f"http://127.0.0.1:{port}"
                return {"http": proxy_url, "https": proxy_url}
        except OSError:
            continue
    return None


class AdaptiveDownloadResult(dict):
    """
    Dict-compatible and attribute-accessible result returned by download_media_adaptive.
    Supports both isinstance(res, dict) (res['local_path'], res['path'], res['ingest_mode'], res['head_path'])
    and attribute access (res.local_path, res.path, res.video_path, res.ingest_mode, res.head_path).
    """

    def __init__(
        self,
        *,
        source: str,
        canonical_uri: str,
        local_path: Path,
        ingest_mode: str = "full_fast",
        stage: str = "downloading",
        full_path: Path | None = None,
        head_path: Path | None = None,
        net_speed_bps: float = 0.0,
        duration_seconds: float = 0.0,
        title: str = "",
        creator: str = "",
        cover_url: str = "",
        is_native_3d: bool = False,
        sidecars: list[Path] | None = None,
    ) -> None:
        sidecar_list = list(sidecars or [])
        super().__init__(
            source=source,
            canonical_uri=canonical_uri,
            local_path=local_path,
            path=local_path,
            video_path=local_path,
            ingest_mode=ingest_mode,
            stage=stage,
            full_path=full_path,
            head_path=head_path,
            net_speed_bps=net_speed_bps,
            duration_seconds=duration_seconds,
            title=title,
            creator=creator,
            cover_url=cover_url,
            is_native_3d=is_native_3d,
            sidecars=sidecar_list,
        )

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def __setattr__(self, name: str, value: Any) -> None:
        self[name] = value

    def to_dict(self) -> dict[str, Any]:
        return dict(self)


class CookieAuthManager:
    """
    Manages persisted Bilibili sessions from imported cookies or QR login.
    """

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.auth_json_path = self.cache_dir / "auth_cookies.json"
        self.cookie_files: dict[str, Path] = {
            "bilibili": self.cache_dir / "cookies_bilibili.txt",
        }
        self.runtime_file = self.cache_dir / "cookies_bilibili.run.txt"
        self._logout_pending = self.cache_dir / ".bilibili-logout-pending"
        self._lock = threading.RLock()
        self._generation = 0
        self._qr_key = ""
        self._cookies: dict[str, dict[str, str]] = {"bilibili": {}}
        self._netscape_lines: dict[str, list[str]] = {"bilibili": []}
        self._meta: dict[str, dict[str, Any]] = {
            "bilibili": {"logged_in": False, "mode": "guest", "username": ""},
        }
        self._load_persisted()

    def _load_persisted(self) -> None:
        with self._lock:
            src = "bilibili"
            try:
                if self._logout_pending.exists():
                    self.clear_cookies()
                    return
                recycle_cookie(self.runtime_file)
                raw = json.loads(read_cookie(self.auth_json_path) or "{}")
                cookies = raw.get("cookies", {}).get(src, {})
                meta = raw.get("meta", {}).get(src, {})
                if not isinstance(meta, dict):
                    meta = {}
                text = read_cookie(self.cookie_files[src])
                parsed = self._normalize_cookie_dict(self._parse_cookies_text(text, source_filter=src))
                # Never merge an outdated Netscape file into a different account.
                if not cookies:
                    cookies = parsed
                if not isinstance(cookies, dict):
                    return
                cookies = self._normalize_cookie_dict({str(k): str(v) for k, v in cookies.items() if k and v})
                if not self._has_auth_tokens(src, cookies):
                    return
                self._cookies[src] = cookies
                if cookies == parsed:
                    self._netscape_lines[src] = self._extract_netscape_lines(text, source_filter=src)
                self._meta[src] = {
                    "logged_in": True,
                    "mode": meta.get("mode") or "cookie_file",
                    "username": meta.get("username") or cookies.get("DedeUserID") or "B站用户",
                }
                if not text or not raw:
                    self._save_persisted()
            except Exception as exc:
                logger.warning("Cookie loading failed: %s", type(exc).__name__)

    def _save_persisted(self) -> None:
        with self._lock:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "cookies": self._cookies,
                "meta": self._meta,
                "updated_at": int(time.time()),
            }
            write_cookie(self.auth_json_path, json.dumps(payload, ensure_ascii=False))
            write_cookie(self.cookie_files["bilibili"], self._render_netscape_text("bilibili"))

    def _render_netscape_text(self, source: str) -> str:
        domain = ".bilibili.com"
        lines = ["# Netscape HTTP Cookie File", "# Generated by Spatial 3D Server CookieAuthManager", ""]
        preserved = self._netscape_lines.get(source) or []
        seen_names: set[str] = set()
        for row_line in preserved:
            parts = row_line.removeprefix("#HttpOnly_").split("\t")
            if len(parts) >= 7:
                seen_names.add(parts[5].strip())
                lines.append(row_line)
        exp = int(time.time()) + 365 * 86400
        for name, val in self._cookies.get(source, {}).items():
            clean_name = str(name).strip()
            clean_val = str(val).strip()
            if not clean_name or clean_name in seen_names or "\n" in clean_name or "\n" in clean_val:
                continue
            lines.append(f"{domain}\tTRUE\t/\tTRUE\t{exp}\t{clean_name}\t{clean_val}")
        return "\n".join(lines) + "\n"

    def get_netscape_text(self, source: str) -> str:
        if (source or "").lower() != "bilibili":
            return ""
        src = "bilibili"
        with self._lock:
            if not self._cookies.get(src) and not self._netscape_lines.get(src):
                return ""
            return self._render_netscape_text(src)

    @staticmethod
    def _domain_matches_source(host: str, source_filter: str | None) -> bool:
        if not source_filter:
            return True
        clean = host.lstrip(".").lower()
        if source_filter == "bilibili":
            return clean == "bilibili.com" or clean.endswith(".bilibili.com")
        return True

    @classmethod
    def _extract_netscape_lines(cls, raw_text: str, source_filter: str | None = None) -> list[str]:
        rows: list[str] = []
        for line in (raw_text or "").splitlines():
            s = line.strip()
            if not s or (s.startswith("#") and not s.startswith("#HttpOnly_")):
                continue
            prefix = "#HttpOnly_" if s.startswith("#HttpOnly_") else ""
            body = s[len(prefix) :]
            parts = body.split("\t")
            if len(parts) >= 7 and parts[5].strip() and parts[6].strip():
                if cls._domain_matches_source(parts[0].strip(), source_filter):
                    if parts[5].strip().upper() == "SESSDATA" and "," in parts[6]:
                        parts[6] = parts[6].replace(",", "%2C")
                        s = prefix + "\t".join(parts)
                    rows.append(s)
        return rows

    @staticmethod
    def _has_auth_tokens(source: str, cookies: dict[str, str]) -> bool:
        if source == "bilibili":
            return bool(cookies.get("SESSDATA"))
        return False

    @classmethod
    def _parse_cookies_text(cls, raw_text: str, source_filter: str | None = None) -> dict[str, str]:
        text = (raw_text or "").strip()
        if not text:
            return {}
        result: dict[str, str] = {}

        # 1. Try JSON object or array (Cookie-Editor JSON export / CDP Network.getCookies)
        if text.startswith("{") or text.startswith("["):
            try:
                obj = json.loads(text)
                if isinstance(obj, dict):
                    return {str(k).strip(): str(v).strip() for k, v in obj.items() if k and v is not None}
                if isinstance(obj, list):
                    for item in obj:
                        if not isinstance(item, dict):
                            continue
                        dom = str(item.get("domain") or "")
                        if dom and not cls._domain_matches_source(dom, source_filter):
                            continue
                        k = str(item.get("name") or "").strip()
                        v = str(item.get("value") or "").strip()
                        if k and v:
                            result[k] = v
                    return result
            except Exception:
                pass

        # 2. Check Netscape tab-separated lines
        for line in text.splitlines():
            s = line.strip()
            if not s:
                continue
            if s.startswith("#") and not s.startswith("#HttpOnly_"):
                continue
            if s.startswith("#HttpOnly_"):
                s = s[len("#HttpOnly_") :]
            parts = s.split("\t")
            if len(parts) >= 7:
                if not cls._domain_matches_source(parts[0].strip(), source_filter):
                    continue
                name = parts[5].strip()
                val = parts[6].strip()
                if name:
                    result[name] = val
                continue
            # Also support semicolon-separated Cookie header strings: k1=v1; k2=v2
            if ";" in s or "=" in s:
                if s.lower().startswith("cookie:"):
                    s = s[7:].strip()
                for token in s.split(";"):
                    token = token.strip()
                    if "=" in token and "\t" not in token:
                        k, v = token.split("=", 1)
                        k = k.strip()
                        v = v.strip()
                        if k and not k.startswith("#"):
                            result[k] = v
        return result

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "bilibili": {
                    "logged_in": bool(self._meta["bilibili"].get("logged_in", False)),
                    "mode": str(self._meta["bilibili"].get("mode") or "guest"),
                    "username": str(self._meta["bilibili"].get("username") or ""),
                },
            }

    def get_requests_cookies(self, source: str) -> dict[str, str]:
        if (source or "").lower() != "bilibili":
            return {}
        with self._lock:
            return dict(self._cookies.get("bilibili", {}))

    def get_yt_dlp_cookie_args(self, source: str) -> list[str]:
        if (source or "").lower() != "bilibili":
            return []
        src = "bilibili"
        with self._lock:
            if not self._cookies.get(src) and not self._netscape_lines.get(src):
                return []
            # Write a dedicated runtime copy for CLI yt-dlp so yt-dlp's cookie-jar save-back
            # never truncates the canonical cookies_<src>.txt file.
            write_cookie(self.runtime_file, self._render_netscape_text(src), runtime=True)
            return ["--cookies", str(self.runtime_file)]

    def _verify_bilibili_username(self, cookies: dict[str, str], timeout: float = 2.5) -> str | None:
        if not cookies.get("SESSDATA"):
            return None
        try:
            resp = requests.get(
                "https://api.bilibili.com/x/web-interface/nav",
                headers={"User-Agent": DEFAULT_USER_AGENT, "Referer": "https://www.bilibili.com/"},
                cookies=cookies,
                timeout=timeout,
            )
            data = resp.json()
            if data.get("code") == 0 and (data.get("data") or {}).get("isLogin"):
                return str((data["data"].get("uname") or cookies.get("DedeUserID") or "B站用户"))
        except Exception as exc:
            logger.debug("Bilibili nav check offline/skipped: %s", type(exc).__name__)
        return None

    def update_bilibili_username_if_uid(self, uname: str, session: str) -> None:
        clean = (uname or "").strip()
        if not clean:
            return
        with self._lock:
            meta = self._meta.get("bilibili")
            if not meta or not meta.get("logged_in") or session != self._cookies["bilibili"].get("SESSDATA"):
                return
            current = str(meta.get("username") or "").strip()
            if (not current or current.isdigit()) and current != clean:
                meta["username"] = clean
                self._save_persisted()

    @staticmethod
    def _normalize_cookie_dict(raw: dict[str, str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for k, v in raw.items():
            if not k:
                continue
            if k.upper() == "SESSDATA" and "," in v:
                v = v.replace(",", "%2C")
            out[k] = v
        return out

    def _install_session(
        self, generation: int, cookies: dict[str, str], rows: list[str], mode: str, username: str,
    ) -> dict[str, Any]:
        cookies = self._normalize_cookie_dict(cookies)
        with self._lock:
            if generation != self._generation:
                raise ValueError("登录请求已失效")
            if not self._has_auth_tokens("bilibili", cookies):
                raise ValueError("缺少有效的 B 站登录态")
            if self._logout_pending.exists():
                self.clear_cookies()
            self._generation += 1
            self._qr_key = ""
            self._cookies["bilibili"] = cookies
            self._netscape_lines["bilibili"] = rows
            self._meta["bilibili"] = {"logged_in": True, "mode": mode, "username": username}
            try:
                recycle_cookie(self.runtime_file)
                self._save_persisted()
            except Exception as exc:
                logger.warning("Cookie persistence failed: %s", type(exc).__name__)
                self.clear_cookies()
                raise OSError("无法安全保存登录态") from None
            return self.get_status()

    def import_cookies_txt(self, source: str, cookies_txt: str, verify_online: bool = False) -> dict[str, Any]:
        with self._lock:
            generation = self._generation
        src = (source or "bilibili").strip().lower()
        if src != "bilibili":
            raise ValueError("Unsupported cookie source")
        parsed = self._normalize_cookie_dict(self._parse_cookies_text(cookies_txt, source_filter=src))
        netscape_rows = self._extract_netscape_lines(cookies_txt, source_filter=src)
        username = self._verify_bilibili_username(parsed) if verify_online else parsed.get("DedeUserID")
        if verify_online and not username:
            raise ValueError("B 站登录态验证失败")
        return self._install_session(generation, parsed, netscape_rows, "imported", username or "B站用户")

    def start_bilibili_qr(self) -> dict[str, Any]:
        """Call Bilibili passport web QR generate endpoint and return {'qrcode_key': str, 'url': str}."""
        with self._lock:
            generation = self._generation
        try:
            resp = requests.get(
                "https://passport.bilibili.com/x/passport-login/web/qrcode/generate",
                headers={
                    "User-Agent": DEFAULT_USER_AGENT,
                    "Referer": "https://www.bilibili.com/",
                },
                timeout=5.0,
            )
            payload = resp.json()
            data = payload.get("data") or {}
            qrcode_key = str(data.get("qrcode_key") or "")
            url = str(data.get("url") or "")
            if qrcode_key and url:
                with self._lock:
                    if self._generation != generation:
                        return {"qrcode_key": "", "url": "", "error": "登录请求已失效"}
                    self._qr_key = qrcode_key
                return {"qrcode_key": qrcode_key, "url": url}
            return {
                "qrcode_key": "",
                "url": "",
                "error": str(payload.get("message") or "Failed to generate QR code"),
            }
        except Exception as exc:
            logger.warning("start_bilibili_qr failed: %s", type(exc).__name__)
            return {"qrcode_key": "", "url": "", "error": "二维码获取失败"}

    def poll_bilibili_qr(self, qrcode_key: str) -> dict[str, Any]:
        """
        Poll Bilibili passport web QR login status.
        Returns {'status': 'waiting'|'scanned'|'confirmed'|'expired', 'logged_in': bool, 'username': str, 'message': str}.
        """
        with self._lock:
            generation = self._generation
            if not qrcode_key or self._qr_key != qrcode_key:
                return {"status": "expired", "logged_in": False, "username": "", "message": "二维码已失效"}
        try:
            session = requests.Session()
            resp = session.get(
                "https://passport.bilibili.com/x/passport-login/web/qrcode/poll",
                params={"qrcode_key": qrcode_key},
                headers={
                    "User-Agent": DEFAULT_USER_AGENT,
                    "Referer": "https://www.bilibili.com/",
                },
                timeout=5.0,
            )
            payload = resp.json()
            data = payload.get("data") or {}
            code = int(data.get("code", -1))
            msg = str(data.get("message") or "")

            if code == 86101:
                return {"status": "waiting", "logged_in": False, "username": "", "message": msg or "等待扫码"}
            if code == 86090:
                return {"status": "scanned", "logged_in": False, "username": "", "message": msg or "已扫码，请在手机确认"}
            if code == 86038:
                return {"status": "expired", "logged_in": False, "username": "", "message": msg or "二维码已失效"}
            if code == 0:
                new_cookies: dict[str, str] = {}
                for k, v in session.cookies.get_dict().items():
                    if k and v:
                        new_cookies[k] = v
                for k, v in resp.cookies.get_dict().items():
                    if k and v:
                        new_cookies[k] = v
                cross_url = str(data.get("url") or "")
                if cross_url:
                    q = urllib.parse.parse_qs(urllib.parse.urlsplit(cross_url).query)
                    for ck_name in ("SESSDATA", "bili_jct", "DedeUserID", "DedeUserID__ckMd5", "sid"):
                        if not new_cookies.get(ck_name) and ck_name in q and q[ck_name]:
                            new_cookies[ck_name] = q[ck_name][0]
                new_cookies = self._normalize_cookie_dict(new_cookies)

                uname = self._verify_bilibili_username(new_cookies) or new_cookies.get("DedeUserID") or "B站扫码用户"
                with self._lock:
                    if self._qr_key != qrcode_key:
                        return {"status": "expired", "logged_in": False, "username": "", "message": "二维码已失效"}
                    self._install_session(generation, new_cookies, [], "qrcode", uname)
                return {
                    "status": "confirmed",
                    "logged_in": True,
                    "username": uname,
                    "message": "登录成功",
                }

            return {
                "status": "waiting",
                "logged_in": False,
                "username": "",
                "message": msg or f"未知状态 ({code})",
            }
        except Exception as exc:
            logger.warning("poll_bilibili_qr failed: %s", type(exc).__name__)
            return {"status": "waiting", "logged_in": False, "username": "", "message": "登录请求失败"}

    def clear_cookies(self, source: str = "all") -> dict[str, Any]:
        if source not in {"all", "bilibili"}:
            raise ValueError("Unsupported cookie source")
        with self._lock:
            self._generation += 1
            self._qr_key = ""
            self._cookies["bilibili"].clear()
            self._netscape_lines["bilibili"].clear()
            self._meta["bilibili"] = {"logged_in": False, "mode": "guest", "username": ""}
            failed = False
            # A locked file must never restore a logged-out account after restart.
            try:
                self._logout_pending.open("xb").close()
            except FileExistsError:
                pass
            except OSError as exc:
                logger.warning("Could not mark pending logout (%s)", type(exc).__name__)
            for path in (self.auth_json_path, self.cookie_files["bilibili"], self.runtime_file):
                try:
                    recycle_cookie(path)
                except Exception as exc:
                    logger.warning("Could not clear %s (%s)", path.name, type(exc).__name__)
                    failed = True
            if failed:
                raise OSError("部分登录态文件清除失败")
            recycle_cookie(self._logout_pending)
            return self.get_status()


class OnlineFeedService:
    """
    Provides Bilibili & YouTube recommendation/popular/dynamic/favorite feeds, search,
    direct link/share-text resolution, cover/avatar image proxy with fallback thumbnails,
    and 3-way adaptive network x filesize video ingestion.
    """

    def __init__(
        self,
        auth: CookieAuthManager,
        cache_dir: Path,
        ffmpeg_bin: str = "ffmpeg",
        ffprobe_bin: str = "ffprobe",
    ) -> None:
        self.auth = auth
        self.cache_dir = Path(cache_dir)
        self.img_cache_dir = self.cache_dir / "img_proxy"
        self.img_cache_dir.mkdir(parents=True, exist_ok=True)
        self.ffmpeg_bin = ffmpeg_bin
        self.ffprobe_bin = ffprobe_bin
        self.bilibili = BilibiliMedia(ffmpeg_bin, ffprobe_bin)
        self._buvid_cookies: dict[str, str] = {}
        self._wbi_keys: tuple[str, str, float] | None = None
        self._last_measured_speed_bps: float = 4.0 * 1024 * 1024  # Default 4 MB/s initial estimate

    def clear_auth_cache(self) -> None:
        self._buvid_cookies.clear()
        self._wbi_keys = None
        self.bilibili.clear_auth_cache()

    _WBI_MIXIN_TAB = (
        46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
        27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
        37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
        22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
    )

    def _get_wbi_mixin_key(self, cookies: dict[str, str]) -> str | None:
        now = time.time()
        if self._wbi_keys and (now - self._wbi_keys[2]) < 1800:
            raw = self._wbi_keys[0] + self._wbi_keys[1]
            return "".join(raw[i] for i in self._WBI_MIXIN_TAB if i < len(raw))[:32]
        try:
            resp = requests.get(
                "https://api.bilibili.com/x/web-interface/nav",
                headers={"User-Agent": DEFAULT_USER_AGENT, "Referer": "https://www.bilibili.com/"},
                cookies=cookies,
                timeout=2.0,
            )
            payload_data = (resp.json() or {}).get("data") or {}
            if payload_data.get("isLogin") and payload_data.get("uname"):
                updater = getattr(self.auth, "update_bilibili_username_if_uid", None)
                if callable(updater):
                    updater(str(payload_data["uname"]), cookies.get("SESSDATA", ""))
            wbi_img = payload_data.get("wbi_img") or {}
            img_url = str(wbi_img.get("img_url") or "")
            sub_url = str(wbi_img.get("sub_url") or "")
            img_key = img_url.rsplit("/", 1)[-1].split(".")[0] if img_url else ""
            sub_key = sub_url.rsplit("/", 1)[-1].split(".")[0] if sub_url else ""
            if len(img_key) >= 16 and len(sub_key) >= 16:
                self._wbi_keys = (img_key, sub_key, now)
                raw = img_key + sub_key
                return "".join(raw[i] for i in self._WBI_MIXIN_TAB if i < len(raw))[:32]
        except Exception:
            pass
        return None

    def _sign_wbi_params(self, params: dict[str, Any], cookies: dict[str, str]) -> dict[str, Any]:
        mixin_key = self._get_wbi_mixin_key(cookies)
        if not mixin_key:
            return params
        signed = dict(params)
        signed["wts"] = int(time.time())
        filtered = {
            k: "".join(c for c in str(v) if c not in "!'()*")
            for k, v in sorted(signed.items())
        }
        query_str = urllib.parse.urlencode(filtered)
        signed["w_rid"] = hashlib.md5((query_str + mixin_key).encode("utf-8")).hexdigest()
        return signed

    @staticmethod
    def classify_ingest_strategy(
        net_speed_bps: float,
        estimated_bytes: int,
        duration_seconds: float,
    ) -> str:
        return classify_ingest_strategy(
            net_speed_bps=net_speed_bps,
            estimated_bytes=estimated_bytes,
            duration_seconds=duration_seconds,
        )

    @staticmethod
    def normalize_image_url(raw_url: str) -> str:
        u = (raw_url or "").strip()
        if not u:
            return ""
        if u.startswith("//"):
            return f"https:{u}"
        if u.startswith("http://") and "hdslb.com" in u:
            return "https://" + u[len("http://") :]
        return u

    @classmethod
    def build_proxy_image_url(cls, raw_url: str, source: str = "auto") -> str:
        norm = cls.normalize_image_url(raw_url)
        if not norm:
            norm = f"fallback://{source}/cover"
        if norm.startswith("/api/spatial/proxy/image"):
            return norm
        encoded = urllib.parse.quote(norm, safe="")
        return f"/api/spatial/proxy/image?source={source}&url={encoded}"

    def _get_bilibili_cookies(self) -> dict[str, str]:
        cookies = self.auth.get_requests_cookies("bilibili")
        if "buvid3" not in cookies:
            if not self._buvid_cookies:
                try:
                    resp = requests.get(
                        "https://api.bilibili.com/x/frontend/finger/spi",
                        headers={"User-Agent": DEFAULT_USER_AGENT, "Referer": "https://www.bilibili.com/"},
                        timeout=2.0,
                    )
                    data = (resp.json() or {}).get("data") or {}
                    if data.get("b_3"):
                        self._buvid_cookies["buvid3"] = str(data["b_3"])
                    if data.get("b_4"):
                        self._buvid_cookies["buvid4"] = str(data["b_4"])
                except Exception:
                    self._buvid_cookies["buvid3"] = "SPATIAL3D-QUEST-BUVID3-INFOC"
            cookies.update(self._buvid_cookies)
        return cookies

    def _format_feed_item(
        self,
        *,
        item_id: str,
        source: str,
        uri: str,
        title: str,
        creator: str,
        raw_avatar_url: str,
        raw_cover_url: str,
        duration_seconds: float,
        views_text: str,
        tags: list[str] | None = None,
        description: str = "",
        force_native_3d: bool | None = None,
    ) -> dict[str, Any]:
        clean_title = _strip_html_tags(title) or "未命名视频"
        is_3d, stereo_mode = detect_native_3d(clean_title, tags=tags, description=description)
        projection = detect_projection(clean_title, tags=tags, description=description)
        if force_native_3d is not None:
            is_3d = force_native_3d
        return {
            "id": item_id,
            "source": source,
            "uri": uri,
            "title": clean_title,
            "creator": (creator or "").strip() or ("Bilibili UP" if source == "bilibili" else "YouTube Creator"),
            "avatar_url": self.build_proxy_image_url(raw_avatar_url, source),
            "cover_url": self.build_proxy_image_url(raw_cover_url, source),
            "duration_seconds": round(max(0.0, float(duration_seconds or 0.0)), 2),
            "views_text": views_text or "热门",
            "is_native_3d": bool(is_3d),
            "suggested_stereo_mode": stereo_mode,
            "projection": projection,
        }

    def fetch_feed(
        self,
        source: str,
        category: str = "recommend",
        query: str = "",
        cursor: str = "",
        rid: str = "",
    ) -> dict[str, Any]:
        src = (source or "bilibili").strip().lower()
        if src != "bilibili":
            raise ValueError(f"Unsupported feed source: {source}")
        cat = (category or "recommend").lower().strip()
        q = (query or "").strip()
        cur = (cursor or "").strip()
        eff_rid = (rid or "").strip()

        status = self.auth.get_status().get(src, {})
        page_num = 1
        if cur.isdigit():
            page_num = max(1, int(cur))

        # 1. If query is a direct video link / share text / BV ID, resolve it directly as a 1-item feed!
        if q and is_direct_video_input(q):
            det_source, canonical_uri, _ = extract_clean_uri(q)
            eff_source = det_source if det_source == "bilibili" else src
            meta = self.quick_probe_metadata(eff_source, canonical_uri, title_hint=None)
            vid_token = meta.get("bvid") or hashlib.sha1(canonical_uri.encode("utf-8")).hexdigest()[:11]
            single_item = self._format_feed_item(
                item_id=f"bili_{vid_token}",
                source=eff_source,
                uri=meta["canonical_uri"],
                title=meta["title"],
                creator=meta["creator"],
                raw_avatar_url=meta.get("raw_cover_url", ""),
                raw_cover_url=meta.get("raw_cover_url", ""),
                duration_seconds=meta["duration_seconds"],
                views_text="直链点菜",
                force_native_3d=meta.get("is_native_3d"),
            )
            return {
                "source": eff_source,
                "category": cat,
                "query": q,
                "cursor": "1",
                "next_cursor": "1",
                "auth_active": bool(status.get("logged_in", False)),
                "auth_user": str(status.get("username") or ""),
                "items": [single_item],
            }

        # 2. Fetch live or fallback items
        if cat == "partition" and not eff_rid:
            eff_rid = "129"
        items, next_cursor = self._fetch_bilibili_feed(cat, q, page_num, cur, rid=eff_rid)

        out: dict[str, Any] = {
            "source": src,
            "category": cat,
            "query": q,
            "cursor": next_cursor,
            "next_cursor": next_cursor,
            "auth_active": bool(status.get("logged_in", False)),
            "auth_user": str(status.get("username") or ""),
            "items": items,
        }
        if not items:
            out["has_more"] = False
        if eff_rid:
            out["rid"] = eff_rid
        return out

    _BILI_SHORT_RIDS = (129, 3, 119, 1, 155, 217, 211, 160)

    def _fetch_bilibili_region_rows(
        self,
        rid_num: int,
        page_num: int,
        headers: dict[str, str],
        cookies: dict[str, str],
        page_size: int = 16,
    ) -> list[dict[str, Any]]:
        """Fetch Bilibili partition rows via ranking/v2 -> newlist -> ranking/region."""
        rows: list[dict[str, Any]] = []
        # 1. Ranking v2 returns up to ~100 high-quality archives for major partitions.
        try:
            resp = requests.get(
                "https://api.bilibili.com/x/web-interface/ranking/v2",
                params={"rid": rid_num, "type": "all"},
                headers=headers,
                cookies=cookies,
                timeout=3.5,
            )
            data = (resp.json() or {}).get("data") or {}
            ranked = [v for v in (data.get("list") or []) if isinstance(v, dict) and v.get("bvid")]
            start = (page_num - 1) * page_size
            if start < len(ranked):
                rows = ranked[start : start + page_size]
        except Exception as exc:
            logger.debug("Bilibili ranking/v2 fallback (rid=%s): %s", rid_num, type(exc).__name__)

        # 2. Paginated newlist for deeper pages or partitions (e.g. rid=13) where ranking/v2 is empty.
        if len(rows) < page_size:
            try:
                nl_page = page_num if not rows else max(1, page_num - 4)
                resp = requests.get(
                    "https://api.bilibili.com/x/web-interface/newlist",
                    params={"rid": rid_num, "ps": max(20, page_size), "pn": nl_page},
                    headers=headers,
                    cookies=cookies,
                    timeout=3.5,
                )
                data = (resp.json() or {}).get("data") or {}
                seen = {str(v.get("bvid") or "") for v in rows}
                for v in data.get("archives") or []:
                    if isinstance(v, dict) and v.get("bvid") and str(v["bvid"]) not in seen:
                        rows.append(v)
                        seen.add(str(v["bvid"]))
                        if len(rows) >= page_size:
                            break
            except Exception as exc:
                logger.debug("Bilibili newlist fallback (rid=%s): %s", rid_num, type(exc).__name__)

        # 3. Classic ranking/region fallback (works for rid=13 etc.).
        if not rows:
            try:
                resp = requests.get(
                    "https://api.bilibili.com/x/web-interface/ranking/region",
                    params={"rid": rid_num, "day": 3},
                    headers=headers,
                    cookies=cookies,
                    timeout=3.5,
                )
                raw = (resp.json() or {}).get("data")
                if isinstance(raw, list):
                    rows = [v for v in raw if isinstance(v, dict) and v.get("bvid")]
            except Exception as exc:
                logger.debug("Bilibili ranking/region fallback (rid=%s): %s", rid_num, type(exc).__name__)

        return rows

    def _fetch_bilibili_feed(
        self,
        category: str,
        query: str,
        page_num: int,
        raw_cursor: str,
        rid: str = "",
    ) -> tuple[list[dict[str, Any]], str]:
        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Referer": "https://www.bilibili.com/",
        }
        cookies = self._get_bilibili_cookies()
        items: list[dict[str, Any]] = []
        next_cursor = str(page_num + 1)

        try:
            if query:
                base_params: dict[str, Any] = {
                    "search_type": "video",
                    "keyword": query,
                    "page": page_num,
                    "page_size": 24 if category == "short" else 16,
                }
                if category == "short":
                    base_params["duration"] = 1
                wbi_params = self._sign_wbi_params(base_params, cookies)
                search_url = (
                    "https://api.bilibili.com/x/web-interface/wbi/search/type"
                    if "w_rid" in wbi_params
                    else "https://api.bilibili.com/x/web-interface/search/type"
                )
                resp = requests.get(
                    search_url,
                    params=wbi_params,
                    headers=headers,
                    cookies=cookies,
                    timeout=3.5,
                )
                data = (resp.json() or {}).get("data") or {}
                for row in data.get("result") or []:
                    if not isinstance(row, dict):
                        continue
                    bvid = str(row.get("bvid") or "").strip()
                    if not bvid:
                        continue
                    dur = _parse_duration_str(row.get("duration"))
                    if category == "short" and (dur < 10.0 or dur > 180.0):
                        continue
                    tag_str = str(row.get("tag") or "")
                    items.append(
                        self._format_feed_item(
                            item_id=f"bili_{bvid}",
                            source="bilibili",
                            uri=f"https://www.bilibili.com/video/{bvid}",
                            title=str(row.get("title") or bvid),
                            creator=str(row.get("author") or "B站UP主"),
                            raw_avatar_url=str(row.get("upic") or row.get("pic") or ""),
                            raw_cover_url=str(row.get("pic") or ""),
                            duration_seconds=dur,
                            views_text=format_views_text(row.get("play")),
                            tags=[t for t in tag_str.split(",") if t],
                            description=str(row.get("description") or ""),
                        )
                    )

            elif category == "partition":
                try:
                    rid_num = int(rid) if rid and rid.isdigit() else 129
                except ValueError:
                    rid_num = 129
                rows = self._fetch_bilibili_region_rows(rid_num, page_num, headers, cookies, page_size=16)
                for v in rows:
                    items.append(self._parse_bili_archive_obj(v))

            elif category == "short":
                seen_bv: set[str] = set()
                rids = self._BILI_SHORT_RIDS
                start_idx = ((page_num - 1) * 2) % len(rids)
                for offset in range(len(rids)):
                    if len(items) >= 16:
                        break
                    r_id = rids[(start_idx + offset) % len(rids)]
                    sub_page = 1 + ((page_num - 1) // max(1, len(rids) // 2))
                    rows = self._fetch_bilibili_region_rows(r_id, sub_page, headers, cookies, page_size=24)
                    for v in rows:
                        bvid = str(v.get("bvid") or "").strip()
                        if not bvid or bvid in seen_bv:
                            continue
                        dur = _parse_duration_str(v.get("duration"))
                        if 10.0 <= dur <= 180.0:
                            seen_bv.add(bvid)
                            items.append(self._parse_bili_archive_obj(v))
                            if len(items) >= 16:
                                break

            elif category == "dynamic" and cookies.get("SESSDATA"):
                params: dict[str, Any] = {"type": "video"}
                if raw_cursor and not raw_cursor.isdigit():
                    params["offset"] = raw_cursor
                resp = requests.get(
                    "https://api.bilibili.com/x/polymer/web-dynamic/v1/feed/all",
                    params=params,
                    headers=headers,
                    cookies=cookies,
                    timeout=3.5,
                )
                data = (resp.json() or {}).get("data") or {}
                if data.get("offset"):
                    next_cursor = str(data["offset"])
                for dyn in data.get("items") or []:
                    modules = (dyn or {}).get("modules") or {}
                    author = (modules.get("module_author") or {}).get("name") or "关注UP"
                    avatar = (modules.get("module_author") or {}).get("face") or ""
                    major = ((modules.get("module_dynamic") or {}).get("major") or {})
                    archive = major.get("archive") or {}
                    bvid = str(archive.get("bvid") or "").strip()
                    if not bvid:
                        continue
                    stat = archive.get("stat") or {}
                    items.append(
                        self._format_feed_item(
                            item_id=f"bili_{bvid}",
                            source="bilibili",
                            uri=f"https://www.bilibili.com/video/{bvid}",
                            title=str(archive.get("title") or bvid),
                            creator=str(author),
                            raw_avatar_url=str(avatar),
                            raw_cover_url=str(archive.get("cover") or ""),
                            duration_seconds=_parse_duration_str(archive.get("duration_text")),
                            views_text=format_views_text(stat.get("play")),
                            description=str(archive.get("desc") or ""),
                        )
                    )

            elif category == "favorite" and cookies.get("SESSDATA"):
                resp = requests.get(
                    "https://api.bilibili.com/x/v2/history/toview/web",
                    headers=headers,
                    cookies=cookies,
                    timeout=3.5,
                )
                data = (resp.json() or {}).get("data") or {}
                for v in data.get("list") or []:
                    items.append(self._parse_bili_archive_obj(v))

            elif category == "recommend":
                base_params: dict[str, Any] = {"fresh_type": 3, "version": 1, "ps": 14, "fresh_idx": page_num}
                wbi_params = self._sign_wbi_params(base_params, cookies)
                rcmd_url = (
                    "https://api.bilibili.com/x/web-interface/wbi/index/top/feed/rcmd"
                    if "w_rid" in wbi_params
                    else "https://api.bilibili.com/x/web-interface/index/top/rcmd"
                )
                resp = requests.get(
                    rcmd_url,
                    params=wbi_params,
                    headers=headers,
                    cookies=cookies,
                    timeout=3.5,
                )
                data = (resp.json() or {}).get("data") or {}
                for v in data.get("item") or []:
                    if isinstance(v, dict) and v.get("bvid") and (v.get("id") or v.get("cid") or v.get("title")):
                        if str(v.get("goto") or "av") in {"av", ""}:
                            items.append(self._parse_bili_archive_obj(v))

        except Exception as exc:
            logger.debug("Bilibili feed fetch failed: %s", type(exc).__name__)

        if not items and category == "recommend" and not query:
            try:
                resp = requests.get(
                    "https://api.bilibili.com/x/web-interface/popular",
                    params={"ps": 16, "pn": page_num},
                    headers=headers,
                    cookies=cookies,
                    timeout=3.5,
                )
                data = (resp.json() or {}).get("data") or {}
                for v in data.get("list") or []:
                    if isinstance(v, dict) and v.get("bvid"):
                        items.append(self._parse_bili_archive_obj(v))
            except Exception as exc:
                logger.debug("Bilibili popular feed fetch failed: %s", type(exc).__name__)
        return items, next_cursor if items else ""

    def _parse_bili_archive_obj(self, v: dict[str, Any]) -> dict[str, Any]:
        bvid = str(v.get("bvid") or v.get("id") or "BV1xx411c7mD").strip()
        owner = v.get("owner") or {}
        stat = v.get("stat") or {}
        rcmd_reason = ((v.get("rcmd_reason") or {}).get("content") or "") if isinstance(v.get("rcmd_reason"), dict) else ""
        tags = [str(v.get("tname") or ""), str(rcmd_reason)]
        creator = str(owner.get("name") or v.get("author") or "B站UP主")
        views = stat.get("view") if isinstance(stat, dict) and stat.get("view") is not None else v.get("play")
        return self._format_feed_item(
            item_id=f"bili_{bvid}",
            source="bilibili",
            uri=str(v.get("uri") or f"https://www.bilibili.com/video/{bvid}"),
            title=str(v.get("title") or bvid),
            creator=creator,
            raw_avatar_url=str(owner.get("face") or v.get("pic") or ""),
            raw_cover_url=str(v.get("pic") or ""),
            duration_seconds=_parse_duration_str(v.get("duration")),
            views_text=format_views_text(views),
            tags=tags,
            description=str(v.get("desc") or v.get("description") or ""),
        )

    def _generate_fallback_jpeg(self, label: str, source: str = "auto") -> bytes:
        width, height = 480, 270
        img = Image.new("RGB", (width, height), color=(18, 24, 38))
        draw = ImageDraw.Draw(img)

        # Gradient background bars
        accent = (0, 174, 236) if source == "bilibili" else ((235, 55, 55) if source == "youtube" else (90, 140, 255))
        for y in range(height):
            ratio = y / float(height)
            r = int(16 + accent[0] * 0.22 * (1.0 - ratio))
            g = int(22 + accent[1] * 0.22 * (1.0 - ratio))
            b = int(36 + accent[2] * 0.25 * (1.0 - ratio))
            draw.line([(0, y), (width, y)], fill=(r, g, b))

        # Top badge pill & central play prism
        draw.rounded_rectangle([18, 16, 148, 46], radius=8, fill=accent)
        tag = "BILIBILI 3D" if source == "bilibili" else ("YOUTUBE 3D" if source == "youtube" else "SPATIAL 3D")
        draw.text((28, 24), tag, fill=(255, 255, 255))

        cx, cy = width // 2, height // 2
        draw.ellipse([cx - 34, cy - 34, cx + 34, cy + 34], outline=accent, width=3, fill=(12, 16, 28))
        draw.polygon([(cx - 10, cy - 16), (cx - 10, cy + 16), (cx + 18, cy)], fill=(240, 246, 255))

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=85)
        return buf.getvalue()

    @staticmethod
    def _normalize_image_for_unity(raw: bytes, content_type: str = "") -> tuple[bytes, str] | None:
        """
        Ensure proxied cover/avatar bytes are Unity-native JPEG or PNG.
        UnityWebRequestTexture.GetTexture cannot decode raw WebP (frequently served by YouTube
        even on .jpg URLs), so transcode WebP/GIF/other formats to JPEG via Pillow.
        """
        if not raw or len(raw) <= 64:
            return None
        if raw[:3] == b"\xff\xd8\xff":
            return raw, "image/jpeg"
        if raw[:8] == b"\x89PNG\r\n\x1a\n":
            return raw, "image/png"
        try:
            with Image.open(io.BytesIO(raw)) as im:
                if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                    bg = Image.new("RGB", im.size, (18, 22, 30))
                    rgba = im.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[-1])
                    rgb = bg
                else:
                    rgb = im.convert("RGB")
                buf = io.BytesIO()
                rgb.save(buf, format="JPEG", quality=88, optimize=True)
                out = buf.getvalue()
                return (out, "image/jpeg") if len(out) > 64 else None
        except Exception:
            return None

    def proxy_image(self, url: str, source: str = "auto") -> tuple[bytes, str]:
        """
        Fetch and cache remote cover/avatar image under cache_dir / 'img_proxy'.
        Transcodes non-JPEG/PNG responses (such as YouTube WebP) to JPEG for Unity compatibility.
        Returns clean generated fallback JPEG in memory (never persisted to disk) if upstream fails.
        """
        norm_url = self.normalize_image_url(url)
        bili_http.checked_url(norm_url)
        src = (source or "auto").lower()
        if src == "auto":
            if any(h in norm_url for h in ("hdslb.com", "bilibili.com")):
                src = "bilibili"
            elif any(h in norm_url for h in ("ytimg.com", "ggpht.com", "googleusercontent.com", "youtube.com")):
                src = "youtube"

        cache_key = hashlib.sha256(f"{src}:{norm_url}".encode("utf-8")).hexdigest()[:24]
        cached_img = self.img_cache_dir / f"{cache_key}.jpg"
        cached_ct = self.img_cache_dir / f"{cache_key}.ct"

        if cached_img.exists() and cached_img.stat().st_size > 64:
            try:
                raw_cached = cached_img.read_bytes()
                ct = "image/jpeg"
                if cached_ct.exists():
                    ct = cached_ct.read_text(encoding="utf-8").strip() or "image/jpeg"
                normalized = self._normalize_image_for_unity(raw_cached, ct)
                if normalized is not None:
                    out_bytes, out_ct = normalized
                    if out_bytes is not raw_cached or out_ct != ct:
                        try:
                            cached_img.write_bytes(out_bytes)
                            cached_ct.write_text(out_ct, encoding="utf-8")
                        except OSError:
                            pass
                    return out_bytes, out_ct
            except OSError:
                pass

        if norm_url.startswith("http://") or norm_url.startswith("https://"):
            headers = {"User-Agent": DEFAULT_USER_AGENT}
            if src == "bilibili" or "hdslb.com" in norm_url:
                headers["Referer"] = "https://www.bilibili.com/"
            elif src == "youtube":
                headers["Referer"] = "https://www.youtube.com/"

            try:
                resp = bili_http.get(norm_url, headers=headers, timeout=8.0)
                content_type = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip().lower()
                if resp.status_code == 200 and len(resp.content) > 64 and content_type.startswith("image/"):
                    normalized = self._normalize_image_for_unity(resp.content, content_type)
                    if normalized is not None:
                        out_bytes, out_ct = normalized
                        try:
                            self.img_cache_dir.mkdir(parents=True, exist_ok=True)
                            cached_img.write_bytes(out_bytes)
                            cached_ct.write_text(out_ct, encoding="utf-8")
                        except OSError:
                            pass
                        return out_bytes, out_ct
            except bili_http.BlockedURL:
                raise
            except Exception as exc:
                logger.debug("Image proxy upstream fallback: %s", type(exc).__name__)

        # Return placeholder strictly in memory so transient network hiccups never poison disk cache.
        fallback_bytes = self._generate_fallback_jpeg(norm_url or "Spatial 3D", source=src)
        return fallback_bytes, "image/jpeg"

    def _resolve_b23_short_url(self, short_url: str) -> str:
        return bili_http.expand_short_url(short_url)

    def quick_probe_metadata(
        self,
        source: str,
        uri: str,
        title_hint: str | None = None,
    ) -> dict[str, Any]:
        """
        Fast (<2-3s) metadata lookup for Bilibili or YouTube URL/share-text/BV ID.
        Never raises on network timeout; returns clean defaults so job queueing stays < 1s.
        """
        det_source, canonical_uri, page = extract_clean_uri(uri)
        src = det_source if det_source == "bilibili" else source

        if src == "bilibili" and urllib.parse.urlsplit(canonical_uri).hostname in {"b23.tv", "bili2233.cn"}:
            resolved = self._resolve_b23_short_url(canonical_uri)
            if resolved != canonical_uri:
                _, canonical_uri, redirect_page = extract_clean_uri(resolved)
                if page > 1:
                    canonical_uri = canonical_uri.partition("?")[0] + f"?p={page}"
                else:
                    page = redirect_page

        title = (title_hint or "").strip()
        creator = "Bilibili UP" if src == "bilibili" else ""
        raw_cover_url = ""
        duration_seconds = 0.0
        bvid = ""
        cid = 0

        if src == "bilibili":
            bv_m = _BILI_BV_RE.search(canonical_uri)
            av_m = _BILI_AV_RE.search(canonical_uri)
            params: dict[str, str] = {}
            if bv_m:
                bvid = bv_m.group(1)
                params["bvid"] = bvid
            elif av_m:
                params["aid"] = av_m.group(1)[2:]

            if params:
                try:
                    resp = requests.get(
                        "https://api.bilibili.com/x/web-interface/view",
                        params=params,
                        headers={"User-Agent": DEFAULT_USER_AGENT, "Referer": "https://www.bilibili.com/"},
                        cookies=self._get_bilibili_cookies(),
                        timeout=2.5,
                    )
                    data = (resp.json() or {}).get("data") or {}
                    if data:
                        bvid = str(data.get("bvid") or bvid)
                        title = str(data.get("title") or title or bvid)
                        creator = str((data.get("owner") or {}).get("name") or creator)
                        raw_cover_url = self.normalize_image_url(str(data.get("pic") or ""))
                        duration_seconds = float(data.get("duration") or 0.0)
                        cid = int(data.get("cid") or 0)
                        pages = data.get("pages") or []
                        if isinstance(pages, list) and 1 <= page <= len(pages):
                            p_obj = pages[page - 1]
                            if isinstance(p_obj, dict):
                                duration_seconds = float(p_obj.get("duration") or duration_seconds)
                                cid = int(p_obj.get("cid") or cid)
                                part_title = str(p_obj.get("part") or "").strip()
                                if len(pages) > 1 and part_title and not title_hint:
                                    title = f"{title} (P{page}: {part_title})"
                except Exception as exc:
                    logger.debug("Bilibili quick_probe_metadata fallback: %s", type(exc).__name__)

            if not title:
                title = bvid or canonical_uri
        else:
            creator = ""
            title = title or Path(urllib.parse.unquote(urllib.parse.urlsplit(canonical_uri).path)).name or "Video"

        eff_dur = duration_seconds if duration_seconds > 0 else 120.0
        estimated_bytes = int(eff_dur * DEFAULT_1080P_MEDIA_BPS)
        clean_title = _strip_html_tags(title) or title
        is_3d, suggested_stereo = detect_native_3d(clean_title)
        projection = detect_projection(clean_title)

        return {
            "source": src,
            "canonical_uri": canonical_uri,
            "title": clean_title,
            "creator": creator,
            "cover_url": self.build_proxy_image_url(raw_cover_url, src),
            "raw_cover_url": raw_cover_url,
            "duration_seconds": round(duration_seconds, 2),
            "estimated_bytes": estimated_bytes,
            "is_native_3d": is_3d,
            "suggested_stereo_mode": suggested_stereo,
            "projection": projection,
            "page": page,
            "bvid": bvid,
            "cid": cid,
        }

    def measure_network_speed(self, source: str = "bilibili", sample_url: str | None = None) -> float:
        """Return estimated network download speed in bytes/sec."""
        return self._last_measured_speed_bps

    @staticmethod
    def _emit_progress(
        callback: Callable[..., None] | None,
        stage: str,
        progress: float,
        net_speed_bps: float,
        ingest_mode: str,
    ) -> None:
        if callback is None:
            return
        clamped = round(min(1.0, max(0.0, float(progress))), 4)
        for args in (
            (stage, clamped, net_speed_bps, ingest_mode),
            (stage, clamped, ingest_mode),
            (clamped, stage, ingest_mode),
            (clamped,),
        ):
            try:
                callback(*args)
                return
            except TypeError:
                continue

    def _slice_head_clip(self, input_video: Path, head_output: Path, head_seconds: float = 24.0) -> bool:
        head_output.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            self.ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-t",
            f"{head_seconds:.2f}",
            "-i",
            str(input_video),
            "-c",
            "copy",
            str(head_output),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False, encoding="utf-8")
        if res.returncode == 0 and head_output.exists() and head_output.stat().st_size > 1024:
            return True
        return False

    def _resolve_bilibili_direct_durl(self, bvid_or_uri: str, page: int = 1) -> tuple[str, int, float, str]:
        """Compatibility helper delegating to BilibiliMedia WBI HTML5 playurl resolution."""
        return self.bilibili.resolve_direct_durl(
            bvid_or_uri,
            page=page,
            user_cookies=self.auth.get_requests_cookies("bilibili"),
        )

    def _run_yt_dlp_download(
        self,
        *,
        source: str,
        canonical_uri: str,
        output_path: Path,
        page: int = 1,
        section_seconds: float | None = None,
        stage: str = "downloading",
        ingest_mode: str = "full_fast",
        progress_cb: Callable[..., None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[bool, float]:
        if source == "youtube":
            raise ValueError("YouTube 支持已移除")

        if source == "bilibili":
            speed = self.bilibili.download(
                canonical_uri,
                output_path,
                page=page,
                section=section_seconds,
                user_cookies=self.auth.get_requests_cookies("bilibili"),
                cookie_text=self.auth.get_netscape_text("bilibili"),
                progress=lambda fraction, speed: self._emit_progress(progress_cb, stage, fraction, speed, ingest_mode),
                cancel=cancel_event,
            )
            self._last_measured_speed_bps = speed
            return True, speed

        output_path.parent.mkdir(parents=True, exist_ok=True)
        fmt = (
            "bestvideo[height<=1080][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
            "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"
        )
        cmd = [
            sys.executable,
            "-m",
            "yt_dlp",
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
            str(output_path),
        ]
        if Path(self.ffmpeg_bin).exists():
            cmd.extend(["--ffmpeg-location", str(Path(self.ffmpeg_bin).parent)])

        if page > 1:
            cmd.extend(["--playlist-items", str(page)])

        if section_seconds is not None and section_seconds > 0:
            cmd.extend(["--download-sections", f"*0-{int(round(section_seconds))}"])

        cmd.append(canonical_uri)

        pct_re = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")
        speed_re = re.compile(r"at\s+(\d+(?:\.\d+)?)(KiB|MiB|GiB|B)/s", re.IGNORECASE)
        unit_mult = {"b": 1.0, "kib": 1024.0, "mib": 1024.0**2, "gib": 1024.0**3}

        measured_speed = self._last_measured_speed_bps
        t0 = time.monotonic()

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="ignore",
            )
            assert proc.stdout is not None
            tail_lines: list[str] = []
            try:
                with disk_headroom_watchdog(output_path.parent, proc, DEFAULT_MIN_DOWNLOAD_FREE_BYTES) as watchdog:
                    for line in proc.stdout:
                        if cancel_event is not None and cancel_event.is_set():
                            watchdog.terminate_tree()
                            raise InterruptedError("Online media download cancelled")
                        tail_lines.append(line)
                        if len(tail_lines) > 30:
                            del tail_lines[:-30]
                        m_speed = speed_re.search(line)
                        if m_speed:
                            val = float(m_speed.group(1))
                            unit = m_speed.group(2).lower()
                            measured_speed = val * unit_mult.get(unit, 1024.0)
                            self._last_measured_speed_bps = measured_speed
                        m_pct = pct_re.search(line)
                        if m_pct:
                            frac = float(m_pct.group(1)) / 100.0
                            self._emit_progress(progress_cb, stage, frac, measured_speed, ingest_mode)

                    ret = proc.wait(timeout=300)
                if watchdog.triggered:
                    raise OSError(errno.ENOSPC, DISK_FULL_USER_MESSAGE)
            finally:
                if proc.poll() is None:
                    proc.kill()
            if ret != 0 and stderr_indicates_no_space("".join(tail_lines)):
                raise OSError(errno.ENOSPC, DISK_FULL_USER_MESSAGE)
            elapsed = max(0.1, time.monotonic() - t0)
            if ret == 0 and output_path.exists() and output_path.stat().st_size > 0:
                actual_bps = output_path.stat().st_size / elapsed
                if actual_bps > 10_000:
                    measured_speed = actual_bps
                    self._last_measured_speed_bps = actual_bps
                return True, measured_speed
        except InterruptedError:
            raise
        except OSError as exc:
            if exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) == 112:
                raise
            logger.warning("yt-dlp download failed: %s", type(exc).__name__)
        except Exception as exc:
            logger.warning("yt-dlp download failed: %s", type(exc).__name__)

        return False, measured_speed

    def download_media_adaptive(
        self,
        source: str,
        uri: str,
        work_dir: Path,
        progress_callback: Callable[..., None] | None = None,
        on_head_ready: Callable[[Path], None] | None = None,
        *,
        duration_seconds: float = 0.0,
        estimated_bytes: int = 0,
        head_seconds: float = 24.0,
        head_only: bool = False,
        allow_head_first: bool = True,
        force_strategy: str | None = None,
        net_speed_bps: float | None = None,
        on_progress: Callable[..., None] | None = None,
        head_ready_callback: Callable[[Path], None] | None = None,
        cancel_event: threading.Event | None = None,
        title_hint: str | None = None,
        **kwargs: Any,
    ) -> AdaptiveDownloadResult:
        """
        Execute adaptive 3-way network x filesize video ingestion:
          - Case 2 ('full_fast'): download full video directly.
          - Case 1 ('head_first'): download/slice opening 24s clip ('head_24s.mp4') first and notify
            on_head_ready so GPU pre-warm starts immediately; if head_only=True,
            stop after head clip during pre-warm; otherwise continue full download.
          - Case 3 ('weak_net_full'): weak network full caching ('stage=weak_net_caching') before GPU rendering.
        """
        work_dir = Path(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)
        cb_progress = progress_callback or on_progress
        cb_head = on_head_ready or head_ready_callback

        meta = self.quick_probe_metadata(source=source, uri=uri, title_hint=title_hint)
        src = meta["source"]
        canonical_uri = meta["canonical_uri"]
        page = int(meta.get("page") or 1)
        dur = float(duration_seconds or meta.get("duration_seconds") or 120.0)
        est_bytes = int(estimated_bytes or meta.get("estimated_bytes") or int(dur * DEFAULT_1080P_MEDIA_BPS))
        speed_bps = float(net_speed_bps if net_speed_bps is not None else self._last_measured_speed_bps)

        strategy = force_strategy or self.classify_ingest_strategy(
            net_speed_bps=speed_bps,
            estimated_bytes=est_bytes,
            duration_seconds=dur,
        )
        if not allow_head_first and not head_only and force_strategy is None and strategy == "head_first":
            strategy = "full_fast"
        stage = "weak_net_caching" if strategy == "weak_net_full" else "downloading"

        head_path = work_dir / "head_24s.mp4"
        full_path = work_dir / "source_full.mp4"

        self._emit_progress(cb_progress, stage, 0.02, speed_bps, strategy)

        # Direct HTTP/HTTPS media stream (e.g. remote AVM 8770 stream or direct .mp4 URL)
        if src == "local" and canonical_uri.lower().startswith(("http://", "https://")):
            t0 = time.monotonic()
            total_dl = 0
            partial = work_dir / "source_http.part"
            try:
                with bili_http.get(canonical_uri, headers={"User-Agent": DEFAULT_USER_AGENT},
                                  stream=True, timeout=30.0) as resp:
                    resp.raise_for_status()
                    clen = int(resp.headers.get("Content-Length") or 0)
                    existing = partial.stat().st_size if partial.exists() else 0
                    ensure_disk_headroom(work_dir, DEFAULT_MIN_DOWNLOAD_FREE_BYTES, extra_needed=max(0, clen - existing))
                    next_disk_check = 8 * 1024 * 1024
                    with partial.open("wb") as fp:
                        for chunk in resp.iter_content(chunk_size=262144):
                            if cancel_event is not None and cancel_event.is_set():
                                raise InterruptedError("HTTP stream download cancelled")
                            if chunk:
                                fp.write(chunk)
                                total_dl += len(chunk)
                                if total_dl >= next_disk_check:
                                    ensure_disk_headroom(work_dir, DEFAULT_MIN_DOWNLOAD_FREE_BYTES)
                                    next_disk_check = total_dl + 8 * 1024 * 1024
                                if clen > 0:
                                    spd = total_dl / max(0.05, time.monotonic() - t0)
                                    self._emit_progress(cb_progress, stage, min(0.99, total_dl / clen), spd, "full_fast")
                if not total_dl or (clen and not resp.headers.get("Content-Encoding") and total_dl != clen):
                    raise RuntimeError("媒体直链下载不完整")
                partial.replace(full_path)
            finally:
                if partial.exists():
                    recycle_inside_cache(partial, work_dir)
            speed_bps = total_dl / max(0.05, time.monotonic() - t0)
            self._emit_progress(cb_progress, stage, 1.0, speed_bps, "full_fast")
            return AdaptiveDownloadResult(
                source="local",
                canonical_uri=canonical_uri,
                local_path=full_path,
                ingest_mode="full_fast",
                stage=stage,
                full_path=full_path,
                head_path=None,
                net_speed_bps=speed_bps,
                duration_seconds=dur,
                title=meta["title"],
                creator=meta["creator"],
                cover_url=meta["cover_url"],
                is_native_3d=meta["is_native_3d"],
            )

        # The scheduler requests the full source when the viewer focuses a prewarmed title.
        if head_only:
            strategy = "head_first"

        if strategy == "head_first":
            ok_head, speed_bps = self._run_yt_dlp_download(
                source=src,
                canonical_uri=canonical_uri,
                output_path=head_path,
                page=page,
                section_seconds=head_seconds,
                stage=stage,
                ingest_mode=strategy,
                progress_cb=cb_progress if head_only else None,
                cancel_event=cancel_event,
            )
            if ok_head and head_path.exists():
                self._emit_progress(cb_progress, stage, 1.0 if head_only else 0.25, speed_bps, strategy)
                if cb_head is not None:
                    cb_head(head_path)
                if head_only:
                    return AdaptiveDownloadResult(
                        source=src,
                        canonical_uri=canonical_uri,
                        local_path=head_path,
                        ingest_mode=strategy,
                        stage=stage,
                        full_path=None,
                        head_path=head_path,
                        net_speed_bps=speed_bps,
                        duration_seconds=min(dur, head_seconds) if dur > 0 else head_seconds,
                        title=meta["title"],
                        creator=meta["creator"],
                        cover_url=meta["cover_url"],
                        is_native_3d=meta["is_native_3d"],
                    )

        if head_only:
            raise RuntimeError("预热视频下载未完成")

        # Full download (for full_fast, weak_net_full, or remainder of head_first)
        ok_full, speed_bps = self._run_yt_dlp_download(
            source=src,
            canonical_uri=canonical_uri,
            output_path=full_path,
            page=page,
            section_seconds=None,
            stage=stage,
            ingest_mode=strategy,
            progress_cb=cb_progress,
            cancel_event=cancel_event,
        )

        if not ok_full or not full_path.exists():
            if head_path.exists() and head_path.stat().st_size > 0:
                return AdaptiveDownloadResult(
                    source=src,
                    canonical_uri=canonical_uri,
                    local_path=head_path,
                    ingest_mode=strategy,
                    stage=stage,
                    full_path=None,
                    head_path=head_path,
                    net_speed_bps=speed_bps,
                    duration_seconds=dur,
                    title=meta["title"],
                    creator=meta["creator"],
                    cover_url=meta["cover_url"],
                    is_native_3d=meta["is_native_3d"],
                )
            raise RuntimeError(f"Failed to download online media from {src}: {canonical_uri}")

        if strategy == "head_first" and not head_path.exists():
            if self._slice_head_clip(full_path, head_path, head_seconds=head_seconds) and cb_head is not None:
                cb_head(head_path)

        self._emit_progress(cb_progress, stage, 1.0, speed_bps, strategy)
        return AdaptiveDownloadResult(
            source=src,
            canonical_uri=canonical_uri,
            local_path=full_path,
            ingest_mode=strategy,
            stage=stage,
            full_path=full_path,
            head_path=head_path if head_path.exists() else None,
            net_speed_bps=speed_bps,
            duration_seconds=dur,
            title=meta["title"],
            creator=meta["creator"],
            cover_url=meta["cover_url"],
            is_native_3d=meta["is_native_3d"],
        )

    def list_2d_qualities(self, source: str, uri: str) -> dict[str, Any]:
        """List available 2D quality tiers for Bilibili (for UI quality switcher)."""
        detected_kind, canonical_uri, page = extract_clean_uri(uri)
        eff_source = detected_kind if detected_kind == "bilibili" else (source or "local").strip().lower()
        target_uri = canonical_uri or uri.strip()

        if eff_source == "bilibili":
            return self.bilibili.list_qualities(
                target_uri,
                page=page,
                user_cookies=self.auth.get_requests_cookies("bilibili"),
            )

        return {
            "source": eff_source,
            "uri": target_uri,
            "title": "",
            "duration_seconds": 0.0,
            "default_quality": "auto",
            "qualities": [],
        }

    def resolve_2d_hls_tracks(
        self,
        source: str,
        uri: str,
        max_height: int | None = None,
        *,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Resolve DASH fMP4 (`sidx`-indexed) tracks for zero-transcode 2D HLS playback."""
        detected_kind, canonical_uri, page = extract_clean_uri(uri)
        eff_source = detected_kind if detected_kind == "bilibili" else (source or "local").strip().lower()
        target_uri = canonical_uri or uri.strip()

        if eff_source == "bilibili":
            return self.bilibili.resolve_hls2d_tracks(
                target_uri,
                page=page,
                user_cookies=self.auth.get_requests_cookies("bilibili"),
                max_height=max_height,
                force_refresh=force_refresh,
            )

        raise ValueError(f"2D HLS is only supported for bilibili, got {eff_source}")

    def resolve_2d_stream_info(
        self,
        source: str,
        uri: str,
        range_header: str | None = None,
        max_height: int | None = None,
        preview_cache: Any | None = None,
    ) -> dict[str, Any]:
        """
        Resolve a direct 2D HTTP stream URL + headers/proxies for instant 2D playback of Bilibili
        or direct HTTP streams before 3D conversion is triggered.
        """
        detected_kind, canonical_uri, page = extract_clean_uri(uri)
        eff_source = detected_kind if detected_kind == "bilibili" else (source or "local").strip().lower()
        target_uri = canonical_uri or uri.strip()

        if eff_source == "youtube" or any(
            h in target_uri.lower() for h in ("youtube.com/", "youtu.be/", "youtube-nocookie.com/")
        ):
            raise ValueError("YouTube 支持已移除")

        if eff_source == "bilibili":
            return self.bilibili.preview(
                target_uri,
                page=page,
                user_cookies=self.auth.get_requests_cookies("bilibili"),
                byte_range=range_header,
                max_height=max_height,
                preview_cache=preview_cache,
            )

        if target_uri.lower().startswith(("http://", "https://")):
            return {
                "source": eff_source,
                "stream_url": target_uri,
                "headers": {"User-Agent": DEFAULT_USER_AGENT},
                "proxies": None,
            }

        raise ValueError(f"Unable to resolve direct 2D stream for {source}: {uri}")
