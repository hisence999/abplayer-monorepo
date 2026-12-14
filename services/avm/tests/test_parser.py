"""番号解析回归。Run: python -m unittest tests.test_parser -v"""
import unittest

from app.parser import detect_flags, edition_rank, extract_code, is_placeholder_title, parse_file
from app.store import parts_incomplete


def code_of(name: str) -> str:
    return extract_code(name)[0] or ""


class ExtractCodeTests(unittest.TestCase):
    def test_previously_working_forms(self):
        samples = {
            "SSIS-001.mp4": "SSIS-001",
            "ssis001.mp4": "SSIS-001",
            "IRO061C.mp4": "IRO-061",
            "JUR-171CH.mp4": "JUR-171",
            "MIDA-753-C.mp4": "MIDA-753",
            "SQTE-433-U.mp4": "SQTE-433",
            "FC2-PPV-1534944.mp4": "FC2-PPV-1534944",
            "HEYZO-0676.mp4": "HEYZO-0676",
            "n0780.mp4": "n0780",
            "300NTK-561.mp4": "300NTK-561",
            "259LUXU-1234.mp4": "259LUXU-1234",
            "200GANA-2000.mp4": "200GANA-2000",
            "031815-830.mp4": "031815-830",
            "010112_001.mp4": "010112-001",
            "sivr00160.part1.mp4": "SIVR-160",
            "hunvr00103.part2.mp4": "HUNVR-103",
            "HODV-21604.mp4": "HODV-21604",
            "bbs2048.org@BIBIVR-011-R1_4K.mp4": "BIBIVR-011",
            "4k2.com@IPZZ-471.mp4": "IPZZ-471",
            "hhd800.com@kavr00196.part1.mp4": "KAVR-196",
        }
        for name, expected in samples.items():
            with self.subTest(name=name):
                self.assertEqual(code_of(name), expected)

    def test_failed_library_names(self):
        samples = {
            "监禁受孕 木村つな N-0846.wmv": "n0846",
            "松本いちか 父母再婚后被嚣张姐妹榨精 T28-625.mp4": "T28-625",
            "雪野りこ 134cm小学生体型 IBW-411Z.avi": "IBW-411Z",
            "皆月ひかる 都营团地美少女拐带影像 IBW-961Z.mp4": "IBW-961Z",
            "待补概括 HMN-877J.mp4": "HMN-877",
            "待补概括 TPIN-092J.mp4": "TPIN-092",
            "2048社区 - big2048.com@NHVR-115-R1_4K.mp4": "NHVR-115",
            "2048社区 - fun2048.com@13dsvr00672.part2.mp4": "3DSVR-0672",
            "4k2.com@13dsvr01650_1_uhq.mp4": "3DSVR-1650",
            "3DSVR-0953-A.mp4": "3DSVR-0953",
            "3DSVR-0921-B.mp4": "3DSVR-0921",
            "3DSVR-1355-R1_sbs.mp4": "3DSVR-1355",
            "bbs2048.org@h_1248kiwvr00266.part3.mp4": "KIWVR-266",
            "bbs2048.org@h_1127gopj00559.part1.mp4": "GOPJ-559",
            "h_1127gopj00586vrv1uhqe1.mp4": "GOPJ-586",
            "masex.tv@55tmavr00288_1_8k.mp4": "TMAVR-288",
            "车站抱起中出痴汉 116SHN-014.mp4": "SHN-014",
            "tmavr155A.VR.mp4": "TMAVR-155",
            "MDVR-018B.VR.mp4": "MDVR-018",
            "BIKMVR-078B.mp4": "BIKMVR-078",
            "SAVR-300a-4k60fps.mp4": "SAVR-300",
            "kavr00358vrv18khia1.mp4": "KAVR-358",
            "sivr00315vrv1uhqf1.mp4": "SIVR-315",
            "GirlsDelta-1155.mp4": "GIRLSDELTA-1155",
            "JVRPorn100160_5K_90FPS.mp4": "JVRPORN-100160",
        }
        for name, expected in samples.items():
            with self.subTest(name=name):
                self.assertEqual(code_of(name), expected)

    def test_amateur_digits_stay(self):
        self.assertEqual(code_of("家教被学生白天引诱 307DAYD-032.mp4"), "307DAYD-032")
        self.assertEqual(code_of("345SIMM-644.mp4"), "345SIMM-644")
        self.assertEqual(code_of("300mium00792.mp4"), "300MIUM-792")

    def test_not_codes(self):
        for name in (
            "Plan B.mp4",
            "4K_JK Episode 2 Do you need my healing.mp4",
            "100100 Aizawa Yuka - Special Day_LR_180.mp4",
            "【VR 180】ろーちゃんでおねがいダーリン高画质.mp4",
            "浆果儿捆绑吊绳.mp4",
            "tsukiho_hd4000.wmv",
        ):
            with self.subTest(name=name):
                self.assertEqual(code_of(name), "")

    def test_release_tags_are_not_titles(self):
        samples = {
            "489155.com@SSNI-150-LTX.mp4": "SSNI-150",
            "www.98T.la@ABF-057_restored.mp4": "ABF-057",
            "www.98T.la@NAMH-045_Jasna-LTX.mp4": "NAMH-045",
            "www.98T.la@SUJI-252_restored_wm.mp4": "SUJI-252",
            "www.98T.la@[LTX]stars-323_restored（有水印）.mp4": "STARS-323",
            "www.98T.la@ROYD-208_restored(水印).mp4": "ROYD-208",
            "www.98T.1a@IPX-247_LTX.mp4": "IPX-247",
            "WWW.98T.LA@IPX-784_PJ-LTX.mp4": "IPX-784",
            "www.98t.la@DANDY-443_restored_ja_ltx.mp4": "DANDY-443",
            "MIMK-105-LTX_restored_remuxed.mp4": "MIMK-105",
            "mida00458_4K60fps_ltx.mp4": "MIDA-458",
            "CAWD-041-LTX-C.mp4": "CAWD-041",
            "SDAB-245小岛美子LTX.mp4": "小岛美子",
            "www.98T.la@DASD-572.mp4": "DASD-572",
            "MDVR-018B.VR.mp4": "MDVR-018",
            "tmavr155A.VR.mp4": "TMAVR-155",
            "bbs2048.org@BIBIVR-011-R1_4K.mp4": "BIBIVR-011",
        }
        for name, expected in samples.items():
            with self.subTest(name=name):
                self.assertEqual(parse_file(name)["title"], expected)

    def test_placeholder_title(self):
        self.assertTrue(is_placeholder_title("LTX", "SSNI-150"))
        self.assertTrue(is_placeholder_title("restored wm", "ABF-057"))
        self.assertTrue(is_placeholder_title("www 98T 1a@ LTX", "IPX-247"))
        self.assertTrue(is_placeholder_title("VR", "MDVR-018"))
        self.assertTrue(is_placeholder_title("R3", "BIBIVR-011"))
        self.assertTrue(is_placeholder_title("SSNI-150", "SSNI-150"))
        self.assertTrue(is_placeholder_title("MURIKURI 013", "MURIKURI-013"))
        self.assertFalse(is_placeholder_title(
            "DASD-572 近親寝取られ伯父相姦。娘を豹変させたモラルの無い巨根。 永瀬ゆい",
            "DASD-572",
        ))
        self.assertFalse(is_placeholder_title("小岛美子", "SDAB-245"))

    def test_glued_part_and_directory_fallback(self):
        parsed = parse_file(r"D:\vr\MDVR-018B.VR.mp4")
        self.assertEqual(parsed["code"], "MDVR-018")
        self.assertEqual(parsed["part"], 2)
        parsed = parse_file(r"F:\vr\3DSVR-0921-A.mp4")
        self.assertEqual(parsed["code"], "3DSVR-0921")
        self.assertEqual(parsed["part"], 1)
        parsed = parse_file(r"F:\vr\NHVR-115\fun2048.com@13dsvr00672.part2.mp4")
        self.assertEqual(parsed["code"], "3DSVR-0672")
        self.assertEqual(parsed["part"], 2)

    def test_vr_volume_suffixes(self):
        from app.parser import detect_part
        cases = {
            "MDVR-027_A": 1,
            "MDVR-027_C": 3,
            "MDVR-027_F": 6,
            "MDVR-027_H": 8,
            "BIKMVR-078C": 3,
            "sivr-270-7": 7,
            "dsvr01546-4": 4,
            "bbs2048.org@BIBIVR-011-R3_4K": 3,
            "3DSVR-1355-R2_sbs": 2,
            "fbzip.com@SPIVR-021-R1": 1,
            "4k2.com@urvrsp-329_6_8k": 6,
            "sivr00121.part2-icao.me": 2,
            "[Thz.la]ktra-024cd2": 2,
            "3DSVR-0953": 1,
            "MDVR-018": 1,
            "SSNI-150-C": 1,
            "OFJE-324-B": 2,
            "FC2-PPV-4317426-2": 2,
            "pipivr00002-2.restored": 2,
            "4k2.com@urvrsp00509_3_8k.restored": 3,
            "IPVR-084 B": 2,
            "IPVR-084 C": 3,
            "SSIS-972-C": 1,
            "GOPJ-416-C": 1,
            "kavr00358vrv18khia2": 2,
            "h_1127gopj00586vrv1uhqe4": 4,
            "URVRSP-245-C_8K_180_180x180_3dh_LR": 3,
            "SAVR-300a-4k60fps": 1,
            "SAVR-300c-4k60fps": 3,
            "SAVR-300f-4k60fps": 6,
            "JVRPorn100160_5K_90FPS": 1,
            "mida00458_4K60fps_ltx": 1,
        }
        for stem, part in cases.items():
            self.assertEqual(detect_part(stem), part, stem)


