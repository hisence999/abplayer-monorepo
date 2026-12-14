"""重复检查应跳过符号链接、目录联接，并把硬链接折成一条。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import config, db as database, dedupe, file_actions


class DedupeLinkTests(unittest.TestCase):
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

    def _add(self, conn, fid, mid, path, size, quick_hash, code):
        conn.execute(
            "INSERT OR IGNORE INTO movies(id, key, code, title) VALUES(?,?,?,?)",
            (mid, f"k{mid}", code, code),
        )
        conn.execute(
            "INSERT INTO movie_files(id, movie_id, path, filename, size, quick_hash) VALUES(?,?,?,?,?,?)",
            (fid, mid, str(path), path.name, size, quick_hash),
        )

    def test_hardlinks_collapse_and_real_copies_remain(self):
        original = self.root / "a.mp4"
        linked = self.root / "a-hard.mp4"
        copy = self.root / "a-copy.mp4"
        only = self.root / "only.mp4"
        only_link = self.root / "only-hard.mp4"
        other = self.root / "other.mp4"
        payload = b"same-bytes" * 32
        original.write_bytes(payload)
        os.link(original, linked)
        copy.write_bytes(payload)
        only.write_bytes(b"solo" * 16)
        os.link(only, only_link)
        other.write_bytes(b"other-version" * 8)
        symlink = self.root / "a-symlink.mp4"
        try:
            os.symlink(original, symlink)
        except OSError:
            symlink = None

        with database.db() as conn:
            self._add(conn, 1, 1, original, len(payload), 11, "ABC-001")
            self._add(conn, 2, 1, linked, len(payload), 11, "ABC-001")
            self._add(conn, 3, 1, copy, len(payload), 11, "ABC-001")
            self._add(conn, 4, 2, only, 64, 22, "ABC-002")
            self._add(conn, 5, 2, only_link, 64, 22, "ABC-002")
            self._add(conn, 6, 3, other, len(b"other-version" * 8), 33, "ABC-003")
            if symlink is not None:
                self._add(conn, 7, 1, symlink, len(payload), 11, "ABC-001")
            result = dedupe.scan(conn)

        self.assertGreaterEqual(result["skipped_links"], 2)
        exact = [g for g in result["exact"] if g["hash"] == 11]
        self.assertEqual(len(exact), 1)
        paths = [f["path"] for f in exact[0]["files"]]
        self.assertEqual(len(paths), 2)
        self.assertFalse(os.path.samefile(paths[0], paths[1]))
        self.assertNotIn(str(linked), paths)
        version_paths = [f["path"] for g in result["version"] for f in g["files"]]
        self.assertNotIn(str(linked), version_paths)
        self.assertNotIn(str(only_link), version_paths)
        if symlink is not None:
            self.assertTrue(dedupe._is_link_path(str(symlink)))
            self.assertNotIn(str(symlink), paths)
        self.assertFalse(dedupe._is_link_path(str(original)))
        version_ids = {g["movie_id"] for g in result["version"]}
        self.assertNotIn(2, version_ids)
        self.assertIn(1, version_ids)

    def test_explicit_target_deletes_other_version(self):
        keep = self.root / "keep.mp4"
        drop = self.root / "drop.mp4"
        keep.write_bytes(b"keep" * 20)
        drop.write_bytes(b"drop" * 10)
        with database.db() as conn:
            self._add(conn, 1, 1, keep, keep.stat().st_size, 1, "ABC-009")
            self._add(conn, 2, 1, drop, drop.stat().st_size, 2, "ABC-009")
            conn.commit()
            with patch.object(file_actions, "_send_to_trash", side_effect=lambda p: Path(p).rename(self.root / "bin")):
                result = file_actions.delete_selected(conn, {
                    "kind": "version", "keep_file_id": 1, "target_file_ids": [2],
                })
            self.assertEqual(result["deleted_ids"], [2])
            self.assertEqual(database.scalar(conn, "SELECT missing FROM movie_files WHERE id=1"), 0)
            self.assertEqual(database.scalar(conn, "SELECT COUNT(*) FROM movie_files WHERE id=2"), 0)
        self.assertTrue(keep.is_file())
        self.assertFalse(drop.exists())

    def test_missing_keep_is_rejected(self):
        with database.db() as conn:
            with self.assertRaises(ValueError):
                file_actions.delete_selected(conn, {"kind": "exact", "keep_file_id": 999, "target_file_ids": [2]})

    def test_vr_parts_count_as_one_volume_set(self):
        groups = [
            ["BIBIVR-011-R1_4K.mp4", "other.com@BIBIVR-011-R4_4K.mp4"],
            ["4k2.com@urvrsp-329_1_8k.mp4", "4k2.com@urvrsp-329_6_8k.mp4"],
            ["MDVR-027_A.mp4", "MDVR-027_F.mp4", "MDVR-027_H.mp4"],
            ["BIKMVR-078A.mp4", "BIKMVR-078C.mp4"],
            ["sivr-270-1.mp4", "sivr-270-7.mp4"],
            ["GOPJ-416-A.mp4", "GOPJ-416-B.mp4", "GOPJ-416-C.mp4"],
            ["pipivr00002-1.mp4", "pipivr00002-2.restored.mp4", "pipivr00002-3.mp4"],
            ["kavr00358vrv18khia1.mp4", "kavr00358vrv18khia3.mp4"],
            ["URVRSP-245-A_8K_180_180x180_3dh_LR.mp4", "URVRSP-245-D_8K_180_180x180_3dh_LR.mp4"],
            ["SAVR-300a-4k60fps.mp4", "SAVR-300f-4k60fps.mp4"],
        ]
        for names in groups:
            files = [{"id": i, "filename": name} for i, name in enumerate(names, 1)]
            self.assertTrue(dedupe._mark_multi_part(files), names)
        whole = [{"id": 1, "filename": "SSNI-150.mp4"}, {"id": 2, "filename": "SSNI-150-C.mp4"}]
        self.assertFalse(dedupe._mark_multi_part(whole))

    def test_volume_sets_are_omitted_from_duplicate_scan(self):
        parts = [self.root / "MDVR-027_A.mp4", self.root / "MDVR-027_F.mp4"]
        copies = [self.root / "SIVR-161.mp4", self.root / "SIVR-161-copy.mp4"]
        mixed = [
            self.root / "bbs2048.org@h_1248kiwvr00252.part2.mp4",
            self.root / "bbs2048.org@h_1248kiwvr00252.part3.mp4",
            self.root / "KIWVR-252.mp4",
        ]
        for path in parts + copies + mixed:
            path.write_bytes(b"x" * 32)
        with database.db() as conn:
            self._add(conn, 1, 1, parts[0], 32, 1, "MDVR-027")
            self._add(conn, 2, 1, parts[1], 32, 2, "MDVR-027")
            self._add(conn, 3, 2, copies[0], 32, 3, "SIVR-161")
            self._add(conn, 4, 2, copies[1], 32, 4, "SIVR-161")
            self._add(conn, 5, 3, mixed[0], 32, 5, "KIWVR-252")
            self._add(conn, 6, 3, mixed[1], 32, 6, "KIWVR-252")
            self._add(conn, 7, 3, mixed[2], 32, 7, "KIWVR-252")
            result = dedupe.scan(conn)
        codes = [g["code"] for g in result["version"]]
        self.assertNotIn("MDVR-027", codes)
        self.assertIn("SIVR-161", codes)
        self.assertIn("KIWVR-252", codes)
        self.assertEqual(result["version_groups"], 2)
        self.assertEqual(result["version_redundant"], 3)
        self.assertTrue(all(not g.get("multi_part") for g in result["version"]))


class FrameInfoTests(unittest.TestCase):
    def test_describe_frame_uses_height(self):
        self.assertEqual(dedupe.describe_frame(1920, 1080), "1080p")
        self.assertEqual(dedupe.describe_frame(3840, 2160), "2160p")
        self.assertEqual(dedupe.describe_frame(7680, 3840), "8K")
        self.assertEqual(dedupe.describe_frame(0, 0), "")

    def test_attach_frame_info_uses_probe_and_cache(self):
        calls = []

        def fake_probe(path):
            calls.append(path)
            return (1280, 720)

        groups = [{
            "files": [{
                "id": 1, "path": "E:/a.mp4", "filename": "plain.mp4",
                "size": 10, "mtime": 1, "resolution": "",
            }],
        }]
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(config, "DATA_DIR", Path(tmp)):
                dedupe.attach_frame_info(groups, probe=fake_probe)
                dedupe.attach_frame_info(groups, probe=fake_probe)
        self.assertEqual(calls, ["E:/a.mp4"])
        self.assertEqual(groups[0]["files"][0]["resolution"], "720p")
        self.assertEqual(groups[0]["files"][0]["video_size"], "1280×720")

    def test_probed_frame_replaces_movie_resolution(self):
        groups = [{
            "files": [{
                "id": 2, "path": "E:/b.mp4", "filename": "MMUS-056.mp4",
                "size": 11, "mtime": 2, "resolution": "1080p",
            }],
        }]
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(config, "DATA_DIR", Path(tmp)):
                dedupe.attach_frame_info(groups, probe=lambda _path: (640, 360))
        self.assertEqual(groups[0]["files"][0]["resolution"], "")
        self.assertEqual(groups[0]["files"][0]["video_size"], "640×360")

    def test_filename_resolution_used_when_probe_fails(self):
        groups = [{
            "files": [{
                "id": 3, "path": "E:/c.mp4", "filename": "title 1080p.mp4",
                "size": 12, "mtime": 3, "resolution": "",
            }],
        }]
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(config, "DATA_DIR", Path(tmp)):
                dedupe.attach_frame_info(groups, probe=lambda _path: (0, 0))
        self.assertEqual(groups[0]["files"][0]["resolution"], "1080p")
        self.assertEqual(groups[0]["files"][0]["video_size"], "")


if __name__ == "__main__":
    unittest.main()
