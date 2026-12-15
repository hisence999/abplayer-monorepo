from __future__ import annotations

import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

import pytest

from spatial_3d_server.bilibili_media import BilibiliMedia, is_allowed_bilibili_media_url
from spatial_3d_server.media_streams import MediaRouteError


@pytest.fixture(scope="module")
def bili_media_files(tmp_path_factory):
    root = tmp_path_factory.mktemp("bili_tracks")
    clip = root / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=160x90:d=4:r=12",
            "-f",
            "lavfi",
            "-i",
            "sine=d=4",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-movflags",
            "+faststart",
            str(clip),
        ],
        check=True,
    )
    for label, track in [("video", "v"), ("audio", "a")]:
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(clip),
                "-map",
                f"0:{track}",
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                "-f",
                "mp4",
                str(root / f"{label}.m4s"),
            ],
            check=True,
        )
    return root


@pytest.fixture
def local_bili_cdn(bili_media_files, monkeypatch):
    calls: list[tuple[str, str | None, str | None]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            calls.append((path, self.headers.get("Referer"), self.headers.get("Range")))
            if path == "/broken.mp4":
                self.send_error(403)
                return
            mapping = {
                "/clip.mp4": (bili_media_files / "clip.mp4", "video/mp4"),
                "/video.m4s": (bili_media_files / "video.m4s", "video/mp4"),
                "/audio.m4s": (bili_media_files / "audio.m4s", "audio/mp4"),
            }
            if path not in mapping:
                self.send_error(404)
                return
            fpath, mime = mapping[path]
            payload = fpath.read_bytes()
            status, content_range = 200, None
            rng = self.headers.get("Range", "")
            if rng.startswith("bytes="):
                first, last = rng[6:].split("-", 1)
                start = int(first)
                end = min(int(last) if last else len(payload) - 1, len(payload) - 1)
                if start >= len(payload):
                    self.send_error(416)
                    return
                content_range = f"bytes {start}-{end}/{len(payload)}"
                payload, status = payload[start : end + 1], 206
            self.send_response(status)
            if content_range:
                self.send_header("Content-Range", content_range)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    from local_client import synthetic_cdn
    origin = synthetic_cdn(monkeypatch, server)
    yield origin, calls
    server.shutdown()
    server.server_close()
    thread.join()


def test_allowed_bilibili_media_host_guard() -> None:
    assert is_allowed_bilibili_media_url("https://upos-sz-mirrorcos.bilivideo.com/upgcxcode/test.m4s")
    assert is_allowed_bilibili_media_url("https://cn-sccd-ct-02-16.bilivideo.com/test.mp4")
    assert not is_allowed_bilibili_media_url("http://127.0.0.1:12345/clip.mp4")
    assert not is_allowed_bilibili_media_url("https://evil.example.com/clip.mp4")
    assert not is_allowed_bilibili_media_url("file:///C:/Windows/win.ini")


def test_bilibili_durl_preview_with_backup_failover_and_range(local_bili_cdn, monkeypatch) -> None:
    origin, calls = local_bili_cdn
    media = BilibiliMedia("ffmpeg", "ffprobe")

    monkeypatch.setattr(media, "ensure_cookies", lambda c=None: {"buvid3": "test-buvid"})
    monkeypatch.setattr(
        media,
        "resolve_video_info",
        lambda uri, page=1, user_cookies=None: {
            "bvid": "BV1GJ411x7h7",
            "aid": 1,
            "cid": 1001,
            "title": "Test Bili",
            "duration": 4.0,
            "canonical_uri": "https://www.bilibili.com/video/BV1GJ411x7h7",
        },
    )
    monkeypatch.setattr(
        media,
        "_fetch_playurl",
        lambda bvid, cid, cookies, *, dash: {
            "durl": [
                {
                    "url": f"{origin}/broken.mp4",
                    "backup_url": [f"{origin}/clip.mp4"],
                    "size": 1024,
                    "length": 4000,
                }
            ]
        },
    )

    res = media.preview("https://www.bilibili.com/video/BV1GJ411x7h7", byte_range="bytes=0-63")
    resp = res["response"]
    try:
        assert resp.status == 206
        assert resp.headers["Content-Range"].startswith("bytes 0-63/")
        assert len(b"".join(resp.body)) == 64
    finally:
        resp.close()

    assert any(path == "/broken.mp4" for path, _, _ in calls)
    assert any(path == "/clip.mp4" and ref == "https://www.bilibili.com/" for path, ref, _ in calls)


def test_bilibili_dash_preview_and_full_plus_section_download(local_bili_cdn, tmp_path: Path, monkeypatch) -> None:
    origin, _ = local_bili_cdn
    media = BilibiliMedia("ffmpeg", "ffprobe")

    monkeypatch.setattr(media, "ensure_cookies", lambda c=None: {"buvid3": "test-buvid"})
    monkeypatch.setattr(
        media,
        "resolve_video_info",
        lambda uri, page=1, user_cookies=None: {
            "bvid": "BV1GJ411x7h7",
            "aid": 1,
            "cid": 1001,
            "title": "Test DASH",
            "duration": 4.0,
            "canonical_uri": "https://www.bilibili.com/video/BV1GJ411x7h7",
        },
    )

    def fake_playurl(bvid, cid, cookies, *, dash):
        if not dash:
            raise MediaRouteError("no durl")
        return {
            "dash": {
                "video": [
                    {"height": 1080, "codecid": 7, "bandwidth": 3000000, "baseUrl": f"{origin}/video.m4s"},
                    {"height": 720, "codecid": 12, "bandwidth": 1500000, "baseUrl": f"{origin}/video.m4s"},
                ],
                "audio": [
                    {"bandwidth": 128000, "baseUrl": f"{origin}/audio.m4s"},
                ],
            }
        }

    monkeypatch.setattr(media, "_fetch_playurl", fake_playurl)

    # 1. DASH live fMP4 2D preview fallback when durl is absent
    prev = media.preview("https://www.bilibili.com/video/BV1GJ411x7h7")
    p_resp = prev["response"]
    try:
        raw = b"".join(p_resp.body)
        assert b"ftyp" in raw[:64]
        prev_file = tmp_path / "preview.mp4"
        prev_file.write_bytes(raw)
        media._verify(prev_file, expected_duration=4.0)
    finally:
        p_resp.close()

    # 2. Full DASH download + lossless mux
    progress_log: list[tuple[float, float]] = []
    full_out = tmp_path / "full.mp4"
    speed = media.download(
        "https://www.bilibili.com/video/BV1GJ411x7h7",
        full_out,
        progress=lambda frac, spd: progress_log.append((frac, spd)),
    )
    assert speed > 0
    assert progress_log[-1][0] == 1.0
    media._verify(full_out, expected_duration=4.0)

    # 3. Head-first 2s section slice via loopback Range proxy
    head_out = tmp_path / "head.mp4"
    media.download("https://www.bilibili.com/video/BV1GJ411x7h7", head_out, section=2.0)
    dur_out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(head_out)]
    )
    assert 1.8 <= float(dur_out) <= 2.5


