from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
from local_client import local_client

from spatial_3d_server.app import create_app
from spatial_3d_server.config import ServerConfig
from spatial_3d_server.job_manager import SpatialJobManager
from spatial_3d_server.models import CreateJobRequest
from spatial_3d_server.online_feeds import extract_clean_uri, is_direct_video_input
from spatial_3d_server.pipeline.hls_writer import HlsPlaylistReader
from test_api_and_pipeline import _make_synthetic_video
from test_pipeline_online import FakeOnlineFeedService, RecordingPrewarmTestEngine


@pytest.fixture
def cfg(tmp_path):
    return ServerConfig(cache_dir=tmp_path / "cache", samples_dir=tmp_path / "samples", video_codec="libx264", allow_software_for_tests=True,
                        prewarm_slice_seconds=8, ultra_long_threshold_seconds=10, segment_seconds=2, prebuffer_seconds=2)


def wait_for(manager, jid, stage):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        item = manager.get_item(jid)
        if item.metrics.stage == stage and not manager._jobs[jid].rendering_active:
            return item
        if item.status == "error" and stage != "error":
            pytest.fail(item.error)
        time.sleep(0.02)
    pytest.fail(f"{jid} did not reach {stage}: {manager.get_item(jid)}")


def test_local_bv_source_stream2d_and_all_dedup_dimensions(cfg, monkeypatch):
    sample = _make_synthetic_video(cfg.samples_dir / "BV1xx411c7mD test.mp4", cfg.ffmpeg_bin, 2)
    assert extract_clean_uri(str(sample)) == ("local", str(sample), 1)
    assert extract_clean_uri(sample.as_uri()) == ("local", str(sample), 1)
    assert not is_direct_video_input(str(sample))
    for url in ("https://b23.tv/xYz?p=3&tracking=1", "b23.tv/xYz?p=3"):
        assert extract_clean_uri(url) == ("bilibili", "https://b23.tv/xYz?p=3", 3)
    # Keep all submissions queued so this checks admission, independent of scheduling.
    monkeypatch.setattr(SpatialJobManager, "_worker_loop", lambda self: None)
    monkeypatch.setattr(SpatialJobManager, "_download_worker_loop", lambda self: None)
    monkeypatch.delenv("SPATIAL_AVM_LIBRARY_ID", raising=False)
    feeds = Mock()
    app = create_app(cfg, RecordingPrewarmTestEngine(cfg), object(), feeds)
    with local_client(app) as api:
        assert api.get("/api/spatial/stream2d", params={"uri": str(sample)}).status_code == 403
        app.state.manager.create_job(CreateJobRequest(uri=str(sample), library_id="library-one"))
        direct = api.get("/api/spatial/stream2d", params={"source": "local", "uri": str(sample)},
                         headers={"Range": "bytes=10-100"})
        assert direct.status_code == 206 and direct.content == sample.read_bytes()[10:101]
        assert api.get("/api/spatial/stream2d", params={"source": "local", "uri": str(sample) + ".gone"}).status_code == 403
        feeds.resolve_2d_stream_info.assert_not_called()
        for uri in (str(sample), "BV1xx411c7mD?p=2"):
            base = dict(uri=uri, library_id="library-one", quality_preset="quality")
            manager = app.state.manager
            first = manager.create_job(CreateJobRequest(**base))
            assert first.requested_preset == "quality" and first.effective_stereo_method
            assert manager.create_job(CreateJobRequest(**base)).id == first.id
            assert manager.find_job_by_uri(uri, library_id="library-one").id == first.id
            assert manager.find_job_by_uri(uri, library_id="library-two") is None
            variants = [dict(library_id="library-two"), dict(quality_preset="fast"), dict(stereo_mode="ou"),
                        dict(divergence=4.0), dict(convergence=0.9), dict(auto_convergence=True), dict(is_native_3d=True)]
            ids = {first.id}
            for options in variants:
                req = CreateJobRequest(**(base | options))
                variant = manager.create_job(req)
                assert variant.id not in ids
                assert manager.create_job(req).id == variant.id
                ids.add(variant.id)
        p1 = manager.create_job(CreateJobRequest(**(base | {"uri": "BV1xx411c7mD"})))
        assert p1.id not in ids


def test_hls_reader_rewrite_atomic_replace_truncate_and_removed_segment(tmp_path):
    index = tmp_path / "index.m3u8"
    first = "#EXTM3U\n#EXTINF:2,\nseg_0.ts\n"
    second = "#EXTINF:3,\nseg_1.ts\n"
    index.write_bytes(first.encode())
    (tmp_path / "seg_0.ts").write_bytes(b"0")
    (tmp_path / "seg_1.ts").write_bytes(b"1")
    reader = HlsPlaylistReader(index)
    assert reader.read().buffered_seconds == 2
    with index.open("ab") as stream:
        stream.write(second.encode())
    assert reader.read().buffered_seconds == 5
    stamp = index.stat().st_mtime_ns
    # Same inode, byte count and mtime. A metadata-only cache would still say 5.
    index.write_bytes((first.replace("2,", "4,") + second).encode())
    os.utime(index, ns=(stamp, stamp))
    assert reader.read().buffered_seconds == 7
    replacement = tmp_path / "event.tmp"
    replacement.write_bytes((first.replace("2,", "6,") + second).encode())
    os.utime(replacement, ns=(stamp, stamp))
    replacement.replace(index)
    assert reader.read().buffered_seconds == 9
    index.write_bytes(first.encode())
    assert reader.read().buffered_seconds == 2
    (tmp_path / "seg_0.ts").rename(tmp_path / "moved.ts")
    assert not reader.read().exists
    (tmp_path / "seg_0.ts").write_bytes(b"")
    with pytest.raises(OSError, match="invalid segment"):
        reader.read(strict=True)
    (tmp_path / "seg_0.ts").write_bytes(b"new")
    assert reader.read().segment_sizes == (("seg_0.ts", 3),)


