"""ASGI gate shared by the two independently installable service packages."""
import hmac
import json
import os
from pathlib import Path
from ipaddress import ip_address
import threading
import time

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

LAN_ACTIVE_WINDOW_SEC = 300.0
_lan_lock = threading.Lock()
_lan_peer_ip = ""
_lan_peer_mono = 0.0


def _record_lan_peer(raw_ip: str) -> None:
    try:
        addr = ip_address(raw_ip)
        addr = getattr(addr, "ipv4_mapped", None) or addr
        if addr.is_loopback:
            return
        ip_str = str(addr)
    except ValueError:
        return
    global _lan_peer_ip, _lan_peer_mono
    now = time.monotonic()
    with _lan_lock:
        _lan_peer_ip = ip_str
        _lan_peer_mono = now


def lan_peer_status() -> tuple[str, bool, bool]:
    with _lan_lock:
        ip_str = _lan_peer_ip
        seen_mono = _lan_peer_mono
    if not ip_str or seen_mono <= 0:
        return "", False, False
    return ip_str, (time.monotonic() - seen_mono) <= LAN_ACTIVE_WINDOW_SEC, True


def reset_lan_peer() -> None:
    global _lan_peer_ip, _lan_peer_mono
    with _lan_lock:
        _lan_peer_ip = ""
        _lan_peer_mono = 0.0


def desktop_access():
    # The desktop supplies the same environment override or AVM config directory.
    # Read the atomically replaced file so a token reset revokes both services.
    override = os.getenv("AVM_ACCESS_TOKEN", "").strip()
    if override:
        return override
    directory = os.getenv("AVM_DATA_DIR")
    if directory:
        try:
            cfg = json.loads((Path(directory) / "config.json").read_text(encoding="utf-8"))
            return cfg["server"]["access_token"].strip()
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            pass
    return ""


def is_local(scope, headers, port):
    try:
        if not ip_address((scope.get("client") or ("",))[0]).is_loopback:
            return False
    except ValueError:
        return False
    hosts = headers.getlist("host")
    if len(hosts) != 1 or hosts[0].lower() not in {f"localhost:{port}", f"127.0.0.1:{port}"}:
        return False
    origins = headers.getlist("origin")
    return not origins or (len(origins) == 1 and origins[0].lower() == f"{scope['scheme']}://{hosts[0].lower()}")


class AccessGate:
    def __init__(self, app, port, token, restriction=None):
        self.app, self.port, self.token, self.restriction = app, port, token, restriction

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            local = is_local(scope, headers, self.port())
            scope.setdefault("state", {})["is_local"] = local
            if not local:
                values = headers.getlist("x-access-token")
                expected = self.token() if len(values) == 1 else ""
                if not expected or not hmac.compare_digest(values[0].encode("latin1"), expected.encode()):
                    return await JSONResponse({"detail": "需要访问令牌", "code": "NO_TOKEN"}, 401)(scope, receive, send)
            if self.restriction:
                reason = self.restriction(scope["method"], scope["path"])
                if reason:
                    return await JSONResponse({"detail": reason}, 403)(scope, receive, send)
            if not local:
                _record_lan_peer((scope.get("client") or ("",))[0])
        return await self.app(scope, receive, send)
