"""End-to-end tests for Quest PC compatibility layer (ffprobe, audio remux, HDR tonemap, transcode)."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import config, db as database, folders, quest_compat
from app.main import app


def _ffprobe_json(path: Path) -> dict:
    raw = subprocess.check_output(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        stderr=subprocess.DEVNULL,
    ).decode("utf-8", "replace")
    return json.loads(raw)


def _run_ffmpeg(*args: str) -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
        check=True,
    )


class QuestCompatStrategyTests(unittest.TestCase):
    def test_strategy_matrix(self):
        # Direct play cases
        for info in [
            {"ext": "mp4", "formats": ["mov", "mp4"], "vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "aac"},
            {"ext": "mkv", "formats": ["matroska", "webm"], "vcodec": "hevc", "pix_fmt": "yuv420p10le", "has_audio": True, "acodec": "aac"},
            {"ext": "webm", "formats": ["matroska", "webm"], "vcodec": "vp9", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "opus"},
            {"ext": "mp4", "formats": ["mov", "mp4"], "vcodec": "av1", "pix_fmt": "yuv420p10le", "has_audio": False, "acodec": ""},
        ]:
            plan = quest_compat.decide_quest_strategy(info)
            self.assertEqual(plan.mode, "direct", info)

        # Audio remux / container remux cases (-c:v copy), including misnamed .mp4 containing AVI
        for info in [
            {"ext": "mkv", "formats": ["matroska"], "vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "dts"},
            {"ext": "mkv", "formats": ["matroska"], "vcodec": "hevc", "pix_fmt": "yuv420p10le", "has_audio": True, "acodec": "truehd"},
            {"ext": "mkv", "formats": ["matroska"], "vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "eac3"},
            {"ext": "mkv", "formats": ["matroska"], "vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "ac3"},
            {"ext": "avi", "formats": ["avi"], "vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "mp3"},
            {"ext": "flv", "formats": ["flv"], "vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "aac"},
            {"ext": "m2ts", "formats": ["mpegts"], "vcodec": "hevc", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "aac"},
            {"ext": "mp4", "formats": ["avi"], "vcodec": "h264", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "aac"},
        ]:
            plan = quest_compat.decide_quest_strategy(info)
            self.assertEqual(plan.mode, "remux_audio", info)

        # HDR cases including Dolby Vision 8.4 (iPhone HLG base layer)
        for hdr_type, transfer, dovi, bl_compat, expected_trc in [
            ("hdr10", "smpte2084", False, 0, "smpte2084"),
            ("hlg", "arib-std-b67", False, 0, "arib-std-b67"),
            ("dovi", "smpte2084", True, 1, "smpte2084"),
            ("dovi", "arib-std-b67", True, 4, "arib-std-b67"),
            ("dovi", "", True, 4, "arib-std-b67"),
        ]:
            plan = quest_compat.decide_quest_strategy({
                "ext": "mkv", "formats": ["matroska"], "vcodec": "hevc", "pix_fmt": "yuv420p10le",
                "has_audio": True, "acodec": "aac", "is_hdr": True,
                "hdr_type": hdr_type, "color_transfer": transfer, "has_dovi": dovi,
                "dv_bl_signal_compatibility_id": bl_compat,
            })
            self.assertEqual(plan.mode, "transcode_hdr")
            self.assertTrue(plan.is_hdr)
            self.assertEqual(plan.hdr_base_transfer, expected_trc)
            vf = quest_compat._build_video_filter(plan)
            self.assertIn(f"color_trc={expected_trc}", vf)

        # Video transcode fallback cases
        for info in [
            {"ext": "wmv", "formats": ["asf"], "vcodec": "wmv3", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "wmav2"},
            {"ext": "mov", "formats": ["mov"], "vcodec": "prores", "pix_fmt": "yuv422p10le", "has_audio": True, "acodec": "pcm_s16le"},
            {"ext": "vob", "formats": ["mpeg"], "vcodec": "mpeg2video", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "ac3"},
            {"ext": "mkv", "formats": ["matroska"], "vcodec": "h264", "vprofile": "high 10", "pix_fmt": "yuv420p10le", "has_audio": True, "acodec": "aac"},
            {"ext": "mp4", "formats": ["mov", "mp4"], "vcodec": "h264", "pix_fmt": "yuv444p", "has_audio": True, "acodec": "aac"},
            {"ext": "mkv", "formats": ["matroska"], "vcodec": "vp9", "pix_fmt": "yuv420p", "has_audio": True, "acodec": "dts"},
        ]:
            plan = quest_compat.decide_quest_strategy(info)
            self.assertEqual(plan.mode, "transcode_video", info)

    def test_command_maps_exact_default_audio_stream_index(self):
        plan = quest_compat.decide_quest_strategy({
            "ext": "mkv", "formats": ["matroska"], "vcodec": "h264", "pix_fmt": "yuv420p",
            "video_stream_index": 0, "audio_stream_index": 2, "has_audio": True,
            "acodec": "eac3", "audio_channels": 6,
        })
        cmd = quest_compat.build_ffmpeg_command("in.mkv", plan, Path("out"), "ffmpeg", "copy", generation=3)
        self.assertIn("0:0", cmd)
        self.assertIn("0:2", cmd)
        self.assertNotIn("0:a:0?", cmd)
        self.assertTrue(any("g3_seg_%05d.ts" in arg for arg in cmd))

    def test_lgpl_encoder_selection_and_flags_without_libx264(self):
        plan = quest_compat.CompatPlan(
            mode="transcode_video", vcodec="mpeg2video", acodec="ac3",
            video_stream_index=0, audio_stream_index=1, audio_channels=2,
            has_audio=True, ext="vob", width=720, height=480, fps=25.0, probed=True,
        )
        # Simulate bundled LGPL ffmpeg (no libx264/libx265, no NVENC hardware available).
        lgpl_compiled = {"h264_nvenc", "h264_qsv", "h264_amf", "h264_mf", "libopenh264"}
        with patch("app.quest_compat._list_compiled_encoders", return_value=lgpl_compiled), \
                patch("app.quest_compat._probe_encoder_works", side_effect=lambda _ff, enc: enc in {"h264_mf", "libopenh264"}):
            quest_compat._ENC_CACHE.clear()
            quest_compat._COMPILED_ENC_CACHE.clear()
            self.assertEqual(quest_compat.select_video_encoder(plan, "lgpl-ffmpeg"), "h264_mf")
            self.assertEqual(quest_compat.select_video_encoder(plan, "lgpl-ffmpeg", allow_hw=False), "libopenh264")
            self.assertEqual(quest_compat._fallback_encoders_for("h264_nvenc", plan, "lgpl-ffmpeg"), ["h264_mf", "libopenh264"])
            self.assertEqual(quest_compat._fallback_encoders_for("h264_mf", plan, "lgpl-ffmpeg"), ["libopenh264"])

        # Intel QSV / AMD AMF take priority over generic MediaFoundation when available.
        with patch("app.quest_compat._list_compiled_encoders", return_value=lgpl_compiled), \
                patch("app.quest_compat._probe_encoder_works", side_effect=lambda _ff, enc: enc in {"h264_qsv", "h264_mf", "libopenh264"}):
            quest_compat._ENC_CACHE.clear()
            quest_compat._COMPILED_ENC_CACHE.clear()
            self.assertEqual(quest_compat.select_video_encoder(plan, "intel-ffmpeg"), "h264_qsv")

        nv_cmd = quest_compat.build_ffmpeg_command("a.vob", plan, Path("out"), "ffmpeg", "h264_nvenc")
        self.assertIn("-forced-idr", nv_cmd)
        self.assertIn("h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1:video_full_range_flag=0", nv_cmd)

        for enc in ("h264_qsv", "h264_amf", "h264_mf", "libopenh264"):
            ecmd = quest_compat.build_ffmpeg_command("a.vob", plan, Path("out"), "ffmpeg", enc)
            self.assertIn(enc, ecmd)
            self.assertNotIn("-crf", ecmd)
            self.assertIn("-bsf:v", ecmd)


class QuestCompatEndpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.media_dir = self.root / "media"
        self.media_dir.mkdir()
        self.patches = [
            patch.object(database, "DB_PATH", self.root / "library.db"),
            patch.object(database, "_INITIALIZED", False),
            patch.object(config, "DATA_DIR", self.root),
            patch("app.quest.ensure_access_token", return_value="compat-secret"),
            patch("app.main.ensure_access_token", return_value="compat-secret"),
        ]
        for p in self.patches:
            p.start()
        database.init_db()
        quest_compat._PROBE_CACHE.clear()
        quest_compat._ENC_CACHE.clear()
        quest_compat._COMPILED_ENC_CACHE.clear()
        self.auth = {"X-Access-Token": "compat-secret"}
        self.client = TestClient(app, client=("192.0.2.20", 4321), headers=self.auth)

    def tearDown(self):
        quest_compat.shutdown()
        self.client.close()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def _register_movie(self, movie_id: int, path: Path) -> None:
        with database.db() as conn:
            conn.execute("INSERT INTO movies(id,key,title) VALUES(?,?,?)", (movie_id, f"m{movie_id}", path.stem))
            conn.execute(
                "INSERT INTO movie_files(id,movie_id,path,filename,size) VALUES(?,?,?,?,?)",
                (movie_id * 10, movie_id, str(path), path.name, path.stat().st_size),
            )

    def test_direct_mp4_stays_original_without_creating_compat_cache(self):
        src = self.media_dir / "direct.mp4"
        _run_ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1.5:r=25",
            "-f", "lavfi", "-i", "sine=f=440:d=1.5:r=48000",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ac", "2", str(src),
        )
        self._register_movie(1, src)
        res = self.client.post("/api/quest/playback/1", json={"player": "internal"}).json()
        self.assertEqual(res["compat_mode"], "direct")
        self.assertFalse(res["hdr"])
        self.assertGreater(res["bitrate_bps"], 0)
        self.assertGreater(res["duration"], 1.0)
        self.assertEqual(res["compat_status_path"], "")
        self.assertNotIn("/compat/", res["media_path"])
        self.assertEqual(res["preview_path"], res["media_path"] + "/preview.jpg")
        self.assertFalse((self.root / "compat_hls").exists())

    def test_multisegment_mkv_default_ac3_track_remuxes_and_clears_active_job(self):
        # 9-second clip (>2x 4s HLS segment length) with commentary AAC at stream 1 and default AC3 at stream 2.
        src = self.media_dir / "movie_multi_ac3.mkv"
        _run_ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=s=320x180:d=9:r=25",
            "-f", "lavfi", "-i", "sine=f=300:d=9:r=48000",
            "-f", "lavfi", "-i", "sine=f=880:d=9:r=48000",
            "-map", "0:v:0", "-map", "1:a:0", "-map", "2:a:0",
            "-c:v", "libx264", "-preset", "ultrafast", "-g", "50", "-pix_fmt", "yuv420p",
            "-c:a:0", "aac", "-ac:a:0", "2", "-disposition:a:0", "0",
            "-c:a:1", "ac3", "-ac:a:1", "6", "-b:a:1", "384k", "-disposition:a:1", "default",
            str(src),
        )
        self._register_movie(2, src)

        # Skybox still gets untouched direct URL.
        sky = self.client.post("/api/quest/playback/2", json={"player": "skybox"}).json()
        self.assertEqual(sky["compat_mode"], "direct")
        self.assertNotIn("/compat/", sky["media_path"])

        res = self.client.post("/api/quest/playback/2", json={"player": "internal"}).json()
        self.assertEqual(res["compat_mode"], "remux_audio")
        self.assertEqual(res["mime_type"], "application/vnd.apple.mpegurl")
        self.assertGreaterEqual(res["duration"], 8.5)
        self.assertTrue(res["media_path"].endswith("/compat/index.m3u8"))
        self.assertTrue(res["compat_status_path"].endswith("/compat/status"))
        self.assertTrue(res["preview_path"].endswith("/preview.jpg"))
        self.assertNotIn("/compat/", res["preview_path"])

        pl = self.client.get(res["media_path"])
        self.assertEqual(pl.status_code, 200, pl.text)
        self.assertIn("#EXTM3U", pl.text)

        # Wait briefly for completion and verify >=2 segments + status endpoint + _JOBS cleanup.
        for _ in range(40):
            st = self.client.get(res["compat_status_path"]).json()
            if st["complete"]:
                break
            time.sleep(0.1)
        self.assertTrue(st["complete"], st)
        self.assertGreaterEqual(st["ready_seconds"], 8.0)
        self.assertGreaterEqual(st["total_seconds"], 8.5)
        self.assertEqual(len(quest_compat._JOBS), 0)

        pl_final = self.client.get(res["media_path"])
        segs = [ln.strip() for ln in pl_final.text.splitlines() if ln.strip().endswith(".ts")]
        self.assertGreaterEqual(len(segs), 2, pl_final.text)
        self.assertTrue(segs[0].startswith("g"))

        base = res["media_path"].rsplit("/", 1)[0]
        seg_resp = self.client.get(f"{base}/{segs[0]}")
        self.assertEqual(seg_resp.status_code, 200)
        self.assertEqual(seg_resp.headers["content-type"], "video/mp2t")
        seg_file = self.root / "downloaded_remux.ts"
        seg_file.write_bytes(seg_resp.content)
        probed = _ffprobe_json(seg_file)
        codecs = {s["codec_type"]: s for s in probed["streams"]}
        self.assertEqual(codecs["video"]["codec_name"], "h264")
        self.assertEqual(codecs["audio"]["codec_name"], "aac")
        self.assertEqual(codecs["audio"]["channels"], 2)
        self.assertEqual(int(codecs["audio"]["sample_rate"]), 48000)

        # Scrub preview still works via preview_path.
        prev = self.client.get(res["preview_path"] + "?ms=300")
        self.assertEqual(prev.status_code, 200)
        self.assertEqual(prev.headers["content-type"], "image/jpeg")

        # Security: invalid segment rejected; staging allows playlist, status, and generation segments.
        self.assertEqual(self.client.get(f"{base}/not_a_seg.ts").status_code, 400)
        self.assertEqual(self.client.get(f"{base}/g1_seg_99999.ts").status_code, 404)
        with patch("app.main.STAGING", True):
            self.assertEqual(self.client.get(res["media_path"]).status_code, 200)
            self.assertEqual(self.client.get(res["compat_status_path"]).status_code, 200)
            self.assertEqual(self.client.get(f"{base}/{segs[0]}").status_code, 200)

    def test_hdr10_mkv_tonemaps_to_bt709_sdr_8bit(self):
        src = self.media_dir / "sample_hdr10.mkv"
        _run_ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1.5:r=25",
            "-f", "lavfi", "-i", "sine=f=520:d=1.5:r=48000",
            "-vf", "format=yuv420p10le,setparams=color_primaries=bt2020:color_trc=smpte2084:colorspace=bt2020nc",
            "-c:v", "libx265", "-preset", "ultrafast",
            "-x265-params", "colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc",
            "-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc",
            "-c:a", "aac", "-ac", "2", str(src),
        )
        self._register_movie(3, src)
        res = self.client.post("/api/quest/playback/3", json={"player": "internal"}).json()
        self.assertEqual(res["compat_mode"], "transcode_hdr")
        self.assertTrue(res["hdr"])
        self.assertTrue(res["media_path"].endswith("/compat/index.m3u8"))

        pl = self.client.get(res["media_path"])
        self.assertEqual(pl.status_code, 200, pl.text)
        segs = [ln.strip() for ln in pl.text.splitlines() if ln.strip().endswith(".ts")]
        self.assertGreaterEqual(len(segs), 1)
        base = res["media_path"].rsplit("/", 1)[0]
        seg_file = self.root / "downloaded_hdr.ts"
        seg_file.write_bytes(self.client.get(f"{base}/{segs[0]}").content)
        probed = _ffprobe_json(seg_file)
        v = next(s for s in probed["streams"] if s["codec_type"] == "video")
        self.assertEqual(v["pix_fmt"], "yuv420p")
        self.assertEqual(v.get("color_transfer"), "bt709")
        self.assertEqual(v.get("color_primaries"), "bt709")

    def test_legacy_mpeg2_vob_transcodes_and_nvenc_falls_back_to_libx264(self):
        src = self.media_dir / "legacy.vob"
        _run_ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1.5:r=25",
            "-f", "lavfi", "-i", "sine=f=660:d=1.5:r=48000",
            "-c:v", "mpeg2video", "-q:v", "5",
            "-c:a", "ac3", "-ac", "2", "-f", "mpeg", str(src),
        )
        self._register_movie(4, src)
        res = self.client.post("/api/quest/playback/4", json={"player": "internal"}).json()
        self.assertEqual(res["compat_mode"], "transcode_video")

        real_popen = subprocess.Popen
        calls: list[list[str]] = []

        def failing_nvenc_popen(cmd, *args, **kwargs):
            calls.append(list(cmd))
            if "h264_nvenc" in cmd:
                return real_popen(["ffmpeg", "-nostdin", "-f", "invalid_muxer_xyz"], *args, **kwargs)
            return real_popen(cmd, *args, **kwargs)

        with patch("app.quest_compat.select_video_encoder", return_value="h264_nvenc"), \
                patch("app.quest_compat.subprocess.Popen", side_effect=failing_nvenc_popen):
            pl = self.client.get(res["media_path"])
        self.assertEqual(pl.status_code, 200, pl.text)
        self.assertTrue(any("h264_nvenc" in c for c in calls))
        self.assertTrue(any("libx264" in c for c in calls))
        segs = [ln.strip() for ln in pl.text.splitlines() if ln.strip().endswith(".ts")]
        base = res["media_path"].rsplit("/", 1)[0]
        seg_file = self.root / "downloaded_vob.ts"
        seg_file.write_bytes(self.client.get(f"{base}/{segs[0]}").content)
        probed = _ffprobe_json(seg_file)
        codecs = {s["codec_type"]: s for s in probed["streams"]}
        self.assertEqual(codecs["video"]["codec_name"], "h264")
        self.assertEqual(codecs["video"]["pix_fmt"], "yuv420p")
        self.assertEqual(codecs["video"].get("color_transfer"), "bt709")
        self.assertEqual(codecs["video"].get("color_primaries"), "bt709")
        self.assertEqual(codecs["audio"]["codec_name"], "aac")

    def test_vob_transcodes_with_bundled_lgpl_ffmpeg_without_nvenc(self):
        bundled_ffmpeg = Path(r"H:\ABPlayer-Dist\data\runtime\ffmpeg\ffmpeg.exe")
        if not bundled_ffmpeg.is_file():
            self.skipTest("Bundled LGPL ffmpeg not present on this machine")
        src = self.media_dir / "legacy_lgpl.vob"
        _run_ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=s=320x180:d=4.5:r=25",
            "-f", "lavfi", "-i", "sine=f=660:d=4.5:r=48000",
            "-c:v", "mpeg2video", "-q:v", "5",
            "-c:a", "ac3", "-ac", "2", "-f", "mpeg", str(src),
        )
        cfg = {"ffmpeg_path": str(bundled_ffmpeg)}
        # Force NVENC probe failure to simulate a non-NVIDIA external PC with bundled LGPL ffmpeg (no libx264).
        real_probe = quest_compat._probe_encoder_works
        def no_nvenc_probe(ff, enc):
            if "nvenc" in enc:
                return False
            return real_probe(ff, enc)

        quest_compat._ENC_CACHE.clear()
        quest_compat._COMPILED_ENC_CACHE.clear()
        try:
            with patch("app.quest_compat._probe_encoder_works", side_effect=no_nvenc_probe):
                plan_preview = quest_compat.plan_playback(str(src), cfg)
                selected_enc = quest_compat.select_video_encoder(plan_preview, str(bundled_ffmpeg))
                self.assertIn(selected_enc, ("h264_qsv", "h264_amf", "h264_mf", "libopenh264"))
                pl_bytes, plan = quest_compat.ensure_compat_playlist(str(src), cfg)
                seg_name = next(ln.strip() for ln in pl_bytes.decode("utf-8").splitlines() if ln.strip().endswith(".ts"))
                seg_path = quest_compat.resolve_compat_segment(str(src), seg_name, cfg)
                probed = _ffprobe_json(seg_path)
        finally:
            quest_compat._ENC_CACHE.clear()
            quest_compat._COMPILED_ENC_CACHE.clear()
        self.assertEqual(plan.mode, "transcode_video")
        self.assertTrue(seg_path.is_file())
        codecs = {s["codec_type"]: s for s in probed["streams"]}
        self.assertEqual(codecs["video"]["codec_name"], "h264")
        self.assertEqual(codecs["video"]["pix_fmt"], "yuv420p")
        self.assertEqual(codecs["video"].get("color_transfer"), "bt709")
        self.assertEqual(codecs["video"].get("color_primaries"), "bt709")
        self.assertEqual(codecs["audio"]["codec_name"], "aac")

    def test_folder_playback_disk_full_507_read_only_403_and_single_headset_preemption(self):
        src = self.media_dir / "folder_ac3.mkv"
        _run_ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1.2:r=25",
            "-f", "lavfi", "-i", "sine=f=440:d=1.2:r=48000",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "ac3", "-ac", "2", str(src),
        )
        with database.db() as conn:
            conn.execute("INSERT INTO pc_roots(id,path,ordinal) VALUES('r1',?,0)", (str(self.media_dir),))
            st = src.stat()
            conn.execute(
                "INSERT INTO pc_entries(id,root_id,path,folder_id,size,mtime_ns) VALUES(50,'r1',?,NULL,?,?)",
                (str(src), st.st_size, st.st_mtime_ns),
            )
        res = self.client.post(f"/api/quest/folder-playback/{folders.PC_BASE + 50}", json={"player": "internal"})
        self.assertEqual(res.status_code, 200, res.text)
        res = res.json()
        self.assertEqual(res["compat_mode"], "remux_audio")
        self.assertFalse(res["compat_ready"])
        self.assertTrue(res["media_path"].endswith("/compat/index.m3u8"))

        # AVM_READ_ONLY forbids creating new compat cache via GET without touching filesystem.
        with patch("app.quest_compat.config.read_only", return_value=True):
            r403 = self.client.get(res["media_path"])
        self.assertEqual(r403.status_code, 403)
        self.assertFalse((self.root / "compat_hls").exists())

        # Disk full returns 507.
        fake_usage = type("Usage", (), {"total": 10**9, "used": 10**9, "free": 1024})()
        with patch("app.quest_compat.shutil.disk_usage", return_value=fake_usage):
            r507 = self.client.get(res["media_path"])
        self.assertEqual(r507.status_code, 507)

        # Single-headset zapping: starting a new compat stream immediately preempts the previous
        # unfinished transcode instead of blocking the user with HTTP 503.
        dummy_plan = quest_compat.CompatPlan(mode="remux_audio")
        fake_prev = quest_compat._CompatJob("active_prev", str(src), dummy_plan, self.root / "compat_hls/active_prev", "ffmpeg", "copy", 1, selection_seq=1)
        fake_prev.status = "running"
        fake_prev.touch()
        with quest_compat._JOBS_LOCK:
            quest_compat._JOBS["active_prev"] = fake_prev
        try:
            r200 = self.client.get(res["media_path"])
            self.assertEqual(r200.status_code, 200, r200.text)
            self.assertTrue(fake_prev.cancelled)
            self.assertNotIn("active_prev", quest_compat._JOBS)
            # Wait briefly for completion and verify subsequent ticket reports compat_ready=True.
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                st_res = self.client.get(res["compat_status_path"]).json()
                if st_res["complete"]:
                    break
                time.sleep(0.05)
            res2 = self.client.post(f"/api/quest/folder-playback/{folders.PC_BASE + 50}", json={"player": "internal"}).json()
            self.assertTrue(res2["compat_ready"])
        finally:
            with quest_compat._JOBS_LOCK:
                quest_compat._JOBS.pop("active_prev", None)

    def test_stale_ticket_cannot_preempt_newer_selection_and_published_failure_does_not_restart(self):
        src_a = self.media_dir / "movie_alpha.mkv"
        src_b = self.media_dir / "movie_beta.mkv"
        for src in (src_a, src_b):
            _run_ffmpeg(
                "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1.2:r=25",
                "-f", "lavfi", "-i", "sine=f=440:d=1.2:r=48000",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "ac3", "-ac", "2", str(src),
            )
        self._register_movie(10, src_a)
        self._register_movie(11, src_b)
        resp_a = self.client.post("/api/quest/playback/10", json={"player": "internal"})
        resp_b = self.client.post("/api/quest/playback/11", json={"player": "internal"})
        self.assertEqual(resp_a.status_code, 200, resp_a.text)
        self.assertEqual(resp_b.status_code, 200, resp_b.text)
        ticket_a = resp_a.json()
        ticket_b = resp_b.json()

        # Simulate B actively running with its newer selection sequence.
        plan_b = quest_compat.plan_playback(str(src_b))
        key_b = quest_compat._job_key(str(src_b), plan_b)
        seq_b = quest_compat._SELECTION_SEQ
        fake_b = quest_compat._CompatJob(key_b, str(src_b), plan_b, self.root / "compat_hls" / key_b, "ffmpeg", "copy", 1, selection_seq=seq_b)
        fake_b.status = "running"
        fake_b.touch()
        with quest_compat._JOBS_LOCK:
            quest_compat._ACTIVE_SELECTION_SEQ = seq_b
            quest_compat._JOBS[key_b] = fake_b
        try:
            # Late refresh from older movie A must be rejected (409) and must NOT cancel B.
            r409 = self.client.get(ticket_a["media_path"])
            self.assertEqual(r409.status_code, 409)
            self.assertFalse(fake_b.cancelled)
            self.assertIn(key_b, quest_compat._JOBS)
        finally:
            with quest_compat._JOBS_LOCK:
                quest_compat._JOBS.pop(key_b, None)

        # Published failure on ticket_b must keep returning 507 on same ticket without wiping directory,
        # while a fresh playback ticket cleanly retries and succeeds.
        out_b = self.root / "compat_hls" / key_b
        out_b.mkdir(parents=True, exist_ok=True)
        published_seg = out_b / "g1_seg_00000.ts"
        published_seg.write_bytes(b"published-segment-bytes")
        with quest_compat._JOBS_LOCK:
            quest_compat._FAILED_PUBLISHED[(key_b, seq_b)] = (time.monotonic() + 60.0, True, "模拟编码中途磁盘满")
        r507 = self.client.get(ticket_b["media_path"])
        self.assertEqual(r507.status_code, 507)
        self.assertTrue(published_seg.is_file())

        fresh_b = self.client.post("/api/quest/playback/11", json={"player": "internal"}).json()
        r200 = self.client.get(fresh_b["media_path"])
        self.assertEqual(r200.status_code, 200, r200.text)

    def test_restart_old_epoch_ticket_cannot_block_new_selections_and_failed_job_cannot_publish(self):
        src_a = self.media_dir / "restart_old.mkv"
        src_b = self.media_dir / "restart_new.mkv"
        for src in (src_a, src_b):
            _run_ffmpeg(
                "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1.2:r=25",
                "-f", "lavfi", "-i", "sine=f=440:d=1.2:r=48000",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "ac3", "-ac", "2", str(src),
            )
        # Simulate a ticket from a prior AVM process with high seq=50, followed by AVM restart (new epoch, seq=1).
        quest_compat.shutdown()
        old_data, _ = quest_compat.ensure_compat_playlist(
            str(src_a), selection_seq=50, selection_epoch="old-process-epoch",
        )
        self.assertIn(b"#EXTM3U", old_data)
        self.assertEqual(quest_compat._ACTIVE_SELECTION_SEQ, 0)

        new_seq = quest_compat.next_selection_seq()
        new_data, _ = quest_compat.ensure_compat_playlist(
            str(src_b), selection_seq=new_seq, selection_epoch=quest_compat.process_epoch(),
        )
        self.assertIn(b"#EXTM3U", new_data)

        # Once a new-epoch selection is active, an uncached old-epoch refresh is rejected as stale.
        src_c = self.media_dir / "restart_stale.mkv"
        _run_ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=s=320x180:d=1.2:r=25",
            "-f", "lavfi", "-i", "sine=f=440:d=1.2:r=48000",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "ac3", "-ac", "2", str(src_c),
        )
        with self.assertRaises(quest_compat.CompatStaleRequestError):
            quest_compat.ensure_compat_playlist(str(src_c), selection_seq=50, selection_epoch="old-process-epoch")

        # Verify a job that already transitioned to failed after writing an initial segment NEVER publishes.
        plan_c = quest_compat.plan_playback(str(src_c))
        key_c = quest_compat._job_key(str(src_c), plan_c)
        out_c = self.root / "compat_hls" / key_c
        out_c.mkdir(parents=True, exist_ok=True)
        (out_c / "g1_seg_00000.ts").write_bytes(b"partial")
        (out_c / "index.m3u8").write_text("#EXTM3U\n#EXTINF:4.0,\ng1_seg_00000.ts\n", encoding="utf-8")
        failed_job = quest_compat._CompatJob(key_c, str(src_c), plan_c, out_c, "ffmpeg", "copy", 1, selection_seq=999)
        failed_job.status = "failed"
        failed_job.error = "simulated early crash"
        with quest_compat._JOBS_LOCK:
            quest_compat._JOBS[key_c] = failed_job
        # Directly exercise the wait-loop linearizability by simulating an already-failed active entry:
        # ensure_compat_playlist pops finished jobs from _JOBS, so test the atomic lock gate via _run_job race.
        with quest_compat._JOBS_LOCK:
            quest_compat._JOBS.pop(key_c, None)

        real_popen = subprocess.Popen

        def crash_after_first_seg(cmd, *args, **kwargs):
            (out_c / "g1_seg_00000.ts").write_bytes(b"partial-seg")
            (out_c / "index.m3u8").write_text("#EXTM3U\n#EXTINF:4.0,\ng1_seg_00000.ts\n", encoding="utf-8")
            return real_popen(["ffmpeg", "-nostdin", "-f", "invalid_muxer_xyz"], *args, **kwargs)

        with patch("app.quest_compat.subprocess.Popen", side_effect=crash_after_first_seg):
            seq_c = quest_compat.next_selection_seq()
            try:
                quest_compat.ensure_compat_playlist(
                    str(src_c), selection_seq=seq_c, selection_epoch=quest_compat.process_epoch(),
                )
                # If the waiter won the lock before ffmpeg exited, _FAILED_PUBLISHED MUST record the failure
                # once _run_job finishes.
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline and (key_c, seq_c) not in quest_compat._FAILED_PUBLISHED:
                    time.sleep(0.05)
                self.assertIn((key_c, seq_c), quest_compat._FAILED_PUBLISHED)
            except quest_compat.CompatStreamError:
                # If worker won the lock first, waiter properly raised instead of publishing a doomed stream.
                pass


if __name__ == "__main__":
    unittest.main()
