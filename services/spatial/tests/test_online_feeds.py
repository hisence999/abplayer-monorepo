from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from spatial_3d_server.online_feeds import (
    CookieAuthManager,
    OnlineFeedService,
    classify_ingest_strategy,
    detect_native_3d,
    extract_clean_uri,
    is_direct_video_input,
)


class TestExtractCleanUri:
    def test_bilibili_share_text_with_chinese_title_and_b23(self) -> None:
        raw = "【4K 60FPS 空间计算景深演示】 https://b23.tv/abcdef 快来围观！"
        source, uri, page = extract_clean_uri(raw)
        assert source == "bilibili"
        assert uri == "https://b23.tv/abcdef"
        assert page == 1

    def test_bilibili_share_text_with_bv_and_page(self) -> None:
        raw = "【视频标题】 https://www.bilibili.com/video/BV1xx411c7mD/?p=2&vd_source=123456"
        source, uri, page = extract_clean_uri(raw)
        assert source == "bilibili"
        assert uri == "https://www.bilibili.com/video/BV1xx411c7mD?p=2"
        assert page == 2

    def test_bare_bilibili_bv_id(self) -> None:
        source, uri, page = extract_clean_uri("  BV1GJ411x7h7  ")
        assert source == "bilibili"
        assert uri == "https://www.bilibili.com/video/BV1GJ411x7h7"
        assert page == 1

    def test_bare_bilibili_bv_with_page_param(self) -> None:
        source, uri, page = extract_clean_uri("BV1xx411c7mD?p=5")
        assert source == "bilibili"
        assert uri == "https://www.bilibili.com/video/BV1xx411c7mD?p=5"
        assert page == 5

    def test_local_windows_path_and_file_uri(self) -> None:
        s1, u1, p1 = extract_clean_uri(r"H:\ExampleWorkspace\spatial-3d-server\samples\clip.mp4")
        assert s1 == "local"
        assert u1 == r"H:\ExampleWorkspace\spatial-3d-server\samples\clip.mp4"
        assert p1 == 1

        s2, u2, p2 = extract_clean_uri("file:///H:/ExampleWorkspace/spatial-3d-server/samples/clip.mp4")
        assert s2 == "local"
        assert u2 == r"H:\ExampleWorkspace\spatial-3d-server\samples\clip.mp4"
        assert p2 == 1

    def test_is_direct_video_input(self) -> None:
        assert is_direct_video_input("【标题】 https://b23.tv/abcdef") is True
        assert is_direct_video_input("BV1GJ411x7h7") is True
        assert is_direct_video_input("赛博朋克 4K 风景") is False


class TestClassifyIngestStrategy:
    def test_case2_full_fast_small_file_decent_net(self) -> None:
        # 30s video (~10 MB) on 2 MB/s network -> est_dl_sec = 5s <= 18s, net_rtf ~ 6.0 -> full_fast
        strategy = classify_ingest_strategy(
            net_speed_bps=2.0 * 1024 * 1024,
            estimated_bytes=10 * 1024 * 1024,
            duration_seconds=30.0,
        )
        assert strategy == "full_fast"

    def test_case1_head_first_large_file_fast_net(self) -> None:
        # 10 min video (600s, ~200 MB) on 2.5 MB/s network -> est_dl_sec = 80s > 18s, net_rtf = 7.5 >= 1.15 -> head_first
        strategy = classify_ingest_strategy(
            net_speed_bps=2.5 * 1024 * 1024,
            estimated_bytes=200 * 1024 * 1024,
            duration_seconds=600.0,
        )
        assert strategy == "head_first"

    def test_case3_weak_net_full_large_file_slow_net(self) -> None:
        # 10 min video (600s, ~200 MB) on 150 KB/s weak network -> est_dl_sec > 18s, net_rtf ~ 0.45 < 1.15 -> weak_net_full
        strategy = classify_ingest_strategy(
            net_speed_bps=150 * 1024,
            estimated_bytes=200 * 1024 * 1024,
            duration_seconds=600.0,
        )
        assert strategy == "weak_net_full"


class TestNative3dDetection:
    def test_detect_sbs_and_vr180(self) -> None:
        is_3d, mode = detect_native_3d("【VR180 / 左右3D】赛博朋克夜景 3D SBS")
        assert is_3d is True
        assert mode == "sbs"

        is_3d2, mode2 = detect_native_3d("Tokyo Walk Side by Side 3D")
        assert is_3d2 is True
        assert mode2 == "sbs"

    def test_detect_over_under_3d(self) -> None:
        is_3d, mode = detect_native_3d("IMAX 太空纪录片 上下3D Over-Under")
        assert is_3d is True
        assert mode == "ou"

    def test_standard_2d_video_defaults_to_sbs_target(self) -> None:
        is_3d, mode = detect_native_3d("【4K 60FPS】普通2D风景大片")
        assert is_3d is False
        assert mode == "sbs"


