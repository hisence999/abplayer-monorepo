"""Verified downloads for AVM, which is shipped in the desktop executable."""
import hashlib
import json
import os
import re
import tempfile
from urllib.parse import urljoin

import requests
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from . import __version__, __version_code__

_repo = os.getenv("ABPLAYER_RELEASE_REPO", "qy4747/abplayer-monorepo")
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*", _repo):
    _repo = "qy4747/abplayer-monorepo"
REPO_URL = "https://github.com/" + _repo
BASE = REPO_URL + "/releases/latest/download/"


def local_only() -> bool:
    return os.environ.get("ABPLAYER_PICO_TEST") == "1"


def _chunks(name, limit):
    url = BASE + name
    for _ in range(10):
        with requests.get(url, timeout=(12, 60), stream=True, allow_redirects=False) as response:
            if response.is_redirect:
                url = urljoin(url, response.headers["Location"])
                if BASE.startswith("https://") and not url.startswith("https://"):
                    raise ValueError("拒绝不安全的重定向")
                continue
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code}")
            for block in response.iter_content(256 * 1024):
                limit -= len(block)
                if limit < 0:
                    raise ValueError("更新文件超出限制")
                yield block
            return
    raise ValueError("重定向次数过多")


def _latest():
    manifest = json.loads(b"".join(_chunks("latest.json", 65536)))
    row = manifest.get("avm") if isinstance(manifest, dict) else None
    if (not isinstance(row, dict) or type(row.get("versionCode")) is not int or row["versionCode"] <= 0
            or not isinstance(row.get("version"), str) or not row["version"].strip()
            or not isinstance(row.get("filename"), str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.+-]*\.exe", row["filename"])
            or not isinstance(row.get("sha256"), str) or not re.fullmatch(r"[0-9a-fA-F]{64}", row["sha256"])):
        raise ValueError("latest.json 中的 AVM 条目无效")
    return row


def check_update():
    result = dict(current=__version__, latest=__version__, update_available=False, download_url="", error="")
    if local_only():
        result["error"] = "PICO 测试版仅支持本地更新"
        return result
    try:
        entry = _latest()
        result["latest"] = entry["version"]
        if entry["versionCode"] > __version_code__:
            result.update(update_available=True, download_url="/api/server/download-update/" + entry["sha256"].lower())
    except (ValueError, requests.RequestException):
        result["error"] = "更新清单不可用，请检查网络和仓库设置"
    return result


def download(sha256):
    if local_only():
        raise HTTPException(409, "PICO 测试版仅支持本地更新")
    # Re-check the entry the user saw. Never stream unverified bytes to the browser.
    if not re.fullmatch("[a-f0-9]{64}", sha256):
        raise HTTPException(400, "无效的更新标识")
    f = tempfile.TemporaryFile()
    try:
        entry = _latest()
        if entry["versionCode"] <= __version_code__ or sha256 != entry["sha256"].lower():
            raise HTTPException(409, "版本已变化，请重新检查更新")
        digest = hashlib.sha256()
        for block in _chunks(entry["filename"], 1 << 30):
            digest.update(block)
            f.write(block)
        if not f.tell() or digest.hexdigest() != sha256:
            raise HTTPException(502, "AVM SHA256 不匹配")
        size = f.tell()
        f.seek(0)
        return StreamingResponse(iter(lambda: f.read(256 * 1024), b""), media_type="application/octet-stream",
                                 headers={"Content-Disposition": f'attachment; filename="{entry["filename"]}"',
                                          "Content-Length": str(size)}, background=BackgroundTask(f.close))
    except (ValueError, requests.RequestException, OSError) as exc:
        f.close()
        raise HTTPException(502, "更新下载失败，请检查网络和仓库设置") from exc
    except Exception:
        f.close()
        raise
