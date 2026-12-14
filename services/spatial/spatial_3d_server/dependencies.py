"""Pinned network dependencies for the managed Spatial runtime."""
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
import threading
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

import httpx
from send2trash import send2trash

CHECKPOINTS = json.loads((Path(__file__).resolve().parents[1] / "checkpoints.json").read_text("utf-8"))


@dataclass(frozen=True)
class Source:
    name: str
    revision: str
    archive_sha: str
    tree_sha: str
    include_yaml: bool = False


DA = Source("Depth-Anything_iw3", "77edeb13b20a08b74ca914f2c691ae0b2cd24f6c",
            "57add2f8187b400a10666a70488124a912a60af7d47aab6e779aec4c67788255",
            "916dd1face7e1f24d049bf64a29af9fc0748d16f19fc528a8d65b6c8ae2eecaa")
DA3 = Source("Depth-Anything-3_iw3", "eef51c47558991b4c7cff1c0e811f9593ede1127",
             "2239007ec8f7f7af50d01ed8d317062089e05589e63fad3344ea75acf1f463cc",
             "750d3c78579d939478e17c8665091e35e4d9c3e1faff45dd25db66324bd0dd0c", include_yaml=True)
NUNIF = Source("nunif", "45abf5eaa5f5a31ebfc93b6e0e1d6c57ed4b64ed",
               "09555743499eececc6d522868a76235a679083e967b65e06823a544bff160c82",
               "5f40ef553b3c03142728779506d71fccfb81f0fdcf8b0a4f40c634a2ba4f833c")
VDA = Source("Video-Depth-Anything_iw3", "e9541668c380524f128a3a75886c5f9143214554",
             "5fa6e0b16929386fec4af8fa102429abffef06724aef05bec9f1b50370f45bfd",
             "aa09e819db7cf196329b439b2d2e4fd90fc89a6129bad32f14175bfd8d080695")


def _verify_source(src: Source, root: Path) -> None:
    # Existing Git checkouts and Torch Hub caches have no archive to verify.
    # DA3 also instantiates Python classes by name from its YAML files.
    tree = hashlib.sha256()
    files = list(root.rglob("*.py"))
    if src.include_yaml:
        files.extend(root.rglob("*.yaml"))
        files.extend(root.rglob("*.yml"))
    for path in sorted(files, key=lambda p: p.relative_to(root).as_posix()):
        if path.resolve() != path.absolute():
            raise RuntimeError(f"{src.name} 源码目录包含链接")
        name = path.relative_to(root).as_posix()
        data = path.read_bytes().replace(b"\r\n", b"\n")
        tree.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    if tree.hexdigest() != src.tree_sha:
        raise RuntimeError(f"{src.name} 源码与 {src.revision} 不符，请移开旧目录后重试")


def _unpack(src: Source, archive: Path, root: Path) -> None:
    prefix = f"{src.name}-{src.revision}/"
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            if not info.filename.startswith(prefix) or stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("源码 ZIP 目录或文件类型无效")
            if info.filename == prefix:
                continue
            parts = info.filename[len(prefix):].removesuffix("/").split("/")
            if any(not p or p.endswith((" ", ".")) or "\\" in p or ":" in p
                   or PureWindowsPath(p).is_reserved() for p in parts):
                raise ValueError("源码 ZIP 路径无效")
            if info.is_dir():
                continue
            target = root.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as inp, target.open("xb") as out:
                shutil.copyfileobj(inp, out)


def _bundled_file(subdir: str, filename: str, expected_sha: str) -> Path | None:
    vendor = os.environ.get("ABPLAYER_VENDOR_DIR", "").strip()
    if not vendor:
        return None
    candidate = Path(vendor) / subdir / filename
    if candidate.is_file() and _sha256(candidate) == expected_sha:
        return candidate
    return None


def has_local_source(src: Source, dst: Path) -> bool:
    """Pure read-only availability check (no disk writes, no send2trash)."""
    if dst.exists():
        _verify_source(src, dst)
        return True
    return _bundled_file("sources", f"{src.name}-{src.revision}.zip", src.archive_sha) is not None


def install_source(src: Source, dst: Path, *, local_only: bool = False) -> None:
    """Only publish a verified tree, never overwrite an existing installation."""
    if dst.exists():
        _verify_source(src, dst)
        return
    bundled = _bundled_file("sources", f"{src.name}-{src.revision}.zip", src.archive_sha)
    if bundled is None and local_only:
        raise FileNotFoundError(src.name)
    dst.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=dst.parent, prefix=dst.name + ".part-"))
    try:
        archive = stage / "source.zip.part"
        if bundled is not None:
            shutil.copyfile(bundled, archive)
        else:
            _fetch(f"https://codeload.github.com/nagadomi/{src.name}/zip/{src.revision}", archive)
        if _sha256(archive) != src.archive_sha:
            raise RuntimeError(f"{src.name} 源码 ZIP SHA256 校验失败")
        tree = stage / "source"
        _unpack(src, archive, tree)
        _verify_source(src, tree)
        tree.rename(dst)
    finally:
        if stage.exists():
            send2trash(str(stage.resolve()))


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _format_rate(bps: float) -> str:
    if bps >= 1024 * 1024:
        return f"{bps / (1024 * 1024):.1f} MB/s"
    if bps >= 1024:
        return f"{bps / 1024:.0f} KB/s"
    return f"{max(0.0, bps):.0f} B/s"


