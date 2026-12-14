
from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import torch
from local_client import local_client

from spatial_3d_server.app import create_app
from spatial_3d_server.config import ServerConfig
from spatial_3d_server.pipeline.convergence import ShotConvergence
from spatial_3d_server.pipeline.frame_io import FrameDecoder
from spatial_3d_server.pipeline.yuv420 import Yuv420Packer
from spatial_3d_server.pipeline.engine import Spatial3DEngine
from spatial_3d_server.sources import LocalFileAdapter


def test_retain_migrates_persists_and_excludes_from_quota(tmp_path, monkeypatch):
    cfg = ServerConfig(allow_software_for_tests=True, cache_dir=tmp_path / "cache", samples_dir=tmp_path / "samples", max_cache_bytes=64 << 20)
    folder = cfg.cache_dir / "legacy"
    folder.mkdir(parents=True)
    item = dict(id="legacy", title="Clip", source="local", status="ready_full", progress=1,
                buffered_seconds=5, duration_seconds=5, seekable=True, width=640, height=180, fps=30,
                cover_url="", hls_url="", created_at="2026-01-01T00:00:00Z")
    (folder / "job.json").write_text(json.dumps({"item": item}))
    with (folder / "clip.ts").open("wb") as output:
        output.truncate(cfg.max_cache_bytes)
    (folder / "index.m3u8").write_text("#EXTM3U\n#EXTINF:5,\nclip.ts\n#EXT-X-ENDLIST\n")

    def app():
        return create_app(cfg, auth_manager=object(), feed_service=object())

    first = app()
    with local_client(first) as api:
        listing = api.get("/api/spatial/items").json()
        assert listing["cache"]["used_bytes"] > listing["cache"]["limit_bytes"] == cfg.max_cache_bytes
        assert listing["items"][0]["retained"] is False
        endpoint = "/api/spatial/items/legacy/retain"
        assert api.post(endpoint, json={"retained": True}).json()["retained"]
        with monkeypatch.context() as patch:
            def disk_full(*args, **kwargs):
                raise OSError("disk full")
            patch.setattr(first.state.manager, "_persist_job", disk_full)
            assert api.post(endpoint, json={"retained": False}).status_code == 500
            assert api.get("/api/spatial/items/legacy/status").json()["retained"]
        assert api.post("/api/spatial/items/missing/retain", json={"retained": True}).status_code == 404

    second = app()
    with local_client(second) as api:
        assert api.get("/api/spatial/items/legacy/status").json()["retained"]
        # This URL is recognized locally. Admission fails before any download.
        denied = api.post("/api/spatial/jobs", json={"uri": "https://www.bilibili.com/video/BV1GJ411x7h7"})
        assert denied.status_code == 507
        assert denied.json()["detail"]["code"] == "cache_quota_exceeded"
        assert (folder / "clip.ts").is_file()
        assert not api.post(endpoint, json={"retained": False}).json()["retained"]
        second.state.manager._enforce_lru_quota()
        assert not folder.exists()
        assert api.get("/api/spatial/items").json()["items"] == []


def test_spatial_comfort_close_shot_wide_shot_cut_and_motion():
    rgb = torch.zeros(1, 3, 48, 64)
    near = torch.full((1, 1, 48, 64), 0.9)
    wide = torch.linspace(0.05, 0.53, 64).view(1, 1, 1, 64).expand_as(near)
    tracker = ShotConvergence(0.5, 30)
    close = tracker.apply(rgb, near)
    assert (close - 0.5).abs().mean() < (near - 0.5).abs().mean() * 0.75
    tracker.reset()
    far = tracker.apply(rgb, wide)
    assert (far.max() - far.min()) > (wide.max() - wide.min())
    gain = tracker.gain.clone()
    tracker.apply(1 - rgb, near)
    assert abs(tracker.gain - gain) <= 0.70 / 30 + 1e-6
    assert torch.equal(tracker.depth, near)
    tracker.reset()
    assert torch.equal(tracker.apply(rgb, near), close)