def test_bilibili_download_falls_back_to_yt_dlp(tmp_path: Path, monkeypatch) -> None:
    media = BilibiliMedia("ffmpeg", "ffprobe")
    out = tmp_path / "fallback.mp4"

    def fail_playurl(*args, **kwargs):
        raise MediaRouteError("api down")

    def ok_yt_dlp(uri, output, page, section, cookie_args, progress, cancel):
        output.write_bytes(b"fallback_ok")
        return 2048.0

    monkeypatch.setattr(media, "_download_via_playurl", fail_playurl)
    monkeypatch.setattr(media, "_download_via_yt_dlp", ok_yt_dlp)

    speed = media.download("https://www.bilibili.com/video/BV1GJ411x7h7", out)
    assert speed == 2048.0
    assert out.read_bytes() == b"fallback_ok"


def test_dash_playurl_omits_try_look_when_logged_in_and_supplements_4k_sdr(monkeypatch) -> None:
    media = BilibiliMedia("ffmpeg", "ffprobe")
    monkeypatch.setattr(media, "_get_wbi_mixin_key", lambda cookies: "0123456789abcdef0123456789abcdef")

    seen_calls: list[tuple[str, dict[str, object], dict[str, str]]] = []

    def fake_get(url, params=None, headers=None, cookies=None, timeout=None):
        seen_calls.append((url, dict(params or {}), dict(cookies or {})))
        qn = int((params or {}).get("qn") or 0)
        resp = MagicMock()
        if not (cookies or {}).get("SESSDATA"):
            resp.json.return_value = {
                "code": 0,
                "data": {
                    "support_formats": [{"quality": 120}, {"quality": 80}, {"quality": 64}],
                    "dash": {
                        "video": [
                            {"id": 80, "width": 1920, "height": 1080, "codecid": 7, "codecs": "avc1.640028", "bandwidth": 3000000, "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/80.m4s"},
                        ],
                        "audio": [
                            {"id": 30280, "bandwidth": 128000, "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/a.m4s"},
                        ],
                    },
                },
            }
            return resp
        if qn == 120:
            resp.json.return_value = {
                "code": 0,
                "data": {
                    "support_formats": [{"quality": 126}, {"quality": 125}, {"quality": 120}, {"quality": 80}],
                    "dash": {
                        "video": [
                            {"id": 120, "width": 3840, "height": 2160, "codecid": 12, "codecs": "hev1.1.6.L150.90", "bandwidth": 16000000, "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/120.m4s"},
                        ],
                        "audio": [
                            {"id": 30280, "bandwidth": 128000, "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/a.m4s"},
                        ],
                    },
                },
            }
            return resp
        # Initial VIP response returns DV(126) + HDR(125) + 1080P(80), omitting 4K SDR(120) despite listing it in support_formats.
        resp.json.return_value = {
            "code": 0,
            "data": {
                "support_formats": [{"quality": 126}, {"quality": 125}, {"quality": 120}, {"quality": 80}],
                "dash": {
                    "video": [
                        {"id": 126, "width": 3840, "height": 2160, "codecid": 12, "codecs": "dvh1.05.06", "bandwidth": 22000000, "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/126.m4s"},
                        {"id": 125, "width": 3840, "height": 2160, "codecid": 12, "codecs": "hev1.2.4.L153.B0", "bandwidth": 20000000, "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/125.m4s"},
                        {"id": 80, "width": 1920, "height": 1080, "codecid": 7, "codecs": "avc1.640028", "bandwidth": 5000000, "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/80.m4s"},
                    ],
                    "audio": [
                        {"id": 30280, "bandwidth": 128000, "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/a.m4s"},
                    ],
                },
            },
        }
        return resp

    with patch("spatial_3d_server.bilibili_media.requests.get", side_effect=fake_get):
        # 1) Guest request retains try_look=1 and PiliPlus web params
        media._fetch_playurl("BV1GJ411x7h7", 1001, {"buvid3": "b3"}, dash=True)
        assert len(seen_calls) == 1
        _, guest_params, _ = seen_calls[0]
        assert str(guest_params.get("try_look")) == "1"
        assert str(guest_params.get("fnval")) == "4048"
        assert str(guest_params.get("fourk")) == "1"
        assert guest_params.get("gaia_source") == "pre-load"
        assert str(guest_params.get("web_location")) == "1315873"

        # 2) Logged-in VIP request MUST omit try_look and supplement missing qn=120 from support_formats
        seen_calls.clear()
        vip_data = media._fetch_playurl("BV1GJ411x7h7", 1001, {"SESSDATA": "vip_sess", "buvid3": "b3"}, dash=True)
        assert len(seen_calls) == 2
        for _, p, _ in seen_calls:
            assert "try_look" not in p
            assert str(p.get("fnval")) == "4048"
            assert str(p.get("fourk")) == "1"
        assert int(seen_calls[1][1].get("qn") or 0) == 120
        picked = media._pick_dash_entry(vip_data, max_height=2160)
        assert picked is not None
        assert picked[0]["id"] == 120
        assert picked[0]["baseUrl"].endswith("/120.m4s")