class TestCookieAuthManager:
    def test_initial_guest_status_and_import_cookies(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(cache_dir=tmp_path)
        st0 = auth.get_status()
        assert st0["bilibili"]["logged_in"] is False
        assert "youtube" not in st0

        netscape_bili = (
            "# Netscape HTTP Cookie File\n"
            ".bilibili.com\tTRUE\t/\tFALSE\t1893456000\tSESSDATA\tsecret_sess_123\n"
            ".bilibili.com\tTRUE\t/\tFALSE\t1893456000\tDedeUserID\t9527001\n"
            ".bilibili.com\tTRUE\t/\tFALSE\t1893456000\tbili_jct\tcsrf_token_abc\n"
        )
        st1 = auth.import_cookies_txt("bilibili", netscape_bili, verify_online=False)
        assert st1["bilibili"]["logged_in"] is True
        assert st1["bilibili"]["mode"] == "imported"
        assert st1["bilibili"]["username"] == "9527001"

        req_cookies = auth.get_requests_cookies("bilibili")
        assert req_cookies["SESSDATA"] == "secret_sess_123"
        yt_dlp_args = auth.get_yt_dlp_cookie_args("bilibili")
        assert len(yt_dlp_args) == 2
        assert yt_dlp_args[0] == "--cookies"
        assert Path(yt_dlp_args[1]).exists()

        # Reload from persisted disk cache
        auth2 = CookieAuthManager(cache_dir=tmp_path)
        assert auth2.get_status()["bilibili"]["logged_in"] is True
        assert auth2.get_requests_cookies("bilibili")["SESSDATA"] == "secret_sess_123"

        # YouTube cookie import is rejected after YT removal
        with pytest.raises(ValueError):
            auth2.import_cookies_txt("youtube", ".youtube.com\tTRUE\t/\tTRUE\t1893456000\tSID\tx\n", verify_online=False)

    def test_bilibili_qr_start_and_poll(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(cache_dir=tmp_path)

        with patch("spatial_3d_server.online_feeds.requests.get") as mock_get:
            mock_resp = MagicMock()
            mock_resp.json.return_value = {
                "code": 0,
                "data": {
                    "url": "https://passport.bilibili.com/h5-app/passport/login/scan?navhide=1",
                    "qrcode_key": "qr_key_888",
                },
            }
            mock_get.return_value = mock_resp
            qr = auth.start_bilibili_qr()
            assert qr["qrcode_key"] == "qr_key_888"
            assert "passport.bilibili.com" in qr["url"]

        with patch("spatial_3d_server.online_feeds.requests.Session") as mock_sess_cls, patch.object(
            auth, "_verify_bilibili_username", return_value="空间极客"
        ):
            mock_sess = MagicMock()
            mock_sess.cookies.get_dict.return_value = {}
            poll_resp = MagicMock()
            poll_resp.cookies.get_dict.return_value = {}
            poll_resp.json.return_value = {
                "code": 0,
                "data": {
                    "code": 0,
                    "url": "https://passport.biligame.com/crossDomain?DedeUserID=8888&SESSDATA=qr_sess_val&bili_jct=qr_csrf",
                    "message": "",
                },
            }
            mock_sess.get.return_value = poll_resp
            mock_sess_cls.return_value = mock_sess

            res = auth.poll_bilibili_qr("qr_key_888")
            assert res["status"] == "confirmed"
            assert res["logged_in"] is True
            assert res["username"] == "空间极客"
            assert auth.get_requests_cookies("bilibili")["SESSDATA"] == "qr_sess_val"


class TestOnlineFeedService:
    def test_focused_long_title_downloads_full_after_head(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(cache_dir=tmp_path)
        svc = OnlineFeedService(auth=auth, cache_dir=tmp_path)
        requested = []
        def download(**kwargs):
            requested.append(kwargs["section_seconds"])
            kwargs["output_path"].write_bytes(b"fake media")
            return True, 1024.0
        meta = {"source": "bilibili", "canonical_uri": "https://www.bilibili.com/video/BV1GJ411x7h7",
                "title": "long", "creator": "", "cover_url": "", "is_native_3d": False}
        with patch.object(svc, "quick_probe_metadata", return_value=meta), patch.object(svc, "_run_yt_dlp_download", side_effect=download):
            result = svc.download_media_adaptive("bilibili", meta["canonical_uri"], tmp_path, duration_seconds=3600,
                                                 force_strategy="head_first", head_only=False)
        assert requested == [24.0, None]
        assert result.full_path == tmp_path / "source_full.mp4"

    def test_fetch_feed_formatting_and_direct_url_query(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(cache_dir=tmp_path)
        svc = OnlineFeedService(auth=auth, cache_dir=tmp_path)

        def get_feed(url, **kwargs):
            if not url.endswith("/popular"):
                raise OSError("recommendation service offline")
            resp = MagicMock()
            resp.json.return_value = {"data": {"list": [{"bvid": "BV1xx411c7mD", "title": "VR180 SBS",
                                                         "pic": "https://i0.hdslb.com/cover.jpg"}]}}
            return resp

        with patch("spatial_3d_server.online_feeds.requests.get", side_effect=get_feed):
            feed = svc.fetch_feed(source="bilibili", category="recommend")
            assert feed["source"] == "bilibili"
            assert feed["category"] == "recommend"
            assert len(feed["items"]) == 1
            first = feed["items"][0]
            required_keys = {
                "id",
                "source",
                "uri",
                "title",
                "creator",
                "avatar_url",
                "cover_url",
                "duration_seconds",
                "views_text",
                "is_native_3d",
                "suggested_stereo_mode",
            }
            assert required_keys.issubset(first.keys())
            assert first["cover_url"].startswith("/api/spatial/proxy/image?")
            assert any(item["is_native_3d"] is True for item in feed["items"])

            # Direct share-text pasted into search query resolves as a 1-item feed list
            direct_feed = svc.fetch_feed(
                source="bilibili",
                category="recommend",
                query="【测试直链视频】 https://www.bilibili.com/video/BV1xx411c7mD/?p=2",
            )
            assert len(direct_feed["items"]) == 1
            assert direct_feed["items"][0]["uri"] == "https://www.bilibili.com/video/BV1xx411c7mD?p=2"

    @pytest.mark.parametrize(("category", "query"), [
        ("recommend", "absent title"), ("favorite", ""), ("dynamic", ""), ("partition", ""), ("short", ""),
    ])
    def test_empty_feed_keeps_its_category(self, tmp_path, category, query):
        auth = CookieAuthManager(tmp_path)
        svc = OnlineFeedService(auth, tmp_path)
        empty = MagicMock()
        empty.json.return_value = {"data": {}}
        with patch.object(svc, "_get_bilibili_cookies", return_value={"SESSDATA": "test"}), \
             patch("spatial_3d_server.online_feeds.requests.get", return_value=empty) as get:
            page = svc.fetch_feed("bilibili", category, query)
        assert page["items"] == [] and page["has_more"] is False and page["next_cursor"] == ""
        assert all(not call.args[0].endswith("/popular") for call in get.call_args_list)

    def test_proxy_image_fallback_and_caching(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(cache_dir=tmp_path)
        svc = OnlineFeedService(auth=auth, cache_dir=tmp_path)

        with patch("spatial_3d_server.online_feeds.bili_http.get", side_effect=OSError("network error")):
            img_bytes, content_type = svc.proxy_image(
                "https://i0.hdslb.com/bfs/archive/nonexistent.jpg",
                source="bilibili",
            )
            assert content_type == "image/jpeg"
            assert len(img_bytes) > 512
            assert img_bytes[:2] == b"\xff\xd8"  # Valid JPEG header

            # Fallback placeholder must NOT poison disk cache under img_proxy
            cached_files = list((tmp_path / "img_proxy").glob("*.jpg"))
            assert len(cached_files) == 0
            img_bytes2, content_type2 = svc.proxy_image(
                "https://i0.hdslb.com/bfs/archive/nonexistent.jpg",
                source="bilibili",
            )
            assert img_bytes2 == img_bytes
            assert content_type2 == "image/jpeg"

        # Subsequent recovery from upstream writes valid JPEG to disk cache
        ok_resp = MagicMock()
        ok_resp.status_code = 200
        ok_resp.headers = {"Content-Type": "image/jpeg"}
        ok_resp.content = img_bytes
        with patch("spatial_3d_server.online_feeds.bili_http.get", return_value=ok_resp):
            recovered, recovered_ct = svc.proxy_image(
                "https://i0.hdslb.com/bfs/archive/nonexistent.jpg",
                source="bilibili",
            )
            assert recovered == img_bytes
            assert recovered_ct == "image/jpeg"
            assert len(list((tmp_path / "img_proxy").glob("*.jpg"))) == 1

    def test_download_media_adaptive_head_first_and_weak_net(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(cache_dir=tmp_path)
        svc = OnlineFeedService(auth=auth, cache_dir=tmp_path)

        progress_events: list[tuple[str, float, float, str]] = []
        head_ready_paths: list[Path] = []

        def fake_yt_dlp(
            *,
            source: str,
            canonical_uri: str,
            output_path: Path,
            page: int = 1,
            section_seconds: float | None = None,
            stage: str = "downloading",
            ingest_mode: str = "full_fast",
            progress_cb=None,
            cancel_event=None,
        ):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(b"fake_mp4_data_" * 200)
            if progress_cb:
                progress_cb(stage, 0.5, 3.0 * 1024 * 1024, ingest_mode)
            return True, 3.0 * 1024 * 1024

        with patch.object(
            svc,
            "quick_probe_metadata",
            return_value={
                "source": "bilibili",
                "canonical_uri": "https://www.bilibili.com/video/BV1GJ411x7h7",
                "title": "测试自适应下载视频",
                "creator": "测试UP",
                "cover_url": "/api/spatial/proxy/image?source=bilibili&url=test",
                "raw_cover_url": "",
                "duration_seconds": 600.0,
                "estimated_bytes": 200 * 1024 * 1024,
                "is_native_3d": False,
                "suggested_stereo_mode": "sbs",
                "page": 1,
                "bvid": "BV1GJ411x7h7",
                "cid": 123,
            },
        ), patch.object(svc, "_run_yt_dlp_download", side_effect=fake_yt_dlp):
            res = svc.download_media_adaptive(
                source="bilibili",
                uri="BV1GJ411x7h7",
                work_dir=tmp_path / "job_head_first",
                duration_seconds=600.0,
                estimated_bytes=200 * 1024 * 1024,
                net_speed_bps=3.0 * 1024 * 1024,
                on_progress=lambda st, pr, sp, mode: progress_events.append((st, pr, sp, mode)),
                on_head_ready=lambda hp: head_ready_paths.append(hp),
            )
            assert isinstance(res, dict)
            assert res["ingest_mode"] == "head_first"
            assert res.ingest_mode == "head_first"
            assert res["head_path"] == (tmp_path / "job_head_first" / "head_24s.mp4")
            assert res["local_path"] == (tmp_path / "job_head_first" / "source_full.mp4")
            assert len(head_ready_paths) == 1
            assert head_ready_paths[0].name == "head_24s.mp4"
            assert any(ev[3] == "head_first" for ev in progress_events)

            # Weak network case -> weak_net_full & stage=weak_net_caching
            weak_events: list[tuple[str, float, float, str]] = []
            res_weak = svc.download_media_adaptive(
                source="bilibili",
                uri="BV1GJ411x7h7",
                work_dir=tmp_path / "job_weak_net",
                duration_seconds=600.0,
                estimated_bytes=200 * 1024 * 1024,
                net_speed_bps=120 * 1024,  # 120 KB/s weak network
                on_progress=lambda st, pr, sp, mode: weak_events.append((st, pr, sp, mode)),
            )
            assert res_weak["ingest_mode"] == "weak_net_full"
            assert res_weak["stage"] == "weak_net_caching"

            # Focused interactive playback (allow_head_first=False) skips throwaway head_24s clip -> full_fast
            focused_heads: list[Path] = []
            res_focused = svc.download_media_adaptive(
                source="bilibili",
                uri="BV1GJ411x7h7",
                work_dir=tmp_path / "job_focused_full",
                duration_seconds=600.0,
                estimated_bytes=200 * 1024 * 1024,
                net_speed_bps=3.0 * 1024 * 1024,
                allow_head_first=False,
                on_head_ready=lambda hp: focused_heads.append(hp),
            )
            assert res_focused["ingest_mode"] == "full_fast"
            assert res_focused["head_path"] is None
            assert res_focused["local_path"] == (tmp_path / "job_focused_full" / "source_full.mp4")
            assert focused_heads == []
            assert any(ev[0] == "weak_net_caching" for ev in weak_events)

    def test_bilibili_import_verifies_nickname_and_wbi_upgrades_uid(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(cache_dir=tmp_path)
        raw_bili = "SESSDATA=secret_sess_123; DedeUserID=9527001; bili_jct=csrf_abc"

        with patch.object(auth, "_verify_bilibili_username", return_value="SpatialBiliUser"):
            st = auth.import_cookies_txt("bilibili", raw_bili, verify_online=True)
            assert st["bilibili"]["username"] == "SpatialBiliUser"

        # Offline import falls back to UID, then WBI nav call upgrades numeric UID to real nickname
        st_uid = auth.import_cookies_txt("bilibili", raw_bili, verify_online=False)
        assert st_uid["bilibili"]["username"] == "9527001"

        svc = OnlineFeedService(auth=auth, cache_dir=tmp_path)
        nav_resp = MagicMock()
        nav_resp.json.return_value = {
            "code": 0,
            "data": {
                "isLogin": True,
                "uname": "SpatialBiliUser",
                "wbi_img": {
                    "img_url": "https://i0.hdslb.com/bfs/wbi/7cd084941338484aae1ad9425b84077c.png",
                    "sub_url": "https://i0.hdslb.com/bfs/wbi/4932caff0ff746eab6f01bf08b70ac45.png",
                },
            },
        }
        with patch("spatial_3d_server.online_feeds.requests.get", return_value=nav_resp):
            key = svc._get_wbi_mixin_key(auth.get_requests_cookies("bilibili"))
            assert key and len(key) == 32
        assert auth.get_status()["bilibili"]["username"] == "SpatialBiliUser"

    def test_bilibili_search_uses_wbi_endpoint_with_legacy_fallback(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(cache_dir=tmp_path)
        svc = OnlineFeedService(auth=auth, cache_dir=tmp_path)
        svc._buvid_cookies = {"buvid3": "TEST_BUVID3"}
        svc._wbi_keys = ("7cd084941338484aae1ad9425b84077c", "4932caff0ff746eab6f01bf08b70ac45", 9e12)

        calls: list[tuple[str, dict]] = []

        def fake_get(url: str, params=None, **kwargs):
            calls.append((url, dict(params or {})))
            resp = MagicMock()
            resp.json.return_value = {
                "code": 0,
                "data": {
                    "result": [
                        {
                            "bvid": "BV1GJ411x7h7",
                            "title": "VR <em>测试</em>",
                            "author": "测试UP",
                            "pic": "//i0.hdslb.com/bfs/archive/test.jpg",
                            "duration": "3:20",
                            "play": 12000,
                        }
                    ]
                },
            }
            return resp

        with patch("spatial_3d_server.online_feeds.requests.get", side_effect=fake_get):
            items, _ = svc._fetch_bilibili_feed("recommend", "VR", 1, "")
            assert len(items) == 1
            assert calls[0][0] == "https://api.bilibili.com/x/web-interface/wbi/search/type"
            assert "w_rid" in calls[0][1] and "wts" in calls[0][1]

        # When WBI key fetch fails, fall back cleanly to legacy search endpoint
        calls.clear()
        svc._wbi_keys = None
        with patch.object(svc, "_get_wbi_mixin_key", return_value=None), patch(
            "spatial_3d_server.online_feeds.requests.get", side_effect=fake_get
        ):
            items2, _ = svc._fetch_bilibili_feed("recommend", "VR", 1, "")
            assert len(items2) == 1
            assert calls[0][0] == "https://api.bilibili.com/x/web-interface/search/type"
            assert "w_rid" not in calls[0][1]

    def test_bilibili_cookie_self_heal_and_runtime_copy(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(tmp_path)
        raw = (
            "# Netscape HTTP Cookie File\n"
            ".bilibili.com\tTRUE\t/\tTRUE\t1893456000\tSESSDATA\tsess_val\n"
            ".bilibili.com\tTRUE\t/\tTRUE\t1893456000\tbili_jct\tjct_val\n"
            ".bilibili.com\tTRUE\t/\tTRUE\t1893456000\tDedeUserID\t123456\n"
        )
        auth.import_cookies_txt("bilibili", raw, verify_online=False)

        # Simulate yt-dlp CLI truncating canonical cookies_bilibili.txt on disk
        auth.cookie_files["bilibili"].write_text(
            "# Netscape HTTP Cookie File\n.bilibili.com\tTRUE\t/\tTRUE\t1893456000\tDedeUserID\t123456\n",
            encoding="utf-8",
        )
        healed = auth.get_netscape_text("bilibili")
        assert "SESSDATA" in healed and "bili_jct" in healed and "DedeUserID" in healed

        # CLI args must point to isolated runtime copy, not canonical file
        args = auth.get_yt_dlp_cookie_args("bilibili")
        assert len(args) == 2 and args[0] == "--cookies"
        assert args[1].endswith("cookies_bilibili.run.txt")
        assert "SESSDATA" in Path(args[1]).read_text(encoding="utf-8")

    def test_bilibili_partition_and_short_feeds(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(tmp_path)
        svc = OnlineFeedService(auth, tmp_path)

        def fake_get(url: str, params=None, headers=None, cookies=None, timeout=None, **kwargs):
            resp = MagicMock()
            resp.status_code = 200
            if "ranking/v2" in url:
                resp.json.return_value = {
                    "code": 0,
                    "data": {
                        "list": [
                            {
                                "bvid": "BV1short12345",
                                "title": "短舞片段",
                                "owner": {"name": "舞见", "face": "https://i0.hdslb.com/a.jpg"},
                                "pic": "https://i0.hdslb.com/c1.jpg",
                                "duration": 65,
                                "stat": {"view": 12000},
                            },
                            {
                                "bvid": "BV1long123456",
                                "title": "超长纪录片",
                                "owner": {"name": "纪录UP", "face": "https://i0.hdslb.com/b.jpg"},
                                "pic": "https://i0.hdslb.com/c2.jpg",
                                "duration": 1800,
                                "stat": {"view": 99000},
                            },
                        ]
                    },
                }
            else:
                resp.json.return_value = {"code": 0, "data": {"archives": []}}
            return resp

        with patch("spatial_3d_server.online_feeds.requests.get", side_effect=fake_get):
            part = svc.fetch_feed(source="bilibili", category="partition", rid="129")
            assert part["rid"] == "129"
            assert len(part["items"]) == 2

            short = svc.fetch_feed(source="bilibili", category="short")
            assert len(short["items"]) == 1
            assert short["items"][0]["uri"].endswith("BV1short12345")
            assert short["items"][0]["duration_seconds"] <= 180.0

        with pytest.raises(ValueError):
            svc.fetch_feed(source="youtube", category="short")

    def test_bilibili_qr_and_import_preserve_escaped_sessdata_commas(self, tmp_path: Path) -> None:
        auth = CookieAuthManager(cache_dir=tmp_path)
        netscape_in = "#HttpOnly_.bilibili.com\tTRUE\t/\tTRUE\t1999999999\tSESSDATA\tabc,def,ghi\n.bilibili.com\tTRUE\t/\tTRUE\t1999999999\tDedeUserID\t9527001\n.bilibili.com\tTRUE\t/\tTRUE\t1999999999\tbili_jct\tcsrf1\n"
        auth.import_cookies_txt("bilibili", netscape_in, verify_online=False)
        assert auth.get_requests_cookies("bilibili")["SESSDATA"] == "abc%2Cdef%2Cghi"
        exported = auth.get_netscape_text("bilibili")
        assert "#HttpOnly_.bilibili.com\tTRUE\t/\tTRUE\t1999999999\tSESSDATA\tabc%2Cdef%2Cghi" in exported

        # Simulate cold reload from persisted files containing legacy raw comma in SESSDATA
        (tmp_path / "cookies_bilibili.txt").write_text(netscape_in, encoding="utf-8")
        reloaded = CookieAuthManager(cache_dir=tmp_path)
        assert reloaded.get_requests_cookies("bilibili")["SESSDATA"] == "abc%2Cdef%2Cghi"
        assert "SESSDATA\tabc%2Cdef%2Cghi" in reloaded.get_netscape_text("bilibili")

        auth._qr_key = "qr-key-test"
        fake_resp = MagicMock()
        fake_resp.json.return_value = {
            "code": 0,
            "data": {
                "code": 0,
                "url": "https://passport.biligame.com/x/passport-login/web/crossDomain?SESSDATA=qr%2Cval%2C1&DedeUserID=9527001&bili_jct=csrf2",
            },
        }
        fake_resp.cookies.get_dict.return_value = {}
        fake_session = MagicMock()
        fake_session.get.return_value = fake_resp
        fake_session.cookies.get_dict.return_value = {}
        with patch("spatial_3d_server.online_feeds.requests.Session", return_value=fake_session), \
                patch.object(auth, "_verify_bilibili_username", return_value="QrUser"):
            res = auth.poll_bilibili_qr("qr-key-test")
            assert res["status"] == "confirmed"
            assert auth.get_requests_cookies("bilibili")["SESSDATA"] == "qr%2Cval%2C1"