class UncensoredEditionTests(unittest.TestCase):
    def test_implicit_markers_count_as_uncensored(self):
        marked = [
            "SQTE-433-U.mp4",
            "MIDA-533-U-LTX.mp4",
            "mida00458_4K60fps_ltx.mp4",
            "mudr-182-C.restored.mp4",
            "ABC-123-res.mp4",
            "ABC-123.u.mp4",
            "ABC-123 去马赛克.mp4",
            "ABC-123-decensored.mp4",
        ]
        plain = ["ABC-123.mp4", "ABC-123-1080p.mp4", "ABC-123-uhq.mp4", "SIVR-130-C.mp4", "resolution.mp4"]
        for name in marked:
            self.assertEqual(detect_flags(name)["uncensored"], 1, name)
        for name in plain:
            self.assertEqual(detect_flags(name)["uncensored"], 0, name)

    def test_playback_rank_puts_ltx_before_res(self):
        self.assertGreater(edition_rank("MIDA-533-U-LTX.mp4"), edition_rank("MIDA-533.restored.mp4"))
        self.assertGreater(edition_rank("MIDA-533.restored.mp4"), edition_rank("MIDA-533-U.mp4"))
        self.assertGreater(edition_rank(r"Y:\下载\MUM-165-U\part1.mp4"), edition_rank("MUM-165.mp4"))
        self.assertEqual(edition_rank("ABC-123-1080p.mp4"), 0)
        self.assertEqual(edition_rank(r"Y:\下载\无码\ABC-123.mp4"), 1)
        from app.store import order_playback_files
        ordered = order_playback_files([
            {"id": 1, "filename": "plain.mp4", "path": r"E:\plain.mp4", "preferred": 0, "part": 1, "size": 9, "missing": 0},
            {"id": 2, "filename": "u.mp4", "path": r"E:\ABC-123-U.mp4", "preferred": 0, "part": 1, "size": 8, "missing": 0},
            {"id": 3, "filename": "res.mp4", "path": r"E:\ABC-123.restored.mp4", "preferred": 0, "part": 1, "size": 7, "missing": 0},
            {"id": 4, "filename": "ltx.mp4", "path": r"E:\ABC-123_ltx.mp4", "preferred": 0, "part": 1, "size": 6, "missing": 0},
            {"id": 5, "filename": "picked.mp4", "path": r"E:\picked.mp4", "preferred": 1, "part": 1, "size": 1, "missing": 0},
        ])
        self.assertEqual([row["id"] for row in ordered], [5, 4, 3, 2, 1])


class LibraryGapTests(unittest.TestCase):
    def test_long_studio_prefix_is_a_code(self):
        self.assertEqual(code_of("MURIKURI-015-U-LTX-4K.mp4"), "MURIKURI-015")
        self.assertEqual(code_of("SSIS-001.mp4"), "SSIS-001")
        self.assertEqual(code_of("玩偶姐姐 森林 第二集.mp4"), "")

    def test_only_real_part_gaps_count_as_incomplete(self):
        self.assertFalse(parts_incomplete([1, 1, 1]))
        self.assertFalse(parts_incomplete([1, 2, 3]))
        self.assertTrue(parts_incomplete([1, 2, 4, 5]))
        self.assertTrue(parts_incomplete([3, 4]))
        self.assertTrue(parts_incomplete([2]))

    def test_http_403_is_a_block_not_a_miss(self):
        from app.scraper import _looks_blocked_reason
        self.assertTrue(_looks_blocked_reason("HTTP 403：站点拒绝访问（多半是反爬，需 Cookie）"))
        self.assertFalse(_looks_blocked_reason("HTTP 404：该番号在此站点不存在"))


if __name__ == "__main__":
    unittest.main()
