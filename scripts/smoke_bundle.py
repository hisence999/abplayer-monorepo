"""Run from export_services.py against an empty sandbox populated by the built desktop."""
from importlib import import_module, metadata
import os
from pathlib import Path
import re
import sys

from fastapi.testclient import TestClient
from packaging.requirements import Requirement


def check_dependency(req, extra=""):
    if req.marker and not req.marker.evaluate({"extra": extra}):
        return
    installed = metadata.version(req.name)
    if installed not in req.specifier:
        raise RuntimeError(f"Bundle requires {req}, found {installed}")
    for group in req.extras:
        for child in metadata.requires(req.name) or ():
            check_dependency(Requirement(child), group)


def load_service(folder, module, imports):
    for line in (folder / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith(("#", "--")):
            check_dependency(Requirement(line))
    for name in imports:
        import_module(name)
    sys.path.insert(0, str(folder))
    entry = import_module(module)
    if not Path(entry.__file__).resolve().is_relative_to(folder):
        raise RuntimeError(f"{module} loaded from outside the extracted bundle")
    return entry.app


def main():
    root = Path.cwd().resolve()
    data = root.parent / "data"
    db = data / "avm/library.db"
    if (not sys.flags.isolated or root.name != "clean" or not root.parent.name.startswith("abp-bundle-")
            or data.exists() or Path(os.environ["ABPLAYER_DATA_DIR"]) != data
            or Path(os.environ["AVM_DB_PATH"]) != db or Path(os.environ["SPATIAL_AVM_DB"]) != db):
        raise RuntimeError("Expected the empty, isolated bundle test environment")
    identity = os.environ["AVM_LIBRARY_ID"]
    # TestClient drives the real ASGI startup/shutdown without binding a port.
    avm = load_service(root / "avm", "app.main", ("fastapi", "uvicorn", "PIL", "bs4"))
    from app.remux import _resolve_ffmpeg
    tools = (str(root / "ffmpeg/ffmpeg.exe"), str(root / "ffmpeg/ffprobe.exe"))
    if _resolve_ffmpeg({"ffmpeg_path": "untrusted.exe"}) != tools:
        raise RuntimeError("AVM did not select embedded media tools")
    with TestClient(avm, base_url="http://127.0.0.1:18770", client=("127.0.0.1", 1234)) as client:
        health = client.get("/api/health").raise_for_status().json()
        if health["ok"] is not True or health["library_id"] != identity or Path(health["db_path"]) != db:
            raise RuntimeError("Isolated AVM health mismatch")
        html = client.get("/").raise_for_status().text
        assets = re.findall(r'(?:src|href)="\.?(/assets/[^"]+)"', html)
        if not assets or not all(client.get(asset).raise_for_status().content for asset in assets):
            raise RuntimeError("Embedded web_dist is incomplete")
    spatial = load_service(root / "spatial", "spatial_3d_server.app",
                           ("fastapi", "uvicorn", "torch", "cv2", "timm", "yt_dlp"))
    from spatial_3d_server.config import ServerConfig
    cfg = ServerConfig()
    if (cfg.ffmpeg_bin, cfg.ffprobe_bin) != tools:
        raise RuntimeError("Spatial did not select embedded media tools")
    with TestClient(spatial, base_url="http://127.0.0.1:18790", client=("127.0.0.1", 1234)) as client:
        health = client.get("/api/spatial/health").raise_for_status().json()
        if (health["ok"] is not True or not health["worker_alive"] or not health["avm_library_match"]
                or health["avm_library_id"] != identity or Path(health["avm_db_path"]) != db):
            raise RuntimeError("Isolated Spatial health mismatch")
    print(f"Isolated AVM and Spatial startup, dependencies, {len(assets)} assets and library binding OK")


if __name__ == "__main__":
    main()
