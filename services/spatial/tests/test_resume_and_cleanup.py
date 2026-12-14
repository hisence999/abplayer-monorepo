from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from spatial_3d_server.config import ServerConfig
from spatial_3d_server.job_manager import SpatialJobManager
from spatial_3d_server.models import CreateJobRequest
from spatial_3d_server.pipeline.engine import Spatial3DEngine
from spatial_3d_server.pipeline.hls_writer import HlsPlaylistReader, probe_stream_durations


def _make_av_sample(path: Path, ffmpeg: str, fps: str, duration: float = 10.0) -> Path:
    subprocess.run(
        [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", f"testsrc2=size=320x180:rate={fps}:duration={duration}",
            "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={duration}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ac", "2", "-ar", "48000", "-b:a", "128k",
            str(path),
        ],
        check=True,
    )
    return path


def _make_cfg(tmp_path: Path, *, prewarm_slice_seconds: float = 4.0) -> ServerConfig:
    cfg = ServerConfig(
        root_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        models_dir=tmp_path / "models",
        samples_dir=tmp_path / "samples",
        prewarm_gpu=False,
        allow_software_for_tests=True,
        video_codec="libx264",
        segment_seconds=1.0,
        prebuffer_seconds=2.0,
        prewarm_slice_seconds=prewarm_slice_seconds,
        max_cache_bytes=2 << 30,
    )
    cfg.ensure_dirs()
    return cfg


def _probe_packets(ffprobe: str, seg_path: Path) -> list[dict]:
    out = subprocess.check_output(
        [
            ffprobe, "-v", "error", "-show_packets",
            "-show_entries", "packet=codec_type,pts,dts,duration",
            "-of", "json", str(seg_path),
        ],
        text=True,
    )
    return json.loads(out).get("packets") or []


