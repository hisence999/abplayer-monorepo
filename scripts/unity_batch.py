"""Keep the tracked, disabled DevAgent template free of per-machine settings."""
import os
from pathlib import Path
import re
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[1] / "quest-apk"


def sanitized(raw):
    for name in (b"accessToken", b"witClientAccessToken", b"serverAddress", b"enabled"):
        clean = b"  " + name + (b": 0" if name == b"enabled" else b":")
        raw, count = re.subn(rb"(?m)^  " + name + rb":[^\r\n]*", clean, raw)
        if count != 1:
            raise ValueError("Unexpected Meta DevAgent settings format")
    return raw


def main():
    library = PROJECT / "Library"
    if library.resolve() != library or (PROJECT / "Temp/UnityLockfile").exists():
        raise RuntimeError("Refusing shared or in-use Unity project")
    # In batch mode the SDK can write a local address/token on import and remove
    # the entire asset pair when packing. Restore only this pair, including its GUID.
    settings = PROJECT / "Assets/Resources/DevAgentSettings.asset"
    meta = settings.with_suffix(".asset.meta")
    original = {settings: sanitized(settings.read_bytes()), meta: meta.read_bytes()}
    if os.name == "nt" and os.getenv("PROGRAMDATA"):
        os.environ.setdefault("ALLUSERSPROFILE", os.environ["PROGRAMDATA"])
    args = sys.argv[1:]
    if args[0] == "--playmode":
        args = [sys.executable, "-B", "Tools/verify_playmode.py", *args[1:]]
    elif Path(args[0]).name.lower() != "unity.exe" or "-batchmode" not in args:
        raise ValueError("Expected a Unity batch invocation")
    try:
        return subprocess.run(args, cwd=PROJECT).returncode
    finally:
        for path, contents in original.items():
            if not path.is_file() or path.read_bytes() != contents:
                path.write_bytes(contents)


if __name__ == "__main__":
    raise SystemExit(main())
