"""厂牌类型：商业番号不能被标成素人，否则主源会被跳过。"""
import unittest

from app.code_kind import classify


class CodeKindTests(unittest.TestCase):
    def test_commercial_prefixes_stay_on_javbus(self):
        for code in (
            "SONE-822", "MIAA-354", "HND-766", "CJOD-365", "SDAB-245",
            "LULU-364", "JKSR-514", "MTALL-098", "MUKC-083",
        ):
            self.assertEqual(classify(code), "mainstream", code)

    def test_amateur_and_fc2_still_classified(self):
        self.assertEqual(classify("SIRO-1234"), "amateur")
        self.assertEqual(classify("GANA-2000"), "amateur")
        self.assertEqual(classify("FC2-PPV-1534944"), "fc2")
        self.assertEqual(classify("SSIS-001"), "mainstream")
