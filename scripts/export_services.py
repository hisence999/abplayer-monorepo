"""Build the Go embed inputs exclusively from this checkout and a standalone uv."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import uuid
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "desktop/internal/embedded/assets"
# Explicit entry points and runtime trees. No recursive copy of a development checkout.
LAYOUT = {
    "avm-server.zip": ("avm", ("run.py", "requirements.txt", "app/main.py", "web_dist/index.html",
                              "build.py", "web_src/package.json", "web_src/package-lock.json",
                              "web_src/index.html", "web_src/vite.config.js"),
                       {"app": {".py"}, "web_dist": {".html", ".js", ".css", ".svg", ".ico", ".png", ".woff", ".woff2"},
                        "web_src/src": {".vue", ".js", ".css"}, "web_src/public": {".svg", ".ico", ".png"}}),
    "spatial-3d-server.zip": ("spatial", ("pyproject.toml", "requirements.txt", "checkpoints.json", "scripts/bootstrap_nunif.py",
                                        "browser-extension/manifest.json", "browser-extension/popup.html",
                                        "browser-extension/popup.js",
                                        "spatial_3d_server/app.py", "spatial_3d_server/gpu_profile.py"),
                              {"spatial_3d_server": {".py", ".cu"}}),
}
BLOCK_DIRS = set("""
    data cache logs models weights vendor .git .github .venv venv .venv-subtitles __pycache__
    node_modules .pytest_cache .mypy_cache .ruff_cache .cache .tox .idea .vscode coverage htmlcov
    tests test fixtures test-results reports build dist dist_pyinstaller samples private secrets venvs
