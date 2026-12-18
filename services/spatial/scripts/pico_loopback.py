"""Exercise the two real ASGI services in an empty library. No device access.

Use the Tier 1 Python interpreter. By default bind dynamic loopback ports and
stop after the smoke test. --serve-seconds 600 holds 18770/18790 for integration.
--gpu additionally checks V3 stereo photos and HLS using installed local models.
"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zipfile
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urljoin, urlsplit

import requests
import uvicorn
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.export_services import ASSETS, recycle


@dataclass(repr=False)
class Pair:
    port: int
    deep_link: str
    proc: subprocess.Popen

    def wait(self) -> dict:
        ack = json.loads(self.proc.stdout.readline())
        if self.proc.wait(timeout=5) != 0:
            raise RuntimeError("pairing helper failed")
        return ack


@dataclass
class Fixture:
    avm: str
    spatial: str
    library: str
    video_id: int
    photo_id: int
    media_path: str = field(repr=False)
    photo_path: str
    _token: str = field(repr=False)
    _program: str = field(repr=False)

    @property
    def headers(self):
        return {"X-Access-Token": self._token}

    @contextmanager
    def pairing(self):
        with subprocess.Popen([self._program], stdout=subprocess.PIPE, stdin=subprocess.PIPE,
                              text=True, encoding="utf-8", env=dict(os.environ, ABPLAYER_PICO_TEST="1")) as proc:
            try:
                json.dump(dict(Library=self.library, Token=self._token, AVM=urlsplit(self.avm).port,
                               Spatial=urlsplit(self.spatial).port), proc.stdin)
                proc.stdin.flush()
                params = json.loads(proc.stdout.readline())
                yield Pair(proc=proc, **params)
            finally:
                if proc.poll() is None:
                    proc.terminate()


@contextmanager
def fixture(*, dynamic=False, python=sys.executable, gpu=False, offline_4k=False,
            nunif_dir=None, models_dir=None):
    """Isolated subprocess, fixed loopback 18770/18790 unless dynamic=True.

    The caller owns any port forwarding. Never log the deep link or headers.
    gpu=True makes preinstalled models available on demand without running
    the CLI benchmark. Only the local dependency and weights paths are reused.
    offline_4k=True additionally changes the source from 720p to 2160p.
    """
    args = [str(python), "-B", str(Path(__file__).resolve()), "--pipe"]
    if dynamic:
        args.append("--dynamic")
    env = dict(os.environ, PYTHONUTF8="1")
    if gpu or offline_4k:
        args.append("--offline-4k" if offline_4k else "--gpu")
        if nunif_dir:
            env["SPATIAL_NUNIF_DIR"] = str(nunif_dir)
        if models_dir:
            env["NUNIF_HOME"] = str(models_dir)
    with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8", env=env) as proc:
        try:
            proc.stdin.write("start\n")
            proc.stdin.flush()
            for line in proc.stdout:
                if line.startswith("PICO_FIXTURE "):
                    yield Fixture(**json.loads(line.removeprefix("PICO_FIXTURE ")))
                    break
            else:
                raise RuntimeError("loopback fixture failed to start")
        finally:
            proc.stdin.close()
            proc.stdin = None
            proc.communicate(timeout=90)
            if proc.returncode:
                raise RuntimeError("loopback fixture failed")


def verify_pairing(fx: Fixture):
    with fx.pairing() as pair, requests.Session() as client:
        client.trust_env = False
        data = parse_qs(urlsplit(pair.deep_link).query)
        endpoint = data["url"][0]
        assert endpoint == f"http://127.0.0.1:{pair.port}/pair"
        assert client.get(endpoint, timeout=5).status_code == 403
        headers = {"X-Pair-Token": data["code"][0]}
        packet = client.get(endpoint, headers=headers, timeout=5).json()
        assert packet["trusted_usb"] and packet["protocol_version"] == 2
        assert packet["avm_origin"] == fx.avm and packet["spatial_origin"] == fx.spatial
        assert packet["avm_token"] == fx._token and packet["desktop_id"] == fx.library
        assert client.get(endpoint, headers=headers, timeout=5).status_code == 410
        ack = {k: packet[k] for k in ("protocol_version", "desktop_id", "session_id")}
        ok = dict(requested=True, saved=True, verified=True)
        ack.update(ok=True, status="applied", results=dict(avm=ok, spatial=ok))
        client.post(endpoint.removesuffix("/pair") + "/ack", headers=headers, json=ack, timeout=5).raise_for_status()
        assert pair.wait()["status"] == "applied"


@contextmanager
def serve(app, sock):
    server = uvicorn.Server(uvicorn.Config(app, access_log=False, proxy_headers=False, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 45
        while not server.started:
            if not thread.is_alive() or time.monotonic() > deadline:
                raise RuntimeError("Loopback server failed to start")
            time.sleep(.05)
        yield
    finally:
        server.should_exit = True
        thread.join(30)
        if thread.is_alive():
            raise RuntimeError("Loopback server failed to stop")


def verify_gpu(fx: Fixture, offline_4k: bool):
    with requests.Session() as client:
        client.trust_env = False
        client.headers.update(fx.headers)
        for base, path, limits in [] if offline_4k else [
            (fx.avm, fx.photo_path, [(8192, (8192, 4608)), (8193, None)]),
            (fx.spatial, fx.photo_path.replace("/quest/", "/spatial/"),
             [(4096, (8192, 2304)), (4097, None), (None, (4096, 1152))]),
        ]:
            for edge, expected in limits:
                started = time.monotonic()
                response = client.get(base + path, params={"max_edge": edge}, timeout=150)
                if expected is None:
                    assert response.status_code == 422, response.status_code
                    print("Rejected out-of-bounds", edge, flush=True)
                    continue
                response.raise_for_status()
                with Image.open(io.BytesIO(response.content)) as image:
                    assert image.size == expected
                    print(response.headers.get("X-Photo-Model", "mono"), edge, image.size,
                          round(time.monotonic() - started, 2), "s", flush=True)
        cfg = dict(uri=fx.avm + fx.media_path, output_profile="pico_space_pro", library_id=fx.library)
        body = dict(cfg, quality_preset="quality", render_profile="offline" if offline_4k else "realtime",
                    mode="full", focus=not offline_4k)
        started = time.monotonic()
        api = fx.spatial + "/api/spatial"
        item = client.post(api + "/jobs", json=body, timeout=60)
        if item.status_code != 200:
            raise RuntimeError(f"Job submission failed: HTTP {item.status_code}")
        jid = item.json()["id"]
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            status = client.get(api + f"/items/{jid}/status", timeout=20).json()
            if status["status"] == "ready_full":
                break
            if status["status"] == "error":
                raise RuntimeError(status["error"])
            time.sleep(.5)
        else:
            raise RuntimeError("HLS conversion timed out")
        assert client.get(api + "/lookup", params=cfg, timeout=10).json()["item"]["id"] == jid
        assert not client.get(api + "/lookup", params={"uri": cfg["uri"]}, timeout=10).json()["found"]
        assert client.post(api + "/jobs", json=body, timeout=30).json()["id"] == jid
        playlist = urljoin(fx.spatial, status["hls_url"])
        assert playlist.startswith(fx.spatial + "/api/spatial/media/")
        text = client.get(playlist, timeout=10).text
        segments = [line.strip() for line in text.splitlines() if line and not line.startswith("#")]
        assert "#EXT-X-ENDLIST" in text and segments
        first = urljoin(playlist, segments[0])
        assert first.startswith(fx.spatial + "/api/spatial/media/")
        sample = client.get(first, timeout=15)
        sample.raise_for_status()
        block = client.get(first, headers={"Range": "bytes=0-511"}, timeout=10)
        assert block.status_code == 206 and block.content == sample.content[:512]
        probe = subprocess.run(["ffprobe", "-v", "error", "-i", "pipe:0", "-show_entries",
                                "stream=codec_name,width,height", "-of", "json"], input=sample.content,
                               stdout=subprocess.PIPE, check=True)
        streams = json.loads(probe.stdout)["streams"]
        assert {"hevc", "aac"}.issubset({stream["codec_name"] for stream in streams})
        if offline_4k:
            assert any(s.get("width") == 7680 and s.get("height") == 2160 for s in streams)
        print("PICO HLS cache hit, first segment 206", len(segments), streams,
              round(time.monotonic() - started, 2), "s", flush=True)


def exercise(root: Path, seconds: int, pipe: bool, dynamic: bool, gpu: bool, offline_4k: bool):
    library = str(uuid.uuid4())
    db = root / "avm/library.db"
    weights = {k: os.environ.get(k, "") for k in ("SPATIAL_NUNIF_DIR", "NUNIF_HOME")} if gpu else {}
    for key in list(os.environ):
        if key.upper().startswith(("AVM_", "SPATIAL_", "ABPLAYER_", "BILI_", "NUNIF_", "HF_", "TORCH_")):
            del os.environ[key]
    if gpu:
        if (not all(Path(p).is_absolute() for p in weights.values())
                or not (Path(weights["SPATIAL_NUNIF_DIR"]) / "iw3/__init__.py").is_file()
                or not (Path(weights["NUNIF_HOME"]) / "iw3/pretrained_models/hub").is_dir()):
            raise RuntimeError("Set SPATIAL_NUNIF_DIR and NUNIF_HOME to installed local assets")
        os.environ.update(**weights, SPATIAL_MODELS_DIR=weights["NUNIF_HOME"])
    with ExitStack() as stack:
        ports, sockets = [], []
        for port in (18770, 18790):
            sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", port if seconds or (pipe and not dynamic) else 0))
            ports.append(str(sock.getsockname()[1]))
            sockets.append(sock)
        os.environ.update(ABPLAYER_DATA_DIR=str(root), AVM_DATA_DIR=str(db.parent), AVM_DB_PATH=str(db),
                          AVM_LIBRARY_ID=library, AVM_HOST="127.0.0.1", AVM_PORT=ports[0], ABPLAYER_PICO_TEST="1",
                          SPATIAL_DATA_DIR=str(root / "spatial"), SPATIAL_AVM_DB=str(db),
                          SPATIAL_AVM_LIBRARY_ID=library, SPATIAL_HOST="127.0.0.1", SPATIAL_PORT=ports[1],
                          SPATIAL_PREWARM_GPU="0", HF_HUB_OFFLINE="1", NO_PROXY="localhost,127.0.0.1")
        program = root / "pico-pair.exe"
        subprocess.run(["go", "build", "-o", str(program), "./cmd/pico-loopback"],
                       cwd=ROOT / "desktop", check=True, env=dict(os.environ, GOPROXY="off"))
        if (ASSETS / "ffmpeg.zip").is_file():
            with zipfile.ZipFile(ASSETS / "ffmpeg.zip") as files:
                files.extractall(root / "ffmpeg")
            os.environ["ABPLAYER_FFMPEG_DIR"] = str(root / "ffmpeg")
        album = root / "Samples"
        album.mkdir()
        clip = album / "Synthetic.mp4"
        size, level = ("3840x2160", "5.1") if offline_4k else ("1280x720", "3.1")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        f"testsrc2=size={size}:rate=24:duration=12", "-f", "lavfi", "-i",
                        "sine=frequency=440:sample_rate=48000:duration=12", "-c:v", "libx264",
                        "-profile:v", "baseline", "-level:v", level, "-pix_fmt", "yuv420p", "-preset", "veryfast",
                        "-g", "24", "-c:a", "aac", "-ac", "2", "-movflags", "+faststart", str(clip)], check=True)
        with Image.new("RGB", (9216, 5184) if gpu else (4608, 2592), "skyblue") as im:
            ImageDraw.Draw(im).ellipse((900, 500, 2600, 2200), fill="orange")
            im.save(album / "Photo.jpg")
        sys.path[:0] = [str(ROOT / "services/avm"), str(ROOT / "services/spatial")]
        from app.main import app as avm
        stack.enter_context(serve(avm, sockets[0]))
        from spatial_3d_server.app import app as spatial
        stack.enter_context(serve(spatial, sockets[1]))
        session = stack.enter_context(requests.Session())
        session.trust_env = False
        avm_url, spatial_url = ("http://127.0.0.1:" + p for p in ports)

        def query(path, method="GET", **kwargs):
            base = spatial_url if path.startswith("/api/spatial/") else avm_url
            response = session.request(method, base + path, timeout=20, **kwargs)
            response.raise_for_status()
            return response

        assert query("/api/health").json()["library_id"] == library
        info = query("/api/server/info").json()
        assert info["port"] == int(ports[0]) and not info["update_feed"]
        assert not query("/api/server/check-update").json()["update_available"]
        assert query("/api/spatial/health").json()["avm_library_id"] == library
        for name in ("folders", "photo-folders"):
            endpoint = "/api/desktop/" + name
            assert query(endpoint).json()["paths"] == []
            query(endpoint, "PUT", json={"library_id": library, "previous": [], "paths": [str(album)]})
            browse = "/api/quest/" + name
            folder, = query(browse).json()["entries"]
            item, = query(browse, params={"folder_id": folder["folder_id"]}).json()["entries"]
            if name == "folders":
                video_id = item["file_id"]
                ticket = query("/api/quest/folder-playback/" + str(item["file_id"]), "POST",
                               json={"file_id": item["file_id"]}).json()
                part = query(ticket["media_path"], headers={"Range": "bytes=0-511"})
                with clip.open("rb") as f:
                    assert part.status_code == 206 and part.content == f.read(512)
            else:
                path = "/api/quest/photos/" + str(item["photo_id"])
                for opts, edge in [({}, 3072), ({"max_edge": 8192}, 8192 if gpu else 4608), ({"thumb": "true"}, 320)]:
                    data = query(path, params={"library": library, **opts}).content
                    with Image.open(io.BytesIO(data)) as im:
                        assert im.width == edge
        for profile in ("quest", "pico_space_pro"):
            assert query("/api/spatial/items", params={"output_profile": profile}).json()["items"] == []
        fx = Fixture(avm_url, spatial_url, library, video_id, item["photo_id"], ticket["media_path"],
                     path + "?library=" + library, info["access_token"], str(program))
        verify_pairing(fx)
        if gpu and not pipe:
            verify_gpu(fx, offline_4k)
        if pipe:
            print("PICO_FIXTURE " + json.dumps(vars(fx)), flush=True)
            sys.stdin.readline()
            return
        print(f"Loopback OK · {avm_url} · {spatial_url} · {library} · Pairing, Range and photos verified", flush=True)
        if seconds:
            time.sleep(seconds)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve-seconds", type=int, default=0)
    parser.add_argument("--gpu", action="store_true", help="exercise installed V3 and video models")
    parser.add_argument("--offline-4k", action="store_true", help="verify 4K per eye offline HEVC with local weights")
    parser.add_argument("--pipe", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--dynamic", action="store_true", help=argparse.SUPPRESS)
    options = parser.parse_args()
    if options.pipe and (sys.stdout.isatty() or sys.stdin.readline().strip() != "start"):
        parser.error("use fixture() for a private pipe")
    if options.serve_seconds < 0:
        parser.error("duration must be non-negative")
    cache = ROOT.parent / "abplayer-data/logs"
    cache.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="pico-loopback-", dir=cache))
    try:
        exercise(work, options.serve_seconds, options.pipe, options.dynamic,
                 options.gpu or options.offline_4k, options.offline_4k)
    finally:
        recycle(work)