def _assert_clean_hls_stream(cfg: ServerConfig, job_dir: Path, expected_video_frames: int) -> None:
    m3u8 = job_dir / "index.m3u8"
    playlist = HlsPlaylistReader(m3u8).read(strict=True)
    assert playlist.ended and playlist.segments_count >= 1

    # Full FFmpeg decode of the stitched HLS playlist must emit zero discontinuity / corrupt warnings.
    check = subprocess.run(
        [cfg.ffmpeg_bin, "-hide_banner", "-v", "warning", "-i", str(m3u8), "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert check.stderr.strip() == "", f"FFmpeg warnings on stitched HLS:\n{check.stderr}"

    v_pkts: list[tuple[int, int, int]] = []
    a_pkts: list[tuple[int, int, int]] = []
    for name, _ in playlist.segment_sizes:
        for pk in _probe_packets(cfg.ffprobe_bin, job_dir / name):
            tup = (int(pk["pts"]), int(pk["dts"]), int(pk.get("duration") or 0))
            if pk["codec_type"] == "video":
                v_pkts.append(tup)
            elif pk["codec_type"] == "audio":
                a_pkts.append(tup)

    assert len(v_pkts) == expected_video_frames
    assert len(a_pkts) > 0

    for i in range(1, len(v_pkts)):
        assert v_pkts[i][1] > v_pkts[i - 1][1], f"Non-monotonic video DTS at packet {i}"
    for i in range(1, len(a_pkts)):
        prev_end = a_pkts[i - 1][0] + a_pkts[i - 1][2]
        cur_pts = a_pkts[i][0]
        assert cur_pts >= prev_end, (
            f"Audio overlap of {(prev_end - cur_pts) / 90.0:.2f}ms at packet {i} "
            f"(prev_end={prev_end}, cur_pts={cur_pts})"
        )
        assert a_pkts[i][1] > a_pkts[i - 1][1], f"Non-monotonic audio DTS at packet {i}"


def _wait_for_status(manager: SpatialJobManager, job_id: str, status: str, timeout: float = 30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        item = manager.get_item(job_id)
        if item and item.status == status:
            return item
        if item and item.status == "error":
            raise AssertionError(f"Job {job_id} failed: {item.error}")
        time.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for {job_id} -> {status}, got {manager.get_item(job_id)}")


@pytest.mark.parametrize(
    ("fps_rat", "interrupt_at_frames"),
    [
        ("30/1", 132),        # 30 fps mid-GOP (4.4s)
        ("30/1", 150),        # 30 fps exact-GOP (5.0s)
        ("30000/1001", 132),  # 29.97 fps mid-GOP
        ("60/1", 264),        # 60 fps mid-GOP (4.4s)
        ("60/1", 300),        # 60 fps exact-GOP (5.0s)
    ],
)
def test_resume_av_seam_across_framerates_and_gop_boundaries(tmp_path, fps_rat, interrupt_at_frames):
    cfg = _make_cfg(tmp_path)
    sample = _make_av_sample(cfg.samples_dir / f"clip_{fps_rat.replace('/', '_')}.mp4", cfg.ffmpeg_bin, fps_rat, 10.0)

    # Measure baseline continuous encode video frame count first.
    base_dir = tmp_path / "baseline"
    base_dir.mkdir()
    base_engine = Spatial3DEngine(cfg)
    from spatial_3d_server.sources import SourceRegistry

    media = SourceRegistry(ffprobe_bin=cfg.ffprobe_bin).resolve("local", str(sample), base_dir)
    base_snap = base_engine.convert_to_hls(
        media=media, job_dir=base_dir, stereo_mode="sbs", is_native_3d=True
    )
    expected_frames = base_snap.total_frames

    engine = Spatial3DEngine(cfg)
    convert_calls: list[dict] = []
    real_convert = engine.convert_to_hls
    preempted_once = False

    def spy_convert(*args, **kwargs):
        nonlocal preempted_once
        convert_calls.append(
            {
                "start_seconds": kwargs.get("start_seconds"),
                "audio_resume_delta_ticks": kwargs.get("audio_resume_delta_ticks"),
            }
        )
        orig_cb = kwargs.get("on_progress")
        preempt_ev = kwargs.get("preempt_event")

        def wrapped_cb(snap):
            nonlocal preempted_once
            if orig_cb is not None:
                orig_cb(snap)
            if not preempted_once and preempt_ev is not None and snap.frames_processed >= interrupt_at_frames:
                preempted_once = True
                preempt_ev.set()

        kwargs["on_progress"] = wrapped_cb
        return real_convert(*args, **kwargs)

    # Wrap convert_to_hls while preserving its signature so SpatialJobManager detects resume support.
    import functools

    engine.convert_to_hls = functools.wraps(real_convert)(spy_convert)

    manager = SpatialJobManager(cfg, engine)
    try:
        item = manager.create_job(CreateJobRequest(uri=str(sample), mode="priority", is_native_3d=True))
        done = _wait_for_status(manager, item.id, "ready_full", timeout=45.0)
        assert len(convert_calls) >= 2, f"Expected preemption + resume, got {convert_calls}"
        assert convert_calls[0]["start_seconds"] is None
        assert convert_calls[1]["start_seconds"] is not None and convert_calls[1]["start_seconds"] >= 2.0
        assert convert_calls[1]["audio_resume_delta_ticks"] is not None

        job_dir = cfg.cache_dir / item.id
        playlist = HlsPlaylistReader(job_dir / "index.m3u8").read(strict=True)
        metrics = manager.get_metrics(item.id)
        assert done.seekable and done.progress == 1.0
        assert metrics is not None
        assert metrics.total_frames == expected_frames
        assert metrics.segments_ready == playlist.segments_count

        # Verify exact video frames, 0.00ms audio overlap, monotonic DTS, and zero FFmpeg warnings.
        _assert_clean_hls_stream(cfg, job_dir, expected_frames)

        # Retired segments remain accessible during grace period, then are recycled cleanly with cache accounting.
        retired_before = dict(manager._jobs[item.id].retired_segments)
        for seg_name in retired_before:
            assert (job_dir / seg_name).is_file()
            manager.note_hls_access(item.id, seg_name)
        assert manager.cleanup_retired_segments() == 0

        # Once the grace period has passed, retired segments are recycled and deducted from disk accounting.
        manager._stale_segment_grace_seconds = 0.0
        manager.cleanup_retired_segments()
        disk_ts = sorted(p.name for p in job_dir.glob("*.ts"))
        assert disk_ts == sorted(name for name, _ in playlist.segment_sizes)
        actual_bytes = sum(p.stat().st_size for p in job_dir.iterdir() if p.is_file())
        refreshed = manager.get_item(item.id)
        assert refreshed.metrics.disk_bytes == actual_bytes
        assert manager.used_bytes == actual_bytes
    finally:
        manager.shutdown()


def test_prewarm_to_full_reuses_prefix_and_cleans_up_tail(tmp_path):
    cfg = _make_cfg(tmp_path, prewarm_slice_seconds=3.0)
    sample = _make_av_sample(cfg.samples_dir / "prewarm10s.mp4", cfg.ffmpeg_bin, "30/1", 10.0)
    engine = Spatial3DEngine(cfg)

    convert_calls: list[dict] = []
    real_convert = engine.convert_to_hls
    import functools

    def spy_convert(*args, **kwargs):
        convert_calls.append(
            {
                "max_seconds": kwargs.get("max_seconds"),
                "start_seconds": kwargs.get("start_seconds"),
            }
        )
        return real_convert(*args, **kwargs)

    engine.convert_to_hls = functools.wraps(real_convert)(spy_convert)
    manager = SpatialJobManager(cfg, engine)
    try:
        item = manager.create_job(CreateJobRequest(uri=str(sample), mode="prewarm", is_native_3d=True))
        deadline = time.monotonic() + 30.0
        while time.monotonic() < deadline:
            cur = manager.get_item(item.id)
            if cur and cur.metrics and cur.metrics.stage == "prewarmed_idle":
                break
            time.sleep(0.05)
        else:
            raise TimeoutError("prewarm did not finish")

        manager.focus_job(item.id)
        done = _wait_for_status(manager, item.id, "ready_full", timeout=45.0)
        assert len(convert_calls) == 2
        assert convert_calls[0]["start_seconds"] is None
        assert convert_calls[1]["start_seconds"] is not None and convert_calls[1]["start_seconds"] >= 2.0

        job_dir = cfg.cache_dir / item.id
        playlist = HlsPlaylistReader(job_dir / "index.m3u8").read(strict=True)
        assert playlist.segments_count == 10
        _assert_clean_hls_stream(cfg, job_dir, 300)

        manager.cleanup_retired_segments(force=True)
        disk_ts = sorted(p.name for p in job_dir.glob("*.ts"))
        assert len(disk_ts) == playlist.segments_count == 10
        assert manager.get_metrics(item.id).total_frames == 300
        actual_bytes = sum(p.stat().st_size for p in job_dir.iterdir() if p.is_file())
        assert manager.get_item(item.id).metrics.disk_bytes == actual_bytes
    finally:
        manager.shutdown()


def test_resume_after_seek_and_photo_preemption(tmp_path):
    import functools
    import threading

    cfg = _make_cfg(tmp_path)
    sample = _make_av_sample(cfg.samples_dir / "preempt_combo.mp4", cfg.ffmpeg_bin, "30/1", 10.0)
    engine = Spatial3DEngine(cfg)

    convert_calls: list[dict] = []
    real_convert = engine.convert_to_hls
    photo_triggered = threading.Event()
    photo_entered = threading.Event()
    photo_thread: list[threading.Thread] = []
    manager_holder: list[SpatialJobManager] = []

    def spy_convert(*args, **kwargs):
        convert_calls.append(
            {
                "job_dir": kwargs.get("job_dir"),
                "start_seconds": kwargs.get("start_seconds"),
            }
        )
        orig_progress = kwargs.get("on_progress")
        preempt_event = kwargs.get("preempt_event")
        if orig_progress is not None and kwargs.get("job_dir") is not None and not photo_triggered.is_set():
            def wrapped_progress(snap):
                orig_progress(snap)
                if not photo_triggered.is_set() and snap.hls.segments_count >= 3:
                    photo_triggered.set()
                    def run_photo():
                        with manager_holder[0].preempt_for_photo(timeout=10.0) as ready:
                            assert ready
                            photo_entered.set()
                    th = threading.Thread(target=run_photo, daemon=True)
                    photo_thread.append(th)
                    th.start()
                    if preempt_event is not None:
                        preempt_event.wait(timeout=5.0)
            kwargs["on_progress"] = wrapped_progress
        return real_convert(*args, **kwargs)

    engine.convert_to_hls = functools.wraps(real_convert)(spy_convert)
    manager = SpatialJobManager(cfg, engine)
    manager_holder.append(manager)
    try:
        item = manager.create_job(CreateJobRequest(uri=str(sample), mode="priority", is_native_3d=True))
        _wait_for_status(manager, item.id, "ready_full", timeout=45.0)
        for th in photo_thread:
            th.join(timeout=5.0)
        assert photo_triggered.is_set() and photo_entered.is_set()
        disk_calls = [c for c in convert_calls if c["job_dir"] is not None]
        assert len(disk_calls) >= 2, f"Expected preemption + resume, got calls={disk_calls}"
        assert disk_calls[1]["start_seconds"] is not None and disk_calls[1]["start_seconds"] > 0

        job_dir = cfg.cache_dir / item.id
        playlist = HlsPlaylistReader(job_dir / "index.m3u8").read(strict=True)
        _assert_clean_hls_stream(cfg, job_dir, 300)
        manager.cleanup_retired_segments(force=True)
        assert len(list(job_dir.glob("*.ts"))) == playlist.segments_count == 10
        assert manager.get_metrics(item.id).total_frames == 300
    finally:
        manager.shutdown()


def test_resume_handles_no_audio_and_short_audio_mkv(tmp_path):
    cfg = _make_cfg(tmp_path, prewarm_slice_seconds=3.0)
    no_audio = cfg.samples_dir / "silent_6s.mp4"
    subprocess.run(
        [
            cfg.ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30/1:duration=6.0",
            "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(no_audio),
        ],
        check=True,
    )
    short_audio_mkv = cfg.samples_dir / "short_audio_6s.mkv"
    subprocess.run(
        [
            cfg.ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30/1:duration=6.0",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ac", "2", "-ar", "48000", "-b:a", "128k",
            str(short_audio_mkv),
        ],
        check=True,
    )
    vid_dur, aud_dur = probe_stream_durations(cfg.ffprobe_bin, short_audio_mkv)
    assert vid_dur is not None and 5.5 <= vid_dur <= 6.5
    assert aud_dur is not None and 1.8 <= aud_dur <= 2.3

    engine = Spatial3DEngine(cfg)
    convert_calls: list[dict] = []
    real_convert = engine.convert_to_hls
    import functools

    def spy_convert(*args, **kwargs):
        convert_calls.append({"uri": kwargs["media"].local_path.name, "start_seconds": kwargs.get("start_seconds")})
        return real_convert(*args, **kwargs)

    engine.convert_to_hls = functools.wraps(real_convert)(spy_convert)
    manager = SpatialJobManager(cfg, engine)
    try:
        # Matroska 1ms timebase quantizes 179/30s to 5.967s so CFR 30fps decode yields 181 frames even continuously.
        for sample, expected_frames in ((no_audio, 180), (short_audio_mkv, 181)):
            item = manager.create_job(CreateJobRequest(uri=str(sample), mode="prewarm", is_native_3d=True))
            _wait_for_status(manager, item.id, "ready_partial", timeout=30.0)
            manager.create_job(CreateJobRequest(uri=str(sample), mode="full", is_native_3d=True))
            _wait_for_status(manager, item.id, "ready_full", timeout=45.0)
            job_dir = cfg.cache_dir / item.id
            playlist = HlsPlaylistReader(job_dir / "index.m3u8").read(strict=True)
            _assert_clean_hls_stream(cfg, job_dir, expected_frames)
            manager.cleanup_retired_segments(force=True)
            assert len(list(job_dir.glob("*.ts"))) == playlist.segments_count
            sample_calls = [c for c in convert_calls if c["uri"] == sample.name]
            assert len(sample_calls) >= 2 and sample_calls[-1]["start_seconds"] and sample_calls[-1]["start_seconds"] > 0
    finally:
        manager.shutdown()


def test_cleanup_retired_segments_skips_unreadable_playlist(tmp_path):
    cfg = _make_cfg(tmp_path, prewarm_slice_seconds=3.0)
    sample = _make_av_sample(cfg.samples_dir / "guard_6s.mp4", cfg.ffmpeg_bin, "30/1", 6.0)
    engine = Spatial3DEngine(cfg)
    manager = SpatialJobManager(cfg, engine)
    try:
        item = manager.create_job(CreateJobRequest(uri=str(sample), mode="full", is_native_3d=True))
        _wait_for_status(manager, item.id, "ready_full", timeout=45.0)
        job_dir = cfg.cache_dir / item.id
        ts_before = sorted(p.name for p in job_dir.glob("*.ts"))
        assert len(ts_before) == 6
        with manager._lock:
            rec = manager._jobs[item.id]
            rec.retired_segments[ts_before[0]] = 0.0
        # Simulate transient unreadable/missing index.m3u8: must NOT recycle any .ts files!
        m3u8 = job_dir / "index.m3u8"
        backup = job_dir / "index.m3u8.bak"
        m3u8.replace(backup)
        try:
            removed = manager.cleanup_retired_segments(force=True)
            assert removed == 0
            assert sorted(p.name for p in job_dir.glob("*.ts")) == ts_before
        finally:
            backup.replace(m3u8)
    finally:
        manager.shutdown()
