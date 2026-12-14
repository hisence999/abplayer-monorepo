"""VR 回退封面的 ffmpeg 规则。不调用真实 ffmpeg。"""
import unittest

from app.store import _cover_vf_candidates, _vr_stereo_layout


class VrCoverLayoutTests(unittest.TestCase):
    def test_jav_sbs_180_from_code_and_aspect(self):
        layout = _vr_stereo_layout(
            r"D:\vr\bbs2048.org@h_1248kiwvr00266.part1.mp4",
            is_vr=False,
            code="KIWVR-266",
            width=4096,
            height=2048,
        )
        self.assertEqual(layout, "sbs180")
        vfs = _cover_vf_candidates(layout)
        self.assertEqual(
            vfs[0],
            "v360=input=hequirect:in_stereo=sbs:output=flat:out_stereo=2d:"
            "yaw=0:pitch=0:h_fov=90:v_fov=90:w=720:h=960",
        )
        self.assertTrue(vfs[-1].startswith("crop=iw/2:ih:0:0"))

    def test_filename_lr180_and_sbs_tags(self):
        self.assertEqual(
            _vr_stereo_layout("clip_LR_180.mp4", width=4096, height=2048),
            "sbs180",
        )
        self.assertEqual(
            _vr_stereo_layout("3DSVR-1355-R1_sbs.mp4", code="3DSVR-1355", width=4096, height=2048),
            "sbs180",
        )
        self.assertEqual(
            _vr_stereo_layout("title_TB_180.mp4", is_vr=True, width=2048, height=4096),
            "tb180",
        )

    def test_vr_180_fullwidth_name_defaults_to_sbs(self):
        layout = _vr_stereo_layout(
            "【VR 180】ろーちゃんでおねがいダーリン高画质.mp4",
            is_vr=True,
            width=6400,
            height=3200,
        )
        self.assertEqual(layout, "sbs180")

    def test_360_and_fisheye(self):
        self.assertEqual(
            _vr_stereo_layout("scene_360.mp4", is_vr=True, width=3840, height=1920),
            "360",
        )
        self.assertEqual(
            _vr_stereo_layout("clip_mkx200.mp4", is_vr=True, width=4096, height=2048),
            "fisheye_sbs",
        )
        self.assertNotEqual(
            _vr_stereo_layout("Dive to Blue 2160.mp4", is_vr=True, width=3840, height=2160),
            "360",
        )

    def test_flat_2d_not_cropped(self):
        self.assertEqual(
            _vr_stereo_layout("SSIS-001.mp4", is_vr=False, code="SSIS-001", width=1920, height=1080),
            "",
        )
        self.assertEqual(
            _vr_stereo_layout("already-flat-vr.mp4", is_vr=True, code="SIVR-270", width=1920, height=1080),
            "",
        )
        self.assertEqual(_cover_vf_candidates(""), [])

    def test_tb_and_360_vf_chains(self):
        tb = _cover_vf_candidates("tb180")
        self.assertTrue(tb[0].startswith("v360=input=hequirect:in_stereo=tb:output=flat:"))
        eq = _cover_vf_candidates("360")
        self.assertTrue(eq[0].startswith("v360=input=equirect:output=flat:"))
        for layout in ("sbs180", "tb180", "360", "360sbs", "fisheye", "fisheye_sbs"):
            for vf in _cover_vf_candidates(layout):
                self.assertNotIn("v360=v360", vf)
                self.assertLessEqual(vf.count("v360="), 1)