@pytest.mark.parametrize("failure", ["missing", "empty", "copy", "no_end", "truncated"])
def test_invalid_hls_never_replaces_playable_generation(tmp_path, monkeypatch, failure):
    live, stage = tmp_path / "live", tmp_path / "stage"
    live.mkdir()
    stage.mkdir()
    prior = b"#EXTM3U\n#EXTINF:2,\nseg_0.ts\n"
    (live / "seg_0.ts").write_bytes(b"old")
    (live / "index.m3u8").write_bytes(prior)
    (stage / "seg_0.ts").write_bytes(b"new")
    if failure != "missing":
        (stage / "seg_1.ts").write_bytes(b"" if failure == "empty" else b"more")
    end = b"" if failure == "no_end" else b"#EXT-X-ENDLIST\n"
    (stage / "index.m3u8").write_bytes(prior + b"#EXTINF:2,\nseg_1.ts\n" + end)
    if failure == "copy":
        def fail_copy(*args):
            raise OSError("disk full")
        monkeypatch.setattr("spatial_3d_server.pipeline.hls_writer.shutil.copy2", fail_copy)
    with pytest.raises(OSError):
        SpatialJobManager._sync_staging_hls(stage, live, True, minimum_seconds=5 if failure == "truncated" else 0)
    assert (live / "index.m3u8").read_bytes() == prior
    assert (live / "seg_0.ts").read_bytes() == b"old"


@pytest.mark.parametrize("upgrade", ["full", "priority", "focus"])
def test_prewarm_idle_promotes_without_requeue_and_validates_on_restart(cfg, upgrade):
    sample = _make_synthetic_video(cfg.samples_dir / "long.mp4", cfg.ffmpeg_bin, 12)
    engine = RecordingPrewarmTestEngine(cfg)
    manager = SpatialJobManager(cfg, engine)
    try:
        request = CreateJobRequest(uri=str(sample), mode="prewarm")
        item = manager.create_job(request)
        partial = wait_for(manager, item.id, "prewarmed_idle")
        assert partial.status == "ready_partial" and partial.buffered_seconds == pytest.approx(8)
        folder = cfg.cache_dir / item.id
        before = HlsPlaylistReader(folder / "index.m3u8").read(strict=True)
        assert not before.ended
        if upgrade == "focus":
            upgraded = manager.focus_job(item.id)
        else:
            upgraded = manager.create_job(request.model_copy(update={"mode": upgrade}))
        assert upgraded.id == item.id and upgraded.focused == (upgrade != "full")
        completed = wait_for(manager, item.id, "ready_full")
        assert completed.seekable and completed.buffered_seconds == pytest.approx(12)
        assert len(manager.list_items()) == 1 and len(engine.calls) == 2
        after = HlsPlaylistReader(folder / "index.m3u8").read(strict=True)
        assert after.ended and set(dict(before.segment_sizes)).isdisjoint(dict(after.segment_sizes))
        assert all((folder / name).is_file() for name, _ in before.segment_sizes)
        assert completed.metrics.disk_bytes == sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
    finally:
        manager.shutdown()
    (folder / after.segment_sizes[-1][0]).write_bytes(b"")
    manager = SpatialJobManager(cfg, engine)
    try:
        assert manager.get_item(item.id).status == "error"
        assert manager.find_job_by_uri(str(sample)) is None
    finally:
        manager.shutdown()