def _emit_download_progress(label: str, got: int, total: int, rate: float) -> None:
    speed = f" ({_format_rate(rate)})" if rate > 0 else ""
    if total > 0:
        pct = min(99.9, got * 100.0 / total)
        print(f"Downloading {label} {pct:.1f}%{speed}", flush=True)
    else:
        print(f"Downloading {label} {got / (1024 * 1024):.1f} MB{speed}", flush=True)


def _fetch_with_curl(curl: str, url: str, part: Path, label: str) -> bool:
    cmd = [
        curl, "-fsSL", "--no-buffer", "-D", "-", "--retry", "3",
        "--connect-timeout", "20", "--speed-time", "30", "--speed-limit", "1024",
        "--proto", "=https", "--proto-redir", "=https", "-o", str(part), "--", url,
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    state = {"total": 0}

    def read_headers() -> None:
        assert proc.stdout is not None
        try:
            for raw in proc.stdout:
                text = raw.decode("latin-1", errors="ignore").strip()
                if text.upper().startswith("HTTP/"):
                    state["total"] = 0
                elif text.lower().startswith("content-length:"):
                    try:
                        val = int(text.split(":", 1)[1].strip())
                        if val > 0:
                            state["total"] = val
                    except ValueError:
                        pass
        except OSError:
            pass

    header_thread = threading.Thread(target=read_headers, daemon=True)
    header_thread.start()
    last_got = 0
    last_ts = time.monotonic()
    try:
        while proc.poll() is None:
            time.sleep(0.35)
            try:
                got = part.stat().st_size
            except OSError:
                got = 0
            now = time.monotonic()
            if got > last_got:
                dt = max(1e-3, now - last_ts)
                _emit_download_progress(label, got, state["total"], (got - last_got) / dt)
                last_got = got
                last_ts = now
        rc = proc.wait()
        header_thread.join(timeout=1.0)
        if rc == 0:
            try:
                got = part.stat().st_size
            except OSError:
                got = last_got
            if got > 0:
                print(f"Downloading {label} 100.0%", flush=True)
            return True
        return False
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass
        header_thread.join(timeout=1.0)


def _fetch(url: str, part: Path) -> None:
    label = url.rsplit("/", 1)[-1].split("?", 1)[0] or part.name
    print(f"Downloading {label} 0.0%", flush=True)
    curl = shutil.which("curl.exe") or shutil.which("curl")
    if curl and _fetch_with_curl(curl, url, part, label):
        return
    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as response:
        response.raise_for_status()
        try:
            total = int(response.headers.get("content-length") or 0)
        except ValueError:
            total = 0
        got = 0
        last_got = 0
        last_ts = time.monotonic()
        with part.open("wb") as stream:
            for chunk in response.iter_bytes(512 * 1024):
                stream.write(chunk)
                got += len(chunk)
                now = time.monotonic()
                if now - last_ts >= 0.35 and got > last_got:
                    _emit_download_progress(label, got, total, (got - last_got) / max(1e-3, now - last_ts))
                    last_got = got
                    last_ts = now
        if got > 0:
            print(f"Downloading {label} 100.0%", flush=True)


def local_checkpoint_source(dst: Path) -> str | None:
    """Pure read-only availability check returning 'disk', 'vendor', or None (no disk writes)."""
    expected = CHECKPOINTS.get(dst.name)
    if not expected:
        raise ValueError(f"未登记权重 {dst.name}")
    if dst.is_file() and _sha256(dst) == expected:
        return "disk"
    if _bundled_file("checkpoints", dst.name, expected) is not None:
        return "vendor"
    return None


def checkpoint(url: str, dst: Path, *, local_only: bool = False) -> None:
    expected = CHECKPOINTS.get(dst.name)
    if not expected:
        raise ValueError(f"未登记权重 {dst.name}")
    if dst.is_file() and _sha256(dst) == expected:
        return
    bundled = _bundled_file("checkpoints", dst.name, expected)
    if bundled is None and local_only:
        raise FileNotFoundError(f"缺少通过校验的权重 {dst.name}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=dst.parent, prefix=dst.name + ".", suffix=".part", delete=False) as f:
        part = Path(f.name)
    try:
        if bundled is not None:
            shutil.copyfile(bundled, part)
        else:
            if (os.environ.get("HF_ENDPOINT", "").rstrip("/") == "https://hf-mirror.com"
                    and url.startswith("https://huggingface.co/")):
                url = "https://hf-mirror.com/" + url.removeprefix("https://huggingface.co/")
            _fetch(url, part)
        if _sha256(part) != expected:
            raise RuntimeError(f"{dst.name} SHA256 校验失败")
        part.replace(dst)
    finally:
        if part.exists():
            send2trash(str(part.resolve()))
