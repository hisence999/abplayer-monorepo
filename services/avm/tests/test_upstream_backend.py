"""上游里值得留下的后端行为：掉线的盘不判缺失，背景图不当封面，类型名入库归一。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import config, db as database, images, store
from app.concepts import canonical_term
from app.roots import probe_root


class RootProbeTests(unittest.TestCase):
    def test_missing_empty_and_present(self):
        missing = probe_root(r"Z:\no-such-avm-root")
        self.assertEqual(missing.state, "offline")
        with tempfile.TemporaryDirectory() as tmp:
            empty = probe_root(tmp)
            self.assertEqual(empty.state, "suspicious")
            (Path(tmp) / "clip.mp4").write_bytes(b"x" * 600)
            present = probe_root(tmp)
            self.assertEqual(present.state, "ok")


class LibraryGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.patches = [
            patch.object(database, "DB_PATH", self.root / "library.db"),
            patch.object(database, "_INITIALIZED", False),
            patch.object(config, "DATA_DIR", self.root),
        ]
        for item in self.patches:
            item.start()
        database.init_db()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.tmp.cleanup()

    def test_offline_root_is_not_pruned_or_marked_missing(self):
        down = self.root / "down"
        down.mkdir()
        video = down / "ABC-001.mp4"
        video.write_bytes(b"x" * 32)
        with database.db() as conn:
            conn.execute(
                "INSERT INTO movies(id, key, code, title) VALUES(1, 'k1', 'ABC-001', 'ABC-001')")
            conn.execute(
                "INSERT INTO movie_files(id, movie_id, path, filename, size, missing, missing_since) "
                "VALUES(1, 1, ?, 'ABC-001.mp4', 32, 1, '2000-01-01 00:00:00')",
                (str(video),),
            )
            video.unlink()
            removed = store.prune_missing(
                conn, set(), [str(down)], grace_days=1, skip_roots=[str(down)])
            self.assertEqual(removed, 0)
            conn.execute("UPDATE movie_files SET missing = 0, missing_since = '' WHERE id = 1")
            result = store.check_missing_files(conn, skip_prefixes=[str(down)])
            self.assertEqual(result["marked"], 0)
            self.assertEqual(database.scalar(conn, "SELECT missing FROM movie_files WHERE id = 1"), 0)

    def test_genre_aliases_collapse_on_write_and_merge(self):
        self.assertEqual(canonical_term("stockings"), "丝袜")
        with database.db() as conn:
            conn.execute("INSERT INTO genres(name) VALUES('パンスト')")
            conn.execute("INSERT INTO genres(name) VALUES('丝袜')")
            rid = store.get_or_create(conn, "genres", "ストッキング")
            names = [r[0] for r in conn.execute("SELECT name FROM genres WHERE id = ?", (rid,))]
            self.assertEqual(names, ["丝袜"])
            merged = store.merge_duplicate_genres(conn)
            self.assertEqual(merged["removed"], 1)
            left = [r[0] for r in conn.execute("SELECT name FROM genres ORDER BY name")]
            self.assertEqual(left, ["丝袜"])


class FanartSiblingTests(unittest.TestCase):
    def test_fanart_is_not_a_cover(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            video = folder / "SSIS-001.mp4"
            video.write_bytes(b"v" * 32)
            fanart = folder / "fanart.jpg"
            fanart.write_bytes(b"j" * 600)
            poster = folder / "poster.jpg"
            poster.write_bytes(b"p" * 600)
            self.assertEqual(images.find_local_fanart(video), fanart)
            self.assertEqual(images.find_local_cover(video), poster)