def test_download_and_gpu_workers_survive_setup_exceptions(cfg, monkeypatch):
    sample = _make_synthetic_video(cfg.samples_dir / "local.mp4", cfg.ffmpeg_bin, 12)
    manager = SpatialJobManager(cfg, RecordingPrewarmTestEngine(cfg), FakeOnlineFeedService(sample))
    try:
        with monkeypatch.context() as patch:
            def fail_download(rec, **kwargs):
                rec.download_active = True
                raise OSError("download staging unavailable")
            patch.setattr(manager, "_run_download_for_job", fail_download)
            bad = manager.create_job(CreateJobRequest(uri="BV1xx411c7mD"))
            assert "download staging" in wait_for(manager, bad.id, "error").error
            assert not manager._jobs[bad.id].download_active and manager.worker_alive

        req = CreateJobRequest(uri=str(sample))
        item = manager.create_job(req)
        wait_for(manager, item.id, "prewarmed_idle")
        stage = cfg.cache_dir / item.id / "_full_stage"
        stage.mkdir()
        with monkeypatch.context() as patch:
            def fail_recycle(*args):
                raise PermissionError("locked stage")
            patch.setattr("spatial_3d_server.job_manager.recycle_inside_cache", fail_recycle)
            manager.focus_job(item.id)
            assert "locked stage" in wait_for(manager, item.id, "error").error
            assert not manager._jobs[item.id].rendering_active and manager.worker_alive
        with monkeypatch.context() as patch:
            def fail_gpu(rec, **kwargs):
                rec.rendering_active = True
                raise OSError("GPU setup")
            patch.setattr(manager, "_run_gpu_phase", fail_gpu)
            failed = manager.create_job(CreateJobRequest(uri=str(sample), stereo_mode="ou", mode="full"))
            assert "GPU setup" in wait_for(manager, failed.id, "error").error
            assert not manager._jobs[failed.id].rendering_active and manager.worker_alive

        good = manager.create_job(CreateJobRequest(uri="BV1GJ411x7h7", mode="priority"))
        assert wait_for(manager, good.id, "ready_full").seekable
        assert manager.worker_alive
    finally:
        manager.shutdown()


def test_list_and_status_use_same_snapshot_without_cache_walk_or_writer_lock(cfg, monkeypatch):
    monkeypatch.setattr(SpatialJobManager, "_download_worker_loop", lambda self: None)
    app = create_app(cfg, RecordingPrewarmTestEngine(cfg), object(), object())
    manager = app.state.manager
    with local_client(app) as api:
        ids = [manager.create_job(CreateJobRequest(uri=f"BV1xx411c7mD?p={page}")).id for page in range(1, 17)]
        for jid in ids:
            for i in range(250):
                (cfg.cache_dir / jid / f"seg_{i:05d}.ts").write_bytes(b"sample")
        manager._calibrate_cache()
        persist = Mock(wraps=manager._persist_job)
        monkeypatch.setattr(manager, "_persist_job", persist)
        assert manager.focus_job(ids[0]).focused
        persist.reset_mock()
        assert manager.focus_job(ids[0]).focused
        assert persist.call_count == 0
        assert manager.focus_job(ids[1]).focused
        assert [c.args[0].item.id for c in persist.call_args_list] == ids[:2]

        scans = []
        def monitor(fn):
            def check(path, *args, **kwargs):
                if Path(path).is_relative_to(cfg.cache_dir):
                    scans.append(path)
                return fn(path, *args, **kwargs)
            return check
        with monkeypatch.context() as patch:
            patch.setattr(Path, "stat", monitor(Path.stat))
            patch.setattr(Path, "rglob", monitor(Path.rglob))
            patch.setattr(os, "scandir", monitor(os.scandir))
            # Simulate a concurrent metadata writer blocked in an atomic replace.
            entered, release = threading.Event(), threading.Event()
            def hold():
                with manager._lock:
                    entered.set()
                    release.wait(5)
                    release.set()
            writer = threading.Thread(target=hold)
            writer.start()
            assert entered.wait(2)
            try:
                data = api.get("/api/spatial/items").json()
                assert len(data["items"]) == 16
                for item in data["items"]:
                    url = f"/api/spatial/items/{item['id']}"
                    metrics = api.get(url + "/status").json()["metrics"]
                    assert metrics == item["metrics"]
                    assert set(metrics) == {"source_fps", "output_fps", "realtime_factor", "encode_fps",
                                            "disk_bytes", "stage", "updated_at"}
                    assert metrics["disk_bytes"] > 250 * 6 and metrics["realtime_factor"] is None
                    assert api.get(url + "/metrics").json()["cache_bytes"] == metrics["disk_bytes"]
                assert not release.is_set()
                assert not scans
            finally:
                release.set()
                writer.join()


def test_managed_preview_quota_and_clear_use_committed_bytes(cfg, monkeypatch):
    app = create_app(cfg, RecordingPrewarmTestEngine(cfg), object(), object())
    with local_client(app) as api:
        preview = app.state.preview_2d_cache
        before = app.state.manager.used_bytes
        first = preview.path_for("first")
        second = preview.path_for("second")
        with monkeypatch.context() as patch:
            def unexpected_scan(*args, **kwargs):
                pytest.fail("preview admission enumerated unrelated files")
            patch.setattr(Path, "glob", unexpected_scan)
            patch.setattr(Path, "rglob", unexpected_scan)
            first.write_bytes(b"a" * 4096)
            preview.enforce_quota(keep=first)
            assert app.state.manager.used_bytes == before + 4096
            second.write_bytes(b"b" * 8192)
            assert preview.enforce_quota(keep=second, target_max_bytes=8192) == 1
            assert app.state.manager.used_bytes == before + 8192
        cleared = api.post("/api/spatial/cache/clear-unretained").json()
        assert cleared["freed_bytes"] == 8192 and cleared["removed_preview2d"] == ["second.mp4"]
        assert cleared["removed"] == [] and cleared["failed"] == []
        assert app.state.manager.used_bytes == before
