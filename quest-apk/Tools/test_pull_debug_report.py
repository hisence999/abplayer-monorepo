"""PICO field diagnostics from synthetic recorder rows. No ADB connection required."""
from contextlib import redirect_stdout
from io import StringIO
import unittest

from pull_debug_report import PACKAGE, pico_system_events, print_light_timing


class PicoSystemTest(unittest.TestCase):
    def test_own_denial_only_and_skin_transition_in_session(self):
        row = (' 10.125 41 41 I auditd  : type=1400 avc:  denied  { read } for name="qcom,system" '
               f'tcontext=u:object_r:vendor_dmabuf_system_heap_device:s0 permissive=0 app={PACKAGE}')
        skin = " 10.250 1 2 I thermal_changed: [skin,3,43.017879,1,0]"
        rows = [row, row.replace(PACKAGE, PACKAGE + ".other"), row.replace("41 41", "51 51"),
                row.replace("denied", "granted"), row.replace("permissive=0", "permissive=1"),
                row.replace("10.125", "9.980"), skin, skin.replace("skin", "cpu"),
                skin.replace("10.250", "11.010"), "partial"]
        self.assertEqual(list(pico_system_events(rows, 10, 11, 41)), [
            [125, "dmabuf_denied", "", "", ""], [250, "thermal_changed", 43.017879, 0, 1]])
        self.assertEqual(len(list(pico_system_events([row, row], 10, 11))), 2)


class LightReportTest(unittest.TestCase):
    timing = "light_buffer,light_seq,light_pts_ms,light_swap_seq_at_import,light_swap_to_import_us"
    header = timing + ",room_sampled,relight_1000,light_triangles,room_surface_1000,room_level_1000,light_tops"

    def report(self, *rows):
        with redirect_stdout(StringIO()) as output:
            print_light_timing(StringIO("\n".join(rows)))
        return output.getvalue()

    def test_room_changes_while_paused_do_not_duplicate_video_timing(self):
        summary = self.report(self.header,
            "8,100,4000,100,3000,1,0,0,0,800,0",
            "8,100,4000,100,3000,1,0,10,450,800,1",
            "8,100,4000,100,3000,1,530,10,700,800,1",
            "9,101,4040,102,12000,1,1000,10,900,0,1",
            "9,101,4040,102,12000,0,1000,0,0,0,0",
            "10,102,4080,102,")  # Partial last row of a live recording.
        self.assertIn("additive: sampled frames=2, room shell bound=1, table/cabinet tops bound=1, "
                      "estimated only=1, stereo color available=1, ambient off=0", summary)
        self.assertIn("transition: sampled frames=1", summary)
        self.assertIn("immersive: sampled frames=1", summary)
        self.assertIn("stereo color available=1, ambient off=1", summary)
        self.assertIn("2 native buffers, EGL swap to Unity import p50=3.0ms p95=12.0ms", summary)
        self.assertIn("already submitted on 1/2 imports", summary)

    def test_mesh_path_can_use_a_table_without_a_room_shell(self):
        summary = self.report(self.header, "10,120,5000,-1,-1,1,1000,0,0,0,2")
        self.assertIn("room shell bound=0, table/cabinet tops bound=1, estimated only=0", summary)
        self.assertNotIn("native buffers", summary)

    def test_older_recorders_do_not_imply_missing_geometry(self):
        self.assertEqual(self.report("frame,dt_us", "1,11524"), "")
        summary = self.report(self.timing, "7,90,3700,90,2000")
        self.assertIn("p50=2.0ms", summary)
        self.assertNotIn("estimated only", summary)

    def test_mean_and_native_tint_are_reported_separately(self):
        summary = self.report(self.header + ",room_mean_ready,room_tint_state",
            "8,100,4000,100,3000,1,0,0,0,800,0,0,0",
            "8,100,4000,100,3000,1,0,0,0,800,0,1,1",
            "8,100,4000,100,3000,1,0,0,0,800,0,1,2",
            "8,100,4000,100,3000,1,0,0,0,800,0,1,-1")
        self.assertIn("mean ready=3/4, native tint submitted=1, projection fallback=2, "
                      "tint disabled after rejection=1", summary)
        self.assertNotIn("stereo color available", summary)


if __name__ == "__main__":
    unittest.main()