def test_collect_urls_demotes_pcdn_behind_mirror() -> None:
    urls = BilibiliMedia._collect_urls(
        {
            "baseUrl": "https://xy123x45x67x89xy.mcdn.bilivideo.cn/4k.m4s",
            "backupUrl": [
                "https://cn-gd-ct-01.szbdyd.com/4k.m4s",
                "https://upos-sz-mirrorcos.bilivideo.com/4k.m4s",
                "https://upos-hz-mirrorakam.akamaized.com/4k.m4s",
            ],
        }
    )
    assert urls[0] == "https://upos-sz-mirrorcos.bilivideo.com/4k.m4s"
    assert "https://upos-hz-mirrorakam.akamaized.com/4k.m4s" in urls
    assert urls[-2:] == [
        "https://xy123x45x67x89xy.mcdn.bilivideo.cn/4k.m4s",
        "https://cn-gd-ct-01.szbdyd.com/4k.m4s",
    ]


def test_supplement_triggers_when_only_support_formats_advertises_120_and_replaces_invalid_track() -> None:
    # 1) Logged-in response returning only 1080P(80) while support_formats advertises 120 must still supplement 120.
    data_only_80 = {
        "support_formats": [{"quality": 120}, {"quality": 80}],
        "dash": {
            "video": [
                {"id": 80, "height": 1080, "codecid": 7, "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/80.m4s"},
            ],
        },
    }
    assert BilibiliMedia._find_missing_4k_supplement_qns(data_only_80) == [120]

    # 2) An unplayable 120 track (empty URL) must NOT suppress supplementation and must be replaced on merge.
    data_invalid_120 = {
        "support_formats": [{"quality": 120}, {"quality": 80}],
        "dash": {
            "video": [
                {"id": 120, "height": 2160, "codecid": 12, "baseUrl": ""},
                {"id": 80, "height": 1080, "codecid": 7, "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/80.m4s"},
            ],
        },
    }
    assert BilibiliMedia._find_missing_4k_supplement_qns(data_invalid_120) == [120]
    BilibiliMedia._merge_dash_videos(
        data_invalid_120,
        {
            "dash": {
                "video": [
                    {"id": 120, "height": 2160, "codecid": 12, "codecs": "hev1.1.6.L150.90", "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/120.m4s"},
                ]
            }
        },
    )
    picked = BilibiliMedia._pick_dash_entry(data_invalid_120, max_height=2160)
    assert picked is not None and picked[0]["id"] == 120

    # 3) DV-only DASH response must return None instead of feeding Dolby Vision into SDR FFmpeg.
    dv_only = {
        "dash": {
            "video": [
                {"id": 126, "height": 2160, "codecid": 12, "codecs": "dvh1.05.06", "baseUrl": "https://upos-sz-mirrorcos.bilivideo.com/126.m4s"},
            ]
        }
    }
    assert BilibiliMedia._pick_dash_entry(dv_only, max_height=2160) is None
