"""洗版只建议删除多余物理文件，硬链接和保留标记不能被算丢。"""
import unittest

from app.wash import collapse_inodes, markers, plan_bitrate, plan_exact


def _inode(key, size, digest, paths, names, codes, mtime=0, vr=False):
    return {
        "key": key,
        "size": size,
        "hash": digest,
        "paths": paths,
        "filenames": names,
        "codes": codes,
        "mtime": mtime,
        "vr": vr,
    }


class MarkerTests(unittest.TestCase):
    def test_un_re_ltx_and_chinese(self):
        self.assertTrue(markers("SQTE-433-U.mp4")["un"])
        self.assertTrue(markers("MIDA-533-U-LTX.mp4")["ltx"])
        self.assertTrue(markers("MIDA-533-U-LTX.mp4")["un"])
        self.assertTrue(markers("mudr-182-C.restored.mp4")["re"])
        self.assertTrue(markers("mudr-182-C.restored.mp4")["zh"])
        self.assertTrue(markers("下着_mas_re.mp4")["re"])
        self.assertTrue(markers("FTKD-031 中字.mp4")["zh"])
        self.assertFalse(markers("preview.mp4")["re"])
        self.assertFalse(markers("SIVR-130-C.mp4", is_vr=True)["zh"])


class ExactTests(unittest.TestCase):
    def test_nas_hardlinks_count_as_one_copy(self):
        rows = [
            {"dev": 1, "ino": 9, "path": r"Y:\下载\高频\a.mp4", "filename": "a.mp4",
             "size": 100, "code": "ABP-001"},
            {"dev": 1, "ino": 9, "path": r"Y:\下载\女优\a.mp4", "filename": "a.mp4",
             "size": 100, "code": "ABP-001"},
            {"dev": 2, "ino": 3, "path": r"E:\2D\a.mp4", "filename": "a.mp4",
             "size": 100, "code": "ABP-001", "hash": 7},
        ]
        inodes = collapse_inodes(rows)
        self.assertEqual(len(inodes), 2)
        nas = next(item for item in inodes if item["key"] == (1, 9))
        nas["hash"] = 7
        local = next(item for item in inodes if item["key"] == (2, 3))
        plan = plan_exact([nas, local])
        self.assertEqual(len(plan), 1)
        self.assertEqual(plan[0]["keep"]["key"], (2, 3))
        self.assertEqual(plan[0]["freed"], 100)
        self.assertEqual(len(plan[0]["wash"][0]["paths"]), 2)

    def test_different_hash_is_not_washed(self):
        local = _inode(("e", 1), 100, 1, [r"E:\a.mp4"], ["a.mp4"], ["ABP-001"])
        nas = _inode(("y", 2), 100, 2, [r"Y:\a.mp4"], ["a-restored.mp4"], ["ABP-001"])
        self.assertEqual(plan_exact([local, nas]), [])

    def test_extra_local_copy_is_washed_too(self):
        first = _inode(("e", 1), 50, 4, [r"E:\a.mp4"], ["a.mp4"], ["ABP-001"], mtime=10)
        second = _inode(("f", 2), 50, 4, [r"F:\a.mp4"], ["a.mp4"], ["ABP-001"], mtime=1)
        plan = plan_exact([first, second])
        self.assertEqual(plan[0]["keep"]["key"], ("e", 1))
        self.assertEqual(plan[0]["wash"][0]["key"], ("f", 2))


class ConservativeTests(unittest.TestCase):
    def test_only_nas_copies_with_a_local_keeper(self):
        from app.wash import conservative_wash

        local = _inode(("e", 1), 100, 7, [r"E:\a.mp4"], ["a.mp4"], ["ABP-001"])
        nas = _inode(("y", 2), 100, 7, [r"Y:\下载\a.mp4", r"Y:\下载\b.mp4"], ["a.mp4", "b.mp4"], ["ABP-001"])
        nas_keep = _inode(("x", 3), 50, 8, [r"X:\VR\b.mp4"], ["b.mp4"], ["SIVR-277"])
        nas_wash = _inode(("x", 4), 50, 8, [r"X:\VR\b\b.mp4"], ["b.mp4"], ["SIVR-277"])
        plans = plan_exact([local, nas, nas_keep, nas_wash])
        chosen = conservative_wash(plans)
        self.assertEqual(len(chosen), 1)
        self.assertEqual(chosen[0]["wash"]["key"], ("y", 2))
        self.assertEqual(len(chosen[0]["wash"]["paths"]), 2)


class BitrateTests(unittest.TestCase):
    def test_low_unmarked_waits_for_review_and_higher_unmarked_stays(self):
        keeper = _inode(("y", 1), 3_000, 0, [r"Y:\a restored.mp4"], ["a restored.mp4"], ["MMUS-056"])
        keeper.update(bitrate=3, minutes=120, key=("y", 1))
        bigger = _inode(("y", 2), 11_000, 0, [r"Y:\a.mp4"], ["a.mp4"], ["MMUS-056"])
        bigger.update(bitrate=11, minutes=120)
        smaller = _inode(("e", 3), 1_000, 0, [r"E:\a.mp4"], ["a.mp4"], ["MMUS-056"])
        smaller.update(bitrate=1, minutes=120)
        rows = plan_bitrate([keeper, bigger, smaller])
        verdicts = {row["low"]["key"]: row["verdict"] for row in rows}
        self.assertEqual(verdicts[("e", 3)], "待确认")
        self.assertEqual(verdicts[("y", 2)], "不建议洗")
        self.assertNotIn(("y", 1), verdicts)

    def test_similar_bitrate_is_left_alone(self):
        left = _inode(("e", 1), 10, 0, [r"E:\a.mp4"], ["a.mp4"], ["ABP-001"])
        left.update(bitrate=10, minutes=100)
        right = _inode(("y", 2), 8, 0, [r"Y:\a.mp4"], ["a.mp4"], ["ABP-001"])
        right.update(bitrate=8, minutes=100)
        self.assertEqual(plan_bitrate([left, right]), [])

    def test_multipart_is_not_a_version(self):
        part1 = _inode(("d", 1), 2, 0, [r"D:\a-1.mp4"], ["a-1.mp4"], ["SIVR-270"])
        part1.update(bitrate=2, minutes=20, multi_part=True)
        part2 = _inode(("x", 2), 8, 0, [r"X:\a-2.mp4"], ["a-2.mp4"], ["SIVR-270"])
        part2.update(bitrate=8, minutes=20, multi_part=True)
        self.assertEqual(plan_bitrate([part1, part2]), [])


if __name__ == "__main__":
    unittest.main()