""".split())
BLOCK_FILE = re.compile(
    r"(^\.|^test_|_test\.|^conftest\.|^coverage\.|(^|[_.-])(auth|creds?|credentials?|token|secrets?|private|session|cookies?|keys?)([_.-]|$)"
    r"|^(config|settings|local|user|hosts?)(\.local)?\.(json|toml|ini|ya?ml|js|txt)$"
    r"|\.(db([.-].*)?|sqlite.*|dpapi|pem|pfx|p12|jks|keystore|key|env|log(\..*)?|out|err|py[co]|tmp|bak|map|db3"
    r"|onnx|pt|pth|bin|ckpt|gguf|weights|safetensors|tflite|engine|plan|trt|pkl|mp4|zip|dll|exe)$)", re.I)


def check_name(name):
    parts = name.casefold().split("/")
    if (any(p in BLOCK_DIRS or p.startswith((".venv", ".")) or not p or p.endswith((" ", "."))
            or PureWindowsPath(p).is_reserved() or BLOCK_FILE.search(p) for p in parts)
            or "\\" in name or ":" in name):
        raise ValueError(f"Forbidden package entry: {name}")


def check_content(name, data):
    # Check unpacked sources as well as the Go image. Normalize escaped JSON
    # paths and wide strings. Never print the matching credential or address.
    normalized = data.replace(b"\0", b"").lower().replace(b"\\", b"/").replace(b"//", b"/")
    paths = [ROOT, Path.home()]
    if len(ROOT.parent.parts) > 1:
        paths.append(ROOT.parent)
    if any(p.as_posix().lower().encode() + b"/" in normalized for p in paths):
        raise ValueError(f"Build machine path in {name}")
    if re.search(rb"[a-z]:/(?:users/[^%{}$/\s]+/|ffmpeg[0-9.]+/|androidtoolchain/)", normalized):
        raise ValueError(f"Machine-specific path in {name}")
    if (b"-----begin private key-----" in normalized or b"-----begin rsa private key-----" in normalized
            or re.search(rb"(?:ghp_|github_pat_)[a-z0-9_]{20,}", normalized)):
        raise ValueError(f"Credential in {name}")


def self_test():
    cases = (".venv/x.py", "a/.env.local", "app/config.json", "web_dist/settings.local.json",
             "data/x", "X.DB-wal", "sample." + "sqlite3", "BILI.DPAPI", "auth_cookies.json", "cookies_x.txt",
             "app/token.py", "app/private.pem", "a/weights.pt", "a/fp16.safetensors", "app/logs/a.py",
             "access.log.1", "a/__pycache__/x.pyc", "tests/a.py", "app/test_x.py", "a/../x", "C:/x", "/x",
             "app/CON.py", "app/backup.p12", "release.jks", "web_dist/keys.js", "app/foo:stream")
    for name in cases:
        try:
            check_name(name)
        except ValueError:
            continue
        raise RuntimeError(f"Blacklist failed: {name}")
    for name in ("app/config.py", "spatial_3d_server/models.py", "web_dist/index.html"):
        check_name(name)
    samples = [str(ROOT / "services").encode(), r"Z:\Users\sample\secrets".encode("utf-16le"),
               b"ghp_" + b"x" * 24, b"-----BEGIN PRIVATE KEY-----"]
    for sample in samples:
        try:
            check_content("synthetic", sample)
        except ValueError:
            continue
        raise RuntimeError("Blacklist missed sensitive content")
    print(f"Blacklist self-test OK ({len(cases)} forbidden paths, {len(samples)} contents, 3 allowed)")


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def plain(path):
    if getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or path.is_symlink():
        raise ValueError(f"Linked build input/output: {path}")
    return path


TOOLS = ROOT.parent / "abplayer-data/tools"
FFMPEG_RELEASE = "https://github.com/FFmpeg-Builds/FFmpeg-Builds/releases/download/autobuild-2026-12-12-12-49/"
FFMPEG_ZIP = "ffmpeg-n8.1.4-18-g22b33bc196-win64-lgpl-shared-8.1.zip"
FFMPEG_SHA256 = "e84d993f221219c0348ddaa4735069d16766ed7c92847000a005ccd82807ff11"
ADB_VERSION = "37.0.3"
ADB_ZIP = f"platform-tools_r{ADB_VERSION}-win.zip"
ADB_SHA256 = "89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d"
PYTHON_RELEASE = "20260510"
PYTHON_VERSION = "3.11.15"
PYTHON_TARBALL = f"cpython-{PYTHON_VERSION}+{PYTHON_RELEASE}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
PYTHON_URL = (f"https://github.com/astral-sh/python-build-standalone/releases/download/"
              f"{PYTHON_RELEASE}/cpython-{PYTHON_VERSION}%2B{PYTHON_RELEASE}-x86_64-pc-windows-msvc-install_only_stripped.tar.gz")
PYTHON_SHA256 = "756d7f148498b8822f6aedf44a020613576f09983161f346ad36dcef6238cdc3"


def dependency(url, filename, sha, scratch, subdir=""):
    target_dir = TOOLS / subdir if subdir else TOOLS
    target_dir.mkdir(parents=True, exist_ok=True)
    cached = target_dir / filename
    if cached.exists() and digest(plain(cached)) == sha:
        return cached
    print(f"Downloading {filename}", flush=True)
    part = scratch / (filename + ".part")
    curl = shutil.which("curl.exe") or shutil.which("curl")
    downloaded = False
    if curl:
        try:
            res = subprocess.run(
                [
                    curl,
                    "-fsSL",
                    "--retry", "3",
                    "--connect-timeout", "20",
                    "--speed-time", "30",
                    "--speed-limit", "1024",
                    "--max-time", "300",
                    "--proto", "=https",
                    "--proto-redir", "=https",
                    "-o", str(part),
                    "--",
                    url,
                ],
                check=False,
                timeout=330,
            )
            downloaded = res.returncode == 0 and part.is_file()
        except subprocess.TimeoutExpired:
            downloaded = False
    if not downloaded:
        req = urllib.request.Request(url, headers={"User-Agent": "ABPlayer-Build"})
        with urllib.request.urlopen(req, timeout=180) as response, part.open("wb") as out:
            shutil.copyfileobj(response, out)
    if digest(part) != sha:
        raise ValueError(f"SHA-256 mismatch: {filename}")
    os.replace(part, cached)
    return cached


def python_runtime(scratch):
    archive = dependency(PYTHON_URL, PYTHON_TARBALL, PYTHON_SHA256, scratch)
    stage = scratch / "python-runtime"
    stage.mkdir()
    files = {}
    with tarfile.open(archive, "r:gz") as tf:
        for member in tf.getmembers():
            name = member.name.lstrip("./")
            if name == "python" or not name.startswith("python/"):
                continue
            rel = name[len("python/"):]
            if not rel or rel.endswith("/"):
                continue
            if member.issym() or member.islnk() or not member.isfile():
                raise ValueError(f"Unsupported python archive entry: {member.name}")
            parts = rel.split("/")
            if any(not p or p in (".", "..") or "\\" in p or ":" in p or PureWindowsPath(p).is_reserved() for p in parts):
                raise ValueError(f"Unsafe python archive path: {member.name}")
            dst = stage.joinpath(*parts)
            dst.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(member)
            if src is None:
                raise ValueError(f"Unreadable python archive entry: {member.name}")
            with src, dst.open("xb") as out:
                shutil.copyfileobj(src, out)
            files[rel] = dst
    if "python.exe" not in files:
        raise ValueError("Bundled Python archive missing python.exe")
    ver = subprocess.check_output(
        [files["python.exe"], "-I", "-B", "-c", "import sys; print(f'{sys.version_info[0]}.{sys.version_info[1]}.{sys.version_info[2]}')"],
        env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        text=True, timeout=30,
    ).strip()
    if ver != PYTHON_VERSION:
        raise ValueError(f"Unexpected bundled Python version: {ver}")
    files["NOTICE.txt"] = plain(ROOT / "desktop/licenses/python/NOTICE.txt")
    return files


def avm_wheels(scratch):
    lock_path = plain(ROOT / "desktop/internal/bootstrap/avm_wheels.json")
    lock = json.loads(lock_path.read_text("utf-8"))
    req_path = plain(ROOT / "services/avm/requirements.txt")
    if digest(req_path) != lock["requirements_sha256"]:
        raise ValueError("services/avm/requirements.txt changed; refresh desktop/internal/bootstrap/avm_wheels.json")
    cache_dir = TOOLS / "avm-wheels"
    cache_dir.mkdir(parents=True, exist_ok=True)
    wheels = lock["wheels"]
    missing = [name for name, sha in wheels.items() if not ((cache_dir / name).is_file() and digest(plain(cache_dir / name)) == sha)]
    if missing:
        dl = scratch / "avm-wheels"
        dl.mkdir()
        py = ROOT.parent / "abplayer-data/venvs/tier1/Scripts/python.exe"
        py_cmd = str(py) if py.is_file() else sys.executable
        subprocess.run([
            py_cmd, "-m", "pip", "download", "--only-binary=:all:",
            "--platform", "win_amd64", "--python-version", "3.11", "--implementation", "cp", "--abi", "cp311",
            "--dest", str(dl), "-r", str(req_path),
        ], check=True)
        for name in missing:
            cand = dl / name
            if not cand.is_file() or digest(cand) != wheels[name]:
                raise ValueError(f"AVM wheel missing or SHA-256 mismatch: {name}")
            os.replace(cand, cache_dir / name)
    return {name: plain(cache_dir / name) for name in sorted(wheels)}


def _spatial_source_pins():
    tree = ast.parse(plain(ROOT / "services/spatial/spatial_3d_server/dependencies.py").read_text("utf-8"))
    pins = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            if isinstance(node.value.func, ast.Name) and node.value.func.id == "Source" and len(node.value.args) == 4:
                vals = [ast.literal_eval(a) for a in node.value.args]
                pins.append(tuple(vals))
    if len(pins) < 3:
        raise ValueError("Failed to parse Spatial Source pins from dependencies.py")
    return pins


def spatial_vendor(scratch):
    files = {}
    for name, rev, archive_sha, _ in _spatial_source_pins():
        fname = f"{name}-{rev}.zip"
        url = f"https://codeload.github.com/nagadomi/{name}/zip/{rev}"
        files[f"sources/{fname}"] = dependency(url, fname, archive_sha, scratch)
    checkpoints = json.loads(plain(ROOT / "services/spatial/checkpoints.json").read_text("utf-8"))
    for fname, sha in sorted(checkpoints.items()):
        if not fname.startswith("iw3_"):
            continue
        url = f"https://github.com/nagadomi/nunif/releases/download/0.0.0/{fname}"
        files[f"checkpoints/{fname}"] = dependency(url, fname, sha, scratch, subdir="iw3-checkpoints")
    files["NOTICE.txt"] = plain(ROOT / "desktop/licenses/spatial-vendor/NOTICE.txt")
    return files


def adb_tools(scratch):
    archive = dependency("https://dl.google.com/android/repository/" + ADB_ZIP, ADB_ZIP, ADB_SHA256, scratch)
    files = {}
    with zipfile.ZipFile(archive) as z:
        for name in ("adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "NOTICE.txt"):
            files[name] = scratch / ("adb-" + name)
            files[name].write_bytes(z.read("platform-tools/" + name))
    return files


def media_tools(scratch):
    archive = dependency(FFMPEG_RELEASE + FFMPEG_ZIP, FFMPEG_ZIP, FFMPEG_SHA256, scratch)
    files = {}
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            entry = Path(name)
            if entry.parent.name == "bin" and (entry.name in ("ffmpeg.exe", "ffprobe.exe") or entry.suffix == ".dll"):
                files[entry.name] = scratch / entry.name
                files[entry.name].write_bytes(z.read(name))
    for tool in ("ffmpeg.exe", "ffprobe.exe"):
        version = subprocess.check_output([files[tool], "-version"], text=True, timeout=30)
        if "--enable-gpl" in version or "--enable-nonfree" in version or "--enable-shared" not in version:
            raise ValueError(f"Expected shared LGPL build: {tool}")
    encoders = subprocess.check_output([files["ffmpeg.exe"], "-hide_banner", "-encoders"], text=True, timeout=30)
    if not {"h264_nvenc", "hevc_nvenc"}.issubset(encoders.split()):
        raise ValueError("Missing NVIDIA encoders")
    for name in ("NOTICE.txt", "COPYING.LGPLv3", "COPYING.GPLv3"):
        files[name] = plain(ROOT / "desktop/licenses/ffmpeg" / name)
    return files


def pinned_uv(scratch):
    lock = json.loads((ROOT / "desktop/internal/bootstrap/uv.json").read_text("utf-8"))
    uv = shutil.which("uv")
    if uv and digest(plain(Path(uv))) == lock["executable"]:
        return Path(uv)
    version = lock["version"]
    url = f"https://github.com/astral-sh/uv/releases/download/{version}/uv-x86_64-pc-windows-msvc.zip"
    archive = dependency(url, f"uv-{version}-win64.zip", lock["archive"], scratch)
    exe = scratch / "uv.exe"
    with zipfile.ZipFile(archive) as z:
        exe.write_bytes(z.read("uv.exe"))
    if digest(exe) != lock["executable"]:
        raise ValueError("uv.exe SHA256 mismatch")
    return exe


def sources():
    bundles = {}
    for archive, (module, required, trees) in LAYOUT.items():
        root = plain(plain(ROOT / "services") / module)
        files = {}
        for name in required:
            check_name(name)
            path = root / name
            plain(path.parent)
            if not plain(path).is_file() or not path.stat().st_size:
                raise ValueError(f"Missing entry: {path}")
            files[name] = path
        for folder, suffixes in trees.items():
            stack = [plain(root / folder)]
            while stack:
                for path in stack.pop().iterdir():
                    plain(path)
                    if path.name == "__pycache__" or path.suffix.lower() in (".pyc", ".pyo"):
                        continue
                    name = path.relative_to(root).as_posix()
                    check_name(name)
                    if path.is_dir():
                        stack.append(path)
                    elif path.suffix.lower() in suffixes and path.is_file():
                        files[name] = path
                    else:
                        raise ValueError(f"Not on {module} allowlist: {name}")
        bundles[archive] = files
    return bundles


def verify(path, expected):
    plain(path)
    with zipfile.ZipFile(path) as z:
        entries = z.namelist()
        if sorted(entries) != sorted(expected) or len(entries) != len({n.casefold() for n in entries}):
            raise ValueError(f"Archive inventory mismatch: {path}")
        for name, sha in expected.items():
            info = z.getinfo(name)
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError(f"Linked entry: {path.name}/{name}")
            if path.name in LAYOUT:
                check_name(name)
                data = z.read(name)
                check_content(name, data)
                actual = hashlib.sha256(data).hexdigest()
            else:
                with z.open(name) as member:
                    actual = hashlib.file_digest(member, "sha256").hexdigest()
            if actual != sha:
                raise ValueError(f"SHA-256 mismatch: {path.name}/{name}")


def recycle(directory):
    subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command",
                    "$ErrorActionPreference='Stop'; Add-Type -AssemblyName Microsoft.VisualBasic; "
                    "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory("
                    "$env:ABP_SCRATCH_TO_RECYCLE,'OnlyErrorDialogs','SendToRecycleBin')"],
                   env=dict(os.environ, ABP_SCRATCH_TO_RECYCLE=str(directory)), check=True)


def expected_extraction(exe, manifests):
    """Go embeds each zip as a contiguous byte slice. Also check its actual extraction below."""
    image = plain(exe).read_bytes()
    # Go can compile the flag comparison into two immediates. Its entry in
    # the runtime's function table survives a stripped production build.
    if b"embedded.VerifyBundle" not in image or not image.startswith(b"MZ"):
        raise ValueError("Desktop is missing the non-interactive bundle verifier")
    check_content(exe.name, image)
    expected = {}
    for archive, manifest in manifests.items():
        raw = (ASSETS / archive).read_bytes()
        if image.count(raw) != 1:
            raise ValueError(f"Embedded {archive} does not match the verified archive")
        prefix = {
            "uv.zip": "",
            "ffmpeg.zip": "ffmpeg/",
            "adb.zip": "adb/",
            "python.zip": "python/",
            "avm-wheels.zip": "avm-wheels/",
            "spatial-vendor.zip": "spatial-vendor/",
        }.get(archive)
        if prefix is None:
            prefix = LAYOUT[archive][0] + "/"
        expected.update({prefix + name: sha for name, sha in manifest.items()})
        stamp = "uv.exe.stamp" if archive == "uv.zip" else prefix + ".abp_bundle_stamp"
        expected[stamp] = hashlib.sha256(hashlib.sha256(raw).hexdigest()[:24].encode()).hexdigest()
    return expected


def verify_executable(exe, manifests):
    expected = expected_extraction(exe, manifests)
    dev = ROOT.parent / "abplayer-data"
    python = dev / "venvs/tier1/Scripts/python.exe"
    python = os.getenv("ABPLAYER_TEST_PYTHON") or (str(python) if python.is_file() else sys.executable)
    logs = dev / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="abp-bundle-", dir=logs))
    try:
        clean = work / "clean"
        clean.mkdir()
        data = work / "data"
        db = data / "avm/library.db"
        identity = str(uuid.uuid4())
        env = {key: val for key, val in os.environ.items() if not key.upper().startswith(
            ("AVM_", "SPATIAL_", "ABPLAYER_", "PYTHON", "NUNIF_", "HF_", "TORCH_", "VIRTUAL_ENV"))}
        env.update(ABPLAYER_DATA_DIR=str(data), AVM_DATA_DIR=str(db.parent), AVM_DB_PATH=str(db),
                   AVM_LIBRARY_ID=identity, AVM_HOST="127.0.0.1", AVM_PORT="18770",
                   SPATIAL_DATA_DIR=str(data / "spatial"), SPATIAL_AVM_DB=str(db),
                   SPATIAL_AVM_LIBRARY_ID=identity, SPATIAL_HOST="127.0.0.1", SPATIAL_PORT="18790",
                   ABPLAYER_FFMPEG_DIR=str(clean / "ffmpeg"),
                   SPATIAL_PREWARM_GPU="0", HF_HUB_OFFLINE="1", NO_PROXY="localhost,127.0.0.1,::1",
                   TEMP=str(work), TMP=str(work), TMPDIR=str(work))
        subprocess.run([exe, "--verify-bundle"], cwd=clean, env=env, timeout=60, check=True)
        actual = {path.relative_to(clean).as_posix(): digest(path)
                  for path in clean.rglob("*") if plain(path).is_file()}
        if actual != expected:
            different = sorted(n for n in actual.keys() | expected.keys() if actual.get(n) != expected.get(n))
            raise ValueError(f"Desktop clean extraction mismatch: {different[:5]}")
        print(f"Desktop embedded archives and {len(actual)} extracted files match SHA-256", flush=True)
        subprocess.run([clean / "uv.exe", "--version"], cwd=clean, env=env, timeout=30, check=True)
        py_ver = subprocess.check_output([clean / "python/python.exe", "--version"], cwd=clean, env=dict(env, PATH=""), text=True, timeout=20).strip()
        if py_ver != f"Python {PYTHON_VERSION}":
            raise ValueError(f"Unexpected embedded Python version: {py_ver}")
        offline_venv = work / "offline-avm"
        offline_env = dict(env, PATH="", HTTP_PROXY="", HTTPS_PROXY="", ALL_PROXY="", NO_PROXY="*",
                           UV_CACHE_DIR=str(work / "uv-cache"), UV_LINK_MODE="copy")
        subprocess.run([clean / "uv.exe", "venv", str(offline_venv), "--python", str(clean / "python/python.exe"), "--no-python-downloads"],
                       cwd=clean, env=offline_env, timeout=60, check=True)
        offline_py = offline_venv / "Scripts/python.exe"
        subprocess.run([clean / "uv.exe", "pip", "install", "--python", str(offline_py), "--no-index",
                        "--find-links", str(clean / "avm-wheels"), "-r", str(clean / "avm/requirements.txt")],
                       cwd=clean, env=offline_env, timeout=120, check=True)
        subprocess.run([offline_py, "-I", "-c", "import fastapi, uvicorn, PIL, bs4, send2trash.win.modern, win32com.shell"],
                       cwd=clean, env=offline_env, timeout=30, check=True)
        print(f"Offline Python {PYTHON_VERSION} + AVM wheelhouse venv verified with zero network", flush=True)
        adb = subprocess.check_output([clean / "adb/adb.exe", "version"], cwd=clean,
                                      env=dict(env, PATH=""), timeout=20)
        if f"Version {ADB_VERSION}-".encode() not in adb:
            raise ValueError("Unexpected embedded adb version")
        print(f"Bundled adb {ADB_VERSION} runs with empty PATH", flush=True)
        env["ABPLAYER_VENDOR_DIR"] = str(clean / "spatial-vendor")
        subprocess.run([python, "-I", "-B", "-X", "utf8", ROOT / "scripts/smoke_bundle.py"],
                       cwd=clean, env=env, timeout=180, check=True)
    finally:
        recycle(work)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pack-embed", action="store_true")
    p.add_argument("--verify-clean", action="store_true", help="self-test and verify published archives")
    p.add_argument("--verify-exe", type=Path, help="audit built desktop and smoke-test its isolated extraction")
    args = p.parse_args()
    if args.verify_exe:
        if args.pack_embed:
            p.error("--verify-exe must check the archives used to build the EXE, without repacking")
        args.verify_clean = True
    if not (args.pack_embed or args.verify_clean):
        p.error("choose --pack-embed or --verify-clean")
    if args.verify_clean:
        self_test()
    bundles = sources()
    if ASSETS.resolve() != ASSETS:
        raise ValueError("Refusing redirected Go embed directory")
    ASSETS.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=".pack-", dir=ASSETS))
    try:
        bundles["uv.zip"] = {"uv.exe": pinned_uv(scratch)}
        bundles["ffmpeg.zip"] = media_tools(scratch)
        bundles["adb.zip"] = adb_tools(scratch)
        bundles["python.zip"] = python_runtime(scratch)
        bundles["avm-wheels.zip"] = avm_wheels(scratch)
        bundles["spatial-vendor.zip"] = spatial_vendor(scratch)
        manifests = {}
        for archive, files in bundles.items():
            path = (scratch if args.pack_embed else ASSETS) / archive
            manifest = {name: digest(files[name]) for name in sorted(files)}
            if args.pack_embed:
                with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
                    for name in manifest:
                        ctype = zipfile.ZIP_STORED if name.lower().endswith((".whl", ".zip")) else zipfile.ZIP_DEFLATED
                        z.writestr(zipfile.ZipInfo(name), files[name].read_bytes(), compress_type=ctype)
            verify(path, manifest)
            manifests[archive] = manifest
            print(f"{archive}: {len(manifest)} files SHA256={digest(path)}")
            if not args.verify_exe and len(manifest) <= 200:
                print(json.dumps(manifest, sort_keys=True, indent=2))
        if args.verify_exe:
            verify_executable(args.verify_exe.absolute(), manifests)
        if args.pack_embed:
            for archive in bundles:
                os.replace(scratch / archive, ASSETS / archive)
    finally:
        recycle(scratch)


if __name__ == "__main__":
    main()
