"""User-private storage for the Bilibili login session."""

from __future__ import annotations

import base64
import json
import os
import stat
import tempfile
from pathlib import Path

from .recycle import recycle_inside_cache

if os.name == "nt":
    import ntsecuritycon
    import win32api
    import win32con
    import win32crypt
    import win32cryptcon
    import win32security as security


def _regular(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise OSError("Refusing linked or non-regular cookie file")
    return True


def _restrict(path: Path) -> None:
    if os.name != "nt":
        path.chmod(0o600)
        return
    token = security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    try:
        user, _ = security.GetTokenInformation(token, security.TokenUser)
    finally:
        token.Close()
    acl = security.ACL()
    acl.AddAccessAllowedAce(security.ACL_REVISION, ntsecuritycon.FILE_ALL_ACCESS, user)
    security.SetNamedSecurityInfo(
        str(path), security.SE_FILE_OBJECT,
        security.DACL_SECURITY_INFORMATION | security.PROTECTED_DACL_SECURITY_INFORMATION,
        None, None, acl, None,
    )


def recycle_cookie(path: Path) -> None:
    # Never put a recoverable plaintext session in the OS recycle bin.
    if _regular(path):
        with path.open("r+b") as out:
            out.truncate(0)
        recycle_inside_cache(path, path.parent)


def write_cookie(path: Path, text: str, *, runtime: bool = False) -> None:
    data = text.encode("utf-8")
    if os.name == "nt" and not runtime:
        encrypted = win32crypt.CryptProtectData(
            data, None, None, None, None, win32cryptcon.CRYPTPROTECT_UI_FORBIDDEN
        )
        data = json.dumps({"dpapi": base64.b64encode(encrypted).decode("ascii")}).encode("ascii")
    # Apply a protected DACL to an empty file before writing any bytes to it.
    _regular(path)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".auth-")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as out:
            _restrict(tmp)
            out.write(data)
        tmp.replace(path)
    except Exception:
        recycle_cookie(tmp)
        raise


def read_cookie(path: Path) -> str:
    if not _regular(path):
        return ""
    _restrict(path)
    text = path.read_text(encoding="utf-8-sig")
    if not text:
        return ""
    if text.startswith('{"dpapi":'):
        if os.name != "nt":
            raise OSError("Windows account required")
        encrypted = base64.b64decode(json.loads(text)["dpapi"], validate=True)
        _, data = win32crypt.CryptUnprotectData(
            encrypted, None, None, None, win32cryptcon.CRYPTPROTECT_UI_FORBIDDEN
        )
        return data.decode("utf-8")
    if os.name == "nt":
        # Upgrade this user's legacy files in place without ever logging their contents.
        write_cookie(path, text)
    return text