def test_comfort_is_batch_independent_and_reduces_static_edge_jitter():
    scene = torch.full((12, 1, 48, 64), 0.35)
    scene[:, :, :, 31:33] = 0.51
    scene[::2, :, :, 31:33] += 0.025
    color = torch.zeros(12, 3, 48, 64)
    a = ShotConvergence(0.5, 30)
    b = ShotConvergence(0.5, 30)
    complete = a.apply(color, scene)
    assert torch.equal(complete, torch.cat([b.apply(x[None], y[None]) for x, y in zip(color, scene)]))
    original = scene[1:, :, :, 31] - scene[:-1, :, :, 31]
    adjusted = complete[1:, :, :, 31] - complete[:-1, :, :, 31]
    assert adjusted.abs().mean() < original.abs().mean()


def test_decoder_handles_short_frames_and_quiet_blocked_cancel():
    device = torch.device("cpu")
    command = [sys.executable, "-c", "import sys;sys.stdout.buffer.write(b'xyz!')"]
    with pytest.raises(RuntimeError, match="incomplete"), FrameDecoder(command, 2, 2, 1, device) as decoder:
        list(decoder.batches(None, None))
    assert decoder.process.poll() is not None
    command = [sys.executable, "-c", "import time;time.sleep(15)"]
    cancel = threading.Event()
    timer = threading.Timer(0.15, cancel.set)
    timer.start()
    try:
        with pytest.raises(InterruptedError), FrameDecoder(command, 2, 2, 1, device) as decoder:
            list(decoder.batches(cancel, None))
        assert decoder.process.poll() is not None
    finally:
        timer.join()


@pytest.mark.skipif(not torch.cuda.is_available() or not hasattr(torch.cuda, "_compile_kernel"), reason="CUDA NVRTC")
def test_gpu_yuv420_matches_installed_ffmpeg():
    cfg = ServerConfig()
    packer = Yuv420Packer.matching_ffmpeg(cfg.ffmpeg_bin)
    if packer is None:
        pytest.skip("Installed FFmpeg uses its portable RGB path")
    h, w = 180, 326
    pixels = torch.randint(256, (2, h, w, 3), dtype=torch.uint8, generator=torch.Generator().manual_seed(47))
    golden = subprocess.run(
        [cfg.ffmpeg_bin, "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
         "-i", "pipe:0", "-f", "rawvideo", "-pix_fmt", "yuv420p", "pipe:1"],
        input=pixels.numpy().tobytes(), capture_output=True, check=True,
    ).stdout
    rgb = pixels.cuda().permute(0, 3, 1, 2).float() / 255
    assert packer(rgb).cpu().numpy().tobytes() == golden


@pytest.mark.parametrize("action", ["cancel", "preempt"])
def test_conversion_reaps_both_ffmpeg_processes(tmp_path, monkeypatch, action):
    cfg = ServerConfig(cache_dir=tmp_path, video_codec="libx264", allow_software_for_tests=True, segment_seconds=0.5)
    src = tmp_path / "source.mp4"
    subprocess.run([cfg.ffmpeg_bin, "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=160x96:rate=24:duration=3", "-c:v", "libx264", str(src)], check=True)
    out = tmp_path / "hls"
    media = LocalFileAdapter(cfg.ffprobe_bin).resolve(str(src), out)
    engine = Spatial3DEngine(cfg)
    processes, event = [], threading.Event()
    original = subprocess.Popen
    def tracked(*args, **kwargs):
        proc = original(*args, **kwargs)
        processes.append(proc)
        return proc
    def progress(snap):
        if snap.frames_processed >= 8:
            event.set()
    monkeypatch.setattr(subprocess, "Popen", tracked)
    kwargs = {action + "_event": event, "on_progress": progress}
    if action == "cancel":
        with pytest.raises(InterruptedError):
            engine.convert_to_hls(media, out, "2d", **kwargs)
    else:
        result = engine.convert_to_hls(media, out, "2d", **kwargs)
        assert result.hls.ended and 0 < result.frames_processed < 72
    assert len(processes) == 2
    assert all(proc.poll() is not None for proc in processes)


def test_opt_in_prewarm_uses_render_worker_before_readiness(tmp_path):
    class Engine:
        gpu_name = "test"
        pipeline_description = "warmup test"
        calls = []
        def warmup(self):
            self.calls.append(threading.current_thread().name)
    cfg = ServerConfig(allow_software_for_tests=True, cache_dir=tmp_path/"cache", samples_dir=tmp_path/"samples", prewarm_gpu=True)
    engine = Engine()
    with local_client(create_app(cfg, engine, auth_manager=object(), feed_service=object())) as api:
        assert api.get("/api/spatial/health").status_code == 200
        assert engine.calls == ["spatial-3d-worker"]
