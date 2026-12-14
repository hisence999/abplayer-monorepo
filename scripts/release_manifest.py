"""Run from build_release.ps1 after both release builds pass their gates."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import zipfile


def entry(path, version, code):
    if not version or code <= 0 or not path.stat().st_size:
        raise ValueError(f"Invalid release artifact: {path.name}")
    with path.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"version": version, "versionCode": code, "filename": path.name, "sha256": sha, "size": path.stat().st_size}


def generate(dist, version, code):
    root = Path(__file__).resolve().parents[1]
    # Read the version of the service actually embedded by the desktop build.
    with zipfile.ZipFile(root / "desktop/internal/embedded/assets/avm-server.zip") as z:
        source = z.read("app/__init__.py")
    init = root / "services/avm/app/__init__.py"
    if source != init.read_bytes():
        raise ValueError("AVM version changed since desktop build")
    avm = runpy.run_path(str(init))
    manifest = {"apk": entry(dist / "ABPlayer-Release.apk", version, code),
                "avm": entry(dist / "ABPlayer-Desktop.exe", avm["__version__"], avm["__version_code__"])}
    part = dist / "latest.json.part"
    part.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    part.replace(dist / "latest.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dist", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--code", type=int, required=True)
    args = parser.parse_args()
    generate(args.dist, args.version, args.code)
