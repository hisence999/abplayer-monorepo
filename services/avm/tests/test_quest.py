"""Run: python -m unittest discover -s tests -v (only synthetic temp media)."""
import io
import subprocess
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image
from app import config, db as database, quest, remux, store
from app.main import app


class QuestPlaybackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.patches = [patch.object(database, "DB_PATH", self.root / "library.db"),
                        patch.object(database, "_INITIALIZED", False),
                        patch.object(config, "DATA_DIR", self.root),
                        patch("app.quest.ensure_access_token", return_value="test-secret"),
                        patch("app.main.ensure_access_token", side_effect=lambda: self.auth["X-Access-Token"])]
        for p in self.patches:
            p.start()
        database.init_db()
        self.raw = bytes(range(256)) * 64
        with database.db() as conn:
            conn.execute("INSERT INTO movies(id,key,title) VALUES(1,'demo','Demo'),(2,'other','Other')")
            for fid, mid, filename in [(1, 1, "demo.mp4"), (2, 1, "part2.mkv"), (3, 2, "other.mp4")]:
                p = self.root / filename
                p.write_bytes(self.raw + bytes([fid]))
                conn.execute("INSERT INTO movie_files(id,movie_id,path,filename) VALUES(?,?,?,?)", (fid, mid, str(p), filename))
        self.auth = {"X-Access-Token": "test-secret"}
        self.client = TestClient(app, client=("192.0.2.10", 1234), headers=self.auth)

    def tearDown(self):
        self.client.close()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def create(self, **body):
        r = self.client.post("/api/quest/playback/1", json=body, headers=self.auth)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    @patch("app.main.STAGING", True)
    @patch("app.api.STAGING", True)
    def test_staging_allows_playback_but_no_media_or_configuration_changes(self):
        with database.db() as conn:
            store.set_previews(conn, 1, ["preview/1/01.jpg"], "high")
        with patch("app.api._gen_previews_sync") as regenerate:
            self.client.get("/api/movies/1/previews", headers=self.auth).raise_for_status()
            for method, path in [("DELETE", "/api/movies/1"), ("POST", "/api/subtitles/align"),
                                 ("POST", "/api/scan"), ("PUT", "/api/config"),
                                 ("GET", "/api/movies/1/previews?generate=true"),
                                 ("POST", "/api/quest/playback/1/remove")]:
                self.assertEqual(self.client.request(method, path, headers=self.auth).status_code, 403, path)
            regenerate.assert_not_called()
        ticket = self.create(file_id=1)
        self.assertEqual(self.client.get(ticket["media_path"]).content, self.raw + b"\x01")
        self.client.post(ticket["state_path"], json={"file_id": 1, "position": 2, "duration": 10,
                                                      "watched_sec": 2}).raise_for_status()
        with database.db() as conn:
            self.assertEqual(store.get_previews_meta(conn, 1)[1], "high")
            self.assertEqual(store.movie_progress(conn, 1)["position"], 2)

    def set_files(self, *names, absent=()):
        with database.db() as conn:
            conn.execute("DELETE FROM movie_files WHERE movie_id=1")
            for fid, name in enumerate(names, start=10):
                path = self.root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                if fid not in absent:
                    path.write_bytes(self.raw + bytes([fid]))
                conn.execute("INSERT INTO movie_files(id,movie_id,path,filename,size) VALUES(?,1,?,?,?)",
                             (fid, str(path), path.name, len(self.raw) + 1))

    @patch("app.main.STAGING", True)
    def test_scrub_uses_ticket_part_and_time_without_writing_previews(self):
        self.set_files("demo-CD1.mp4", "demo-CD2.mp4")
        for part, color in enumerate(("red", "blue"), 1):
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                            f"color={color}:s=160x90:d=1", "-f", "lavfi", "-i", "color=lime:s=160x90:d=1",
                            "-filter_complex", "concat=n=2:v=1:a=0", str(self.root / f"demo-CD{part}.mp4")], check=True)
        playback = self.create(file_id=11)
        self.assertTrue(playback["scrub_preview"])
        first, second = [p["media_path"] + "/preview.jpg" for p in playback["files"]]
        before = set(self.root.iterdir())
        for route, ms, channel in [(first, 200, 0), (second, 200, 2), (second, 1400, 1)]:
            resp = self.client.get(route, params={"ms": ms})
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp.headers["content-type"], "image/jpeg")
            self.assertIn("no-store", resp.headers["cache-control"])
            img = Image.open(io.BytesIO(resp.content))
            self.assertEqual(img.size, (320, 180))
            self.assertGreater(img.getpixel((160, 90))[channel], 220)
        self.assertEqual(set(self.root.iterdir()), before)
        self.assertEqual(self.client.get(first + "?ms=-1").status_code, 422)
        self.assertEqual(self.client.get(second + "?ms=8000").status_code, 404)
        self.assertEqual(self.client.get(first + "?ms=0", headers={"X-Access-Token": "wrong"}).status_code, 401)
        self.assertEqual(self.client.get(first.replace("/preview", "x/preview") + "?ms=0").status_code, 401)
        with patch.object(quest, "_preview_slots") as slots:
            slots.acquire.return_value = False
            self.assertEqual(self.client.get(first + "?ms=0").status_code, 429)
        with database.db() as conn:
            conn.execute("UPDATE movie_files SET missing=1 WHERE id=11")
        self.assertEqual(self.client.get(second + "?ms=0").status_code, 404)

    def test_mixed_versions_have_separate_playlists_and_file_scoped_progress(self):
        self.set_files("ABC-123-CD2-1080p.mp4", "ABC-123-CD1-1080p.mp4", "ABC-123-4K.mp4",
                       "ABC-123-CD1-4K.mp4", "ABC-123-CD2-4K.mp4", "copy/ABC-123-CD1-4K.mp4")
        d = self.create(file_id=10)
        self.assertEqual(d["library_id"], database.library_id())
        self.assertEqual(d["start_index"], 1)
        self.assertEqual(d["media_path"], d["files"][1]["media_path"])
        self.assertEqual([f["file_id"] for f in d["files"]], [11, 10])
        for i, file in enumerate(d["files"], 1):
            self.assertEqual((file["part_number"], file["resolution"], file["size"]),
                             (i, "1080p", len(self.raw) + 1))
            self.assertEqual(self.client.get(file["media_path"]).content[-1], file["file_id"])
        single = self.create(file_id=12)
        self.assertEqual((len(single["files"]), single["start_index"], single["files"][0]["resolution"]),
                         (1, 0, "2160p"))
        other = self.create(file_id=14)
        self.assertEqual([f["file_id"] for f in other["files"]], [13, 14])
        self.assertEqual(len({d["version_key"], other["version_key"], single["version_key"]}), 3)
        state = {"position": 100, "duration": 100, "watched_sec": 15, "finished": True, "is_last_part": True}
        for invalid in ({}, {"file_id": 12}, {"file_id": 3}, {"file_id": True}):
            self.assertEqual(self.client.post(d["state_path"], json={**state, **invalid}).status_code, 422)
        self.client.post(d["state_path"], json={**state, "file_id": 11}).raise_for_status()
        with database.db() as conn:
            self.assertEqual(store.movie_progress(conn, 1)["finished"], 0)
        self.client.post(d["state_path"], json={**state, "file_id": 10, "position": 23,
                                               "finished": False, "watched_sec": 20}).raise_for_status()
        resume = self.create()
        self.assertEqual((resume["file_id"], resume["start_index"], resume["position"]), (10, 1, 23))
        self.assertEqual(self.create(file_id=14)["position"], 0)
        detail = self.client.get("/api/movies/1", headers=self.auth).json()
        self.assertEqual(detail["file_id"], 10)
        self.assertEqual(detail["library_id"], d["library_id"])
        self.assertEqual({f["id"] for f in detail["files"] if f["version_key"] == d["version_key"]}, {10, 11})
        self.client.post(d["state_path"], json={**state, "file_id": 10, "watched_sec": 50, "ended": True}).raise_for_status()
        with database.db() as conn:
            self.assertEqual(store.movie_progress(conn, 1)["finished"], 1)
            self.assertEqual(database.scalar(conn, "SELECT finished FROM watch_sessions WHERE id=?", (d["session_id"],)), 1)
        with patch.object(database, "_LIBRARY_ID", "another-library"):
            self.assertEqual(self.client.get(d["media_path"]).status_code, 401)

    def test_incomplete_versions_report_missing_numbers_without_creating_session(self):
        self.set_files("ABC-123-CD1.mp4", "ABC-123-CD3.mp4", "ABC-123-4k.mp4", "other-1of3.mp4",
                       "MDVR-027_A.mp4", "MDVR-027_B.mp4", "MDVR-027_C.mp4", "M-555-CD2.mp4", absent={16})
        with database.db() as conn:
            conn.execute("UPDATE movie_files SET missing=1 WHERE id=15")
        for file_id, missing in ((10, "2"), (11, "2"), (13, "2, 3"), (14, "2, 3"), (15, "2, 3"), (17, "1")):
            r = self.client.post("/api/quest/playback/1", headers=self.auth, json={"file_id": file_id})
            self.assertEqual(r.status_code, 409, r.text)
            self.assertTrue(r.json()["detail"].endswith(missing), r.text)
        with database.db() as conn:
            self.assertEqual(database.scalar(conn, "SELECT count(*) FROM watch_sessions"), 0)
        self.assertEqual(self.create()["file_id"], 12)

    def test_volume_parser_retains_vr_edition_and_non_vr_subtitle_marker(self):
        self.set_files("SAVR-300a-4k60fps.mp4", "SAVR-300b-4k60fps.mp4", "SAVR-300c-4k60fps.mp4",
                       "SAVR-300a-8k.mp4", "SAVR-300b-8k.mp4", "ABC-123-C.mp4", "ABC-123.mp4",
                       "kavr00358vrv18khia1.mp4", "kavr00358vrv18khia2.mp4")
        for fid, ids in ((12, [10, 11, 12]), (14, [13, 14]), (15, [15]), (16, [16]), (18, [17, 18])):
            self.assertEqual([f["file_id"] for f in self.create(file_id=fid)["files"]], ids)
        self.assertEqual(self.create(file_id=10)["files"][0]["resolution"], "2160p")

    def test_repeated_part_numbers_are_partitioned_by_container_and_edition(self):
        self.set_files("ABC-123-CD1-C.mp4", "ABC-123-CD2-C.mp4", "ABC-123-CD1-C.mkv", "ABC-123-CD2-C.mkv",
                       "ABC-123-CD1.mp4", "ABC-123-CD2.mp4")
        for fid, ids in ((11, [10, 11]), (13, [12, 13]), (15, [14, 15])):
            self.assertEqual([f["file_id"] for f in self.create(file_id=fid)["files"]], ids)

    def test_web_progress_requires_identity_and_stream_cannot_switch_behind_it(self):
        self.set_files("ABC-123-CD1.mp4", "ABC-123-CD2.mp4")
        url = "/api/movies/1/progress"
        def save(**data):
            return self.client.put(url, json={"duration": 3600, **data}, headers=self.auth)
        self.assertEqual(save(position=20).status_code, 409)
        self.assertEqual(save(file_id=3, position=20).status_code, 404)
        self.assertFalse(save(file_id=10, position=3599).json()["finished"])
        save(file_id=11, position=1500).raise_for_status()
        self.assertEqual(save(position=300).status_code, 409)
        self.assertEqual(self.client.get("/api/movies/1/playback-file", headers=self.auth).json(),
                         {"file_id": 11, "position": 1500})
        with patch.object(remux, "REMUX_DIR", self.root):
            remux.remuxed_path(10).write_bytes(b"remux of part one")
            self.assertEqual(self.client.get("/api/stream/1?file_id=10", headers=self.auth).content, b"remux of part one")
            self.assertEqual(self.client.get("/api/stream/1?file_id=11", headers=self.auth).content[-1], 11)
            self.assertEqual(self.client.get("/api/stream/1?file_id=3", headers=self.auth).status_code, 404)
        with database.db() as conn:
            conn.execute("DELETE FROM movie_files WHERE id=11")
        self.assertEqual(save(position=300).status_code, 409)
        with database.db() as conn:
            p = store.movie_progress(conn, 1)
            self.assertEqual((p["file_id"], p["position"]), (11, 1500))
        self.assertEqual(self.client.put("/api/movies/2/progress", json={"position": 20},
                                         headers=self.auth).json()["file_id"], 3)

    def test_similar_scores_compact_list_and_sql_budget_for_single_file(self):
        self.set_files("ABC-123.mp4")
        with database.db() as conn:
            conn.execute("INSERT INTO series(id,name) VALUES(1,'family')")
            conn.execute("UPDATE movies SET code='abc-123',has_code=1,series_id=1,director='D' WHERE id=1")
            conn.execute("INSERT INTO movies(id,key,code,has_code,series_id,director) VALUES"
                         "(3,'genre','',0,NULL,''),(4,'family','ABC-444',1,1,''),"
                         "(5,'dir','',0,NULL,'D'),(6,'unrelated','',0,NULL,'')")
            store.set_relations(conn, 1, "actress", ["B", "A"])
            store.set_relations(conn, 2, "actress", ["A"])
            store.set_relations(conn, 1, "genre", ["genre"])
            store.set_relations(conn, 3, "genre", ["genre"])
            store.set_relations(conn, 1, "tag", ["a||b"])
            conn.execute("INSERT INTO movie_subtitles(movie_id,file_path,filename) VALUES(1,?,?)",
                         (str(self.root / "abc.srt"), "abc.srt"))
            store.set_previews(conn, 1, ["first.jpg"])
            store.set_watch_progress(conn, 1, 50, 100, file_id=10, finished=False)
        traced = []
        connect = database.connect
        def traced_connection():
            conn = connect()
            conn.set_trace_callback(traced.append)
            return conn
        with patch.object(database, "connect", traced_connection), patch("app.api.load_config", return_value={}):
            detail = self.client.get("/api/movies/1", headers=self.auth).json()
            previews = self.client.get("/api/movies/1/previews", headers=self.auth).json()
            similar = self.client.get("/api/movies/1/similar", headers=self.auth).json()
            playback = self.create()
            self.assertEqual(self.client.get(playback["media_path"], headers={"Range": "bytes=0-3"}).content, self.raw[:4])
        # Count every SQL statement after connection setup, including BEGIN/COMMIT.
        self.assertLessEqual(len(traced), 12, traced)
        self.assertEqual(sum("SELECT m.*, st.name" in sql for sql in traced), 1)
        self.assertEqual(detail["actresses"], ["A", "B"])
        self.assertEqual(detail["tags"], ["a||b"])
        self.assertEqual(detail["subtitles"][0]["filename"], "abc.srt")
        self.assertEqual(previews["paths"], ["first.jpg"])
        self.assertEqual([row["id"] for row in similar["items"]], [2, 3, 4, 5])
        self.assertEqual(playback["position"], 50)
        url = "/api/movies?actress=A&sort=added_asc"
        full = self.client.get(url, headers=self.auth).json()
        compact = self.client.get(url + "&fields=compact", headers=self.auth).json()
        self.assertEqual(compact["total"], 2)
        self.assertEqual([row["id"] for row in compact["items"]], [row["id"] for row in full["items"]])
        self.assertNotIn("actresses", compact["items"][0])
        self.assertIn("actresses", full["items"][0])
        self.assertEqual(compact["items"][0]["progress_file_id"], 10)
        self.assertTrue(compact["items"][0]["playable"])

    def test_ticket_auth_range_and_original_file(self):
        with TestClient(app, client=("192.0.2.10", 1234)) as guest:
            self.assertEqual(guest.post("/api/quest/playback/1", json={}).status_code, 401)
        descriptor = self.create(file_id=2)
        url = descriptor["media_path"]
        r = self.client.get(url, headers={"Range": "bytes=10-19"})
        self.assertEqual(r.status_code, 206, r.text)
        self.assertEqual(r.content, self.raw[10:20])
        self.assertEqual(r.headers["content-range"], f"bytes 10-19/{len(self.raw)+1}")
        self.assertEqual(self.client.head(url).headers["content-length"], str(len(self.raw)+1))
        self.assertEqual(self.client.get(url + "bad").status_code, 401)
        self.assertEqual(self.client.get(url, headers={"Range": "bytes=999999-"}).status_code, 416)
        token = url.rsplit("/", 1)[1]
        self.assertEqual(self.client.post("/api/quest/playback/1", json={}, headers={"X-Access-Token": token}).status_code, 401)
        data = quest._verify(token)
        data["exp"] = int(time.time()) - 1
        self.assertEqual(self.client.get("/api/quest/media/" + quest._ticket(data)).status_code, 401)

    def test_preferred_file_is_the_default_playback(self):
        r = self.client.post("/api/movies/1/playback-file", json={"file_id": 2}, headers=self.auth)
        self.assertEqual(r.status_code, 200, r.text)
        detail = self.client.get("/api/movies/1", headers=self.auth)
        self.assertEqual(detail.status_code, 200, detail.text)
        files = detail.json()["files"]
        self.assertEqual(files[0]["id"], 2)
        self.assertEqual(files[0]["preferred"], 1)
        self.assertEqual(files[1]["preferred"], 0)
        descriptor = self.create()
        self.assertEqual(descriptor["file_id"], 2)
        self.assertEqual(descriptor["filename"], "part2.mkv")
        self.assertEqual(self.client.post("/api/movies/1/playback-file", json={"file_id": 3}, headers=self.auth).status_code, 404)
        with database.db() as conn:
            conn.execute("UPDATE movie_files SET missing=1 WHERE id=2")
        self.assertEqual(self.client.post("/api/movies/1/playback-file", json={"file_id": 2}, headers=self.auth).status_code, 404)
        self.assertEqual(self.create()["file_id"], 1)

    def test_files_are_bound_to_movie_and_requests_validated(self):
        r = self.client.post("/api/quest/playback/1", json={"file_id": 3}, headers=self.auth)
        self.assertEqual(r.status_code, 404)
        r = self.client.post("/api/quest/playback/1", json={"start_at": -1}, headers=self.auth)
        self.assertEqual(r.status_code, 422)
        descriptor = self.create()
        (self.root / "demo.mp4").unlink()
        self.assertEqual(self.client.get(descriptor["media_path"]).status_code, 404)

    def test_progress_retry_pause_seek_and_end(self):
        d = self.create()
        body = {"position": 200, "duration": 600, "watched_sec": 5}
        for _ in range(2):
            self.assertEqual(self.client.post(d["state_path"], json=body).status_code, 200)
        with database.db() as conn:
            self.assertEqual(database.query_one(conn, "SELECT play_count FROM movies WHERE id=1")["play_count"], 1)
            self.assertEqual(database.query_one(conn, "SELECT watched_sec FROM watch_sessions WHERE id=?", (d["session_id"],))["watched_sec"], 5)
        body.update(position=220, watched_sec=8, ended=True)
        self.client.post(d["state_path"], json=body)
        self.client.post(d["state_path"], json={"position": 1, "watched_sec": 100})
        with database.db() as conn:
            s = database.query_one(conn, "SELECT * FROM watch_sessions WHERE id=?", (d["session_id"],))
            self.assertIsNotNone(s["ended_at"])
            self.assertEqual(s["watched_sec"], 8)
            self.assertEqual(s["end_pos"], 220)
        resumed = self.create()
        self.assertEqual(resumed["position"], 220)

    def test_old_session_does_not_overwrite_new_resume_position(self):
        old = self.create()
        new = self.create()
        self.client.post(new["state_path"], json={"position": 40, "duration": 100, "watched_sec": 4})
        self.client.post(old["state_path"], json={"position": 90, "duration": 100, "watched_sec": 3})
        with database.db() as conn:
            self.assertEqual(database.query_one(conn, "SELECT position FROM watch_progress WHERE movie_id=1")["position"], 40)

    def test_multi_part_resume_uses_the_last_watched_file_and_position(self):
        first = self.create(file_id=1)
        self.client.post(first["state_path"], json={"position": 99, "duration": 100, "watched_sec": 8,
                                                    "ended": True, "is_last_part": False}).raise_for_status()
        self.assertEqual(self.create()["position"], 99)
        second = self.create(file_id=2, start_at=0)
        self.client.post(second["state_path"], json={"position": 180, "duration": 600, "watched_sec": 10,
                                                     "is_last_part": True}).raise_for_status()
        resume = self.create()
        self.assertEqual((resume["file_id"], resume["position"]), (2, 180))
        self.assertEqual(self.create(file_id=1)["position"], 0)
        self.client.post(second["state_path"], json={"position": 599, "duration": 600, "watched_sec": 30,
                                                     "ended": True, "finished": True, "is_last_part": True}).raise_for_status()
        restart = self.create()
        self.assertEqual((restart["file_id"], restart["position"]), (1, 0))

    def test_unplayed_dialog_does_not_block_progress_and_finished_restarts(self):
        playing = self.create()
        self.create()  # A later dialog was cancelled without playing.
        self.client.post(playing["state_path"], json={"position": 99, "duration": 100, "watched_sec": 9, "ended": True, "finished": True})
        with database.db() as conn:
            p = database.query_one(conn, "SELECT * FROM watch_progress WHERE movie_id=1")
            self.assertEqual(p["position"], 99)
            self.assertEqual(p["finished"], 1)
        self.assertEqual(self.create()["position"], 0)

    def test_old_resume_row_survives_migration_and_missing_part_resets_position(self):
        with database.db() as conn:
            conn.execute("ALTER TABLE watch_progress DROP COLUMN file_id")
            conn.execute("INSERT INTO watch_progress(movie_id, position, duration) VALUES(1, 35, 100)")
            database._migrate(conn)
            database._migrate(conn)
        self.assertEqual(self.create()["position"], 35)
        second = self.create(file_id=2, start_at=0)
        self.client.post(second["state_path"], json={"position": 50, "duration": 100, "watched_sec": 4,
                                                     "is_last_part": True}).raise_for_status()
        with database.db() as conn:
            conn.execute("DELETE FROM movie_files WHERE id=2")
        resume = self.create()
        self.assertEqual((resume["file_id"], resume["position"]), (1, 0))

    def test_concurrent_retries_count_one_play(self):
        d = self.create()
        def report(_):
            return self.client.post(d["state_path"], json={"position": 10, "duration": 100, "watched_sec": 5}).status_code
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(list(pool.map(report, range(8))), [200] * 8)
        with database.db() as conn:
            self.assertEqual(database.query_one(conn, "SELECT play_count FROM movies WHERE id=1")["play_count"], 1)


if __name__ == "__main__":
    unittest.main()
