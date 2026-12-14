"""Prepare a NEW Tier 4A snapshot and verify the extracted desktop services.

Use --prepare once, --verify to recheck. The destination is a sibling of this
repository. Never accepts a path to a live service or launches a listening socket.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT.parent / "abplayer-staging-data"
SOURCE = ROOT.parent / "avm-review" / "data"
ASSETS = ("covers", "previews", "avatars", "fanarts")
PORTS = (28770, 28790)


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def plain(path):
    flags = getattr(path.lstat(), "st_file_attributes", 0)
    check(not path.is_symlink() and not flags & stat.FILE_ATTRIBUTE_REPARSE_POINT, "Unexpected link in snapshot")
    return path


def copy_images(src, dst):
    dst.mkdir()
    files = 0
    if not src.exists():
        return files
    for child in plain(src).iterdir():
        plain(child)
        if child.name.startswith("."):
            continue
        target = dst / child.name
        if child.is_dir():
            files += copy_images(child, target)
        elif child.is_file() and child.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif"}:
            shutil.copyfile(child, target)
            check(target.stat().st_size == child.stat().st_size, "Image changed during snapshot")
            files += 1
    return files


def config(root, identity):
    return {
        "avm/config.json": {
            "library": {"paths": [], "auto_scan_interval": 0, "auto_cleanup": False, "delete_to_recycle_bin": True},
            "server": {"host": "127.0.0.1", "port": PORTS[0], "open_browser": False,
                       "access_token": "", "require_token_remote": True, "update_feed": "", "setup_done": True},
            "media": {"avatar_dir": "avatars", "fanart_dir": "fanarts", "avatar_download": False, "fanart_download": False},
            "online_sites": [], "ai": {"enabled": False, "base_url": "", "api_key": ""},
        },
        "config/settings.json": {
            "desktop_id": str(uuid.uuid5(uuid.UUID(identity), "staging-desktop")),
            "data_root": str(root), "avm_db_path": str(root / "avm/library.db"),
            "avm_port": PORTS[0], "spatial_port": PORTS[1], "push_bilibili": False,
            "push_avm": True, "push_spatial": True, "use_hf_mirror": False,
            "spatial_cache_dir": str(root / "spatial/cache"), "spatial_models_dir": str(root / "spatial/models"),
        },
    }


def local_cover(value, source):
    """Rebase legacy absolute paths without ever looking up an external path."""
    path = Path(value)
    if path.is_relative_to(source / "covers"):
        path = path.relative_to(source / "covers")
    if path.anchor or ".." in path.parts or ":" in str(path) or not path.name:
        return ""
    return path.as_posix()


def prepare(source, target):
    """Open the source using SQLite mode=ro, including active WAL. Never copy raw DB files."""
    source, target = source.absolute(), target.absolute()
    check(source.resolve() == source and target.resolve() == target and target.parent.is_dir()
          and source not in target.parents and not target.exists(), "Expected a new independent staging directory")
    db = plain(source / "library.db")
    check(db.is_file() and db.stat().st_size > 0, "Missing source database")
    for suffix in ("-wal", "-shm"):
        sidecar = db.with_name(db.name + suffix)
        if sidecar.exists():
            plain(sidecar)
    target.mkdir()
    avm = target / "avm"
    for name in ("avm", "config", "spatial/cache", "spatial/models", "logs"):
        (target / name).mkdir(parents=True)
    identity = str(uuid.uuid4())
    (avm / ".tier4a").write_text(identity, encoding="ascii")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=15)) as src, \
            closing(sqlite3.connect(avm / "library.db")) as dest:
        src.execute("PRAGMA query_only=ON")
        src.execute("BEGIN")
        counts = tuple(src.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                       for table in ("movies", "movie_files"))
        src.backup(dest, pages=256, sleep=.05)
        src.rollback()
        check(dest.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "Backup integrity check failed")
        check(counts == tuple(dest.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                              for table in ("movies", "movie_files")), "Inconsistent backup")
        # A separate identity prevents staging tickets and cache keys from crossing libraries.
        with dest:
            dest.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
            dest.execute("INSERT OR REPLACE INTO meta(key,value) VALUES ('library_id',?)", (identity,))
            # An absolute filename would override COVER_DIR when serving the copy.
            changed = []
            for key, value in dest.execute("SELECT id, cover FROM movies WHERE cover != ''"):
                clean = local_cover(value, source)
                if clean != value:
                    changed.append((clean, key))
            dest.executemany("UPDATE movies SET cover=? WHERE id=?", changed)
            print("Rebased covers", len(changed), "external paths disabled", sum(not v for v, _ in changed))
    print("Verified snapshot rows (movies, files)", counts, flush=True)
    for name in ASSETS:
        print(name, copy_images(source / name, avm / name), flush=True)
    # Start from an allowlist. Do not import old config, credentials, logs, scan paths or endpoints.
    for name, data in config(target, identity).items():
        (target / name).write_text(json.dumps(data, indent=2), encoding="utf-8")
    return counts


def binding(root):
    identity = str(uuid.UUID(plain(root / "avm/.tier4a").read_text(encoding="ascii")))
    for name, expected in config(root, identity).items():
        current = json.loads(plain(root / name).read_text(encoding="utf-8"))
        if name == "avm/config.json":
            # AVM creates a fresh token on the first interactive launch.
            current.get("server", {}).pop("access_token", None)
            expected["server"].pop("access_token")
        check(current == expected,
              "Staging settings have changed. Check isolation before proceeding.")
    db = plain(root / "avm/library.db")
    check(db.resolve() == db and db.stat().st_nlink == 1, "Staging database is not independent")
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        check(conn.execute("SELECT value FROM meta WHERE key='library_id'").fetchone() == (identity,),
              "Staging library identity mismatch")
    return db, identity


def probe():
    """Run only with the freshly extracted services in an isolated interpreter."""
    from fastapi.testclient import TestClient
    base = Path.cwd().resolve()
    db, identity = binding(STAGE)
    check(sys.flags.isolated and base.parent == ROOT.parent / "abplayer-data/logs"
          and base.name.startswith("abp-stage-") and Path(os.environ["AVM_DB_PATH"]) == db
          and Path(os.environ["SPATIAL_AVM_DB"]) == db, "Invalid staging process")
    sys.path.insert(0, str(base / "avm"))
    from app import main
    check(main.STAGING and Path(main.__file__).resolve().is_relative_to(base / "avm"), "Missing staging protection")
    with TestClient(main.app, base_url=f"http://127.0.0.1:{PORTS[0]}", client=("127.0.0.1", 1234)) as client:
        health = client.get("/api/health").raise_for_status().json()
        check(Path(health["db_path"]) == db and health["library_id"] == identity
              and health["bind_scope"] == "loopback", "AVM points outside staging")
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
            total = conn.execute("SELECT COUNT(*) FROM movies").fetchone()[0]
            covers = conn.execute("SELECT id FROM movies WHERE cover != '' ORDER BY id LIMIT 12").fetchall()
            previews = conn.execute("SELECT movie_id FROM movie_previews WHERE length(paths)>2 LIMIT 6").fetchall()
        stats = client.get("/api/stats").raise_for_status().json()
        check(total > 0 and stats["movies"] == total, "Unexpected AVM movie count")
        listing = client.get("/api/movies?page_size=24&fields=compact").raise_for_status().json()
        check(listing["items"], "Empty catalog")
        for (movie,) in covers:
            image = client.get(f"/api/cover/{movie}?w=480").raise_for_status()
            check(image.content and image.headers["content-type"].startswith("image/")
                  and "svg" not in image.headers["content-type"], "Cover unavailable")
        loaded = 0
        for (movie,) in previews:
            data = client.get(f"/api/movies/{movie}/previews").raise_for_status().json()
            if data["urls"]:
                image = client.get("/api" + data["urls"][0]).raise_for_status()
                check(image.content and image.headers["content-type"].startswith("image/"), "Preview unavailable")
                loaded += 1
        check(covers and (not previews or loaded), "No image samples")
        check(client.get("/api/quest/verify", headers={"X-Access-Token": os.environ["AVM_ACCESS_TOKEN"]})
              .raise_for_status().json()["library_id"] == identity, "Token rejected")
        print(f"Staging AVM: {total} movies, {len(listing['items'])} cards, {len(covers)} covers, {loaded} previews")
    sys.path.insert(0, str(base / "spatial"))
    from spatial_3d_server import app as spatial
    check(Path(spatial.__file__).resolve().is_relative_to(base / "spatial"), "Unexpected Spatial service")
    with TestClient(spatial.app, base_url=f"http://127.0.0.1:{PORTS[1]}", client=("127.0.0.1", 1234)) as client:
        info = client.get("/api/spatial/health").raise_for_status().json()
        check(info["ok"] and info["worker_alive"] and info["avm_library_match"]
              and info["avm_library_id"] == identity and Path(info["avm_db_path"]) == db,
              "Spatial library mismatch")
        print("Staging Spatial and AVM bound to", identity)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--prepare", action="store_true")
    choice.add_argument("--verify", action="store_true")
    parser.add_argument("--apk", type=Path, default=ROOT / "quest-apk/Build/ABPlayer.apk")
    args = parser.parse_args()
    exe = ROOT / "desktop/dist/ABPlayer-Desktop.exe"
    sys.path.insert(0, str(ROOT / "quest-apk/Tools"))
    from verify_xr_apk import audit
    from export_services import recycle
    check(exe.is_file() and args.apk.is_file(), "Build the desktop and distribution package first")
    package = audit(args.apk, False)
    print("APK", package["package"], package["versionName"], package["versionCode"], flush=True)
    if args.prepare:
        prepare(SOURCE, STAGE)
    db, identity = binding(STAGE)
    work = Path(tempfile.mkdtemp(prefix="abp-stage-", dir=ROOT.parent / "abplayer-data/logs"))
    try:
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
            ("AVM_", "SPATIAL_", "ABPLAYER_", "PYTHON", "HF_", "NUNIF_", "TORCH_", "VIRTUAL_ENV", "BILI_"))}
        env.update(ABPLAYER_DATA_DIR=str(STAGE), AVM_DATA_DIR=str(db.parent), AVM_DB_PATH=str(db),
                   AVM_LIBRARY_ID=identity, AVM_HOST="127.0.0.1", AVM_PORT=str(PORTS[0]),
                   SPATIAL_AVM_DB=str(db), SPATIAL_AVM_LIBRARY_ID=identity, SPATIAL_DATA_DIR=str(STAGE / "spatial"),
                   SPATIAL_HOST="127.0.0.1", SPATIAL_PORT=str(PORTS[1]), SPATIAL_PREWARM_GPU="0",
                   HF_HUB_OFFLINE="1", NO_PROXY="localhost,127.0.0.1,::1")
        subprocess.run([exe, "--verify-bundle"], cwd=work, env=env, timeout=60, check=True)
        env["AVM_ACCESS_TOKEN"] = secrets.token_urlsafe(32)
        python = ROOT.parent / "abplayer-data/venvs/tier1/Scripts/python.exe"
        subprocess.run([os.getenv("ABPLAYER_TEST_PYTHON", str(python)), "-I", "-B", "-X", "utf8", __file__,
                        "--probe"], env=env, cwd=work, timeout=180, check=True)
    finally:
        recycle(work)


if __name__ == "__main__":
    probe() if sys.argv[1:] == ["--probe"] else main()
