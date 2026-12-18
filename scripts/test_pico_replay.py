"""Offline PICO replay checks. No device or media library required."""
import unittest
from contextlib import ExitStack, redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from pico_replay import Emulator, FixturePorts, TransportLost, VISUAL_CHECKS, check_visuals, run_preset, visual_sample
import pico_xr_check


class VisualTests(unittest.TestCase):
    def frame(self, start, end, spill, marker=False, far=98, toolbar=False, seam=False):
        import numpy as np
        from PIL import Image
        # Same split fields as the isolated video. Vary the transition while holding the inside fixed.
        ramp = np.clip((np.arange(1000) - start) / (end - start), 0, 1)
        image = np.full((1000, 500, 3), 8, dtype=np.uint8)
        image[95:145] = far
        for channel, side in ((0, slice(None, 250)), (2, slice(250, None))):
            image[:, side, channel] = (8 + 225 * ramp[:, None]).astype(np.uint8)
            image[270:310, side, channel] += spill
        image[930:970] = (18, 15, 17)
        image[470:570, 90:110] = (150, 136, 128)
        image[470:570, 400:420] = (28, 24, 45)
        if marker:
            image[372:398, 170:179] = [20, 171, 22]
        if toolbar:
            image[312:354] = 40
        if seam:
            image[start-3:start] = 0
        return visual_sample(Image.fromarray(image))

    def setUp(self):
        self.samples = {
            "visual-clean": self.frame(360, 361, 6),
            "visual-spill": self.frame(360, 361, 7, far=108),
            "visual-both": self.frame(360, 385, 7, far=108),
            "visual-spill-outward": self.frame(355, 370, 7, far=108),
            "visual-inward": self.frame(360, 390, 0),
            "visual-outward": self.frame(338, 366, 0),
            "visual-linked": self.frame(360, 361, 0),
            "visual-restored": self.frame(360, 361, 7, far=108),
            "visual-off": self.frame(360, 361, 6),
            "visual-normal-dark": self.frame(360, 361, 20, far=15),
            "visual-immersive-dark": self.frame(360, 361, 18, far=75),
            "visual-normal-restored": self.frame(360, 361, 20, far=15),
            "visual-room": self.frame(360, 385, 12, far=75),
            "visual-room-bare": self.frame(360, 361, 12, far=75),
            "visual-room-outward": self.frame(355, 370, 12, far=75),
            "visual-room-normal": self.frame(345, 400, 28, far=25),
            "visual-room-normal-bare": self.frame(360, 361, 28, far=25),
            "visual-room-normal-outward": self.frame(355, 370, 28, far=25),
            "visual-normal-full": self.frame(360, 361, 8, far=140),
            "visual-immersive-full": self.frame(360, 361, 8, far=145),
        }
        for name in ("visual-normal-dark","visual-normal-restored","visual-room-normal-bare",
                     "visual-room-normal","visual-room-normal-outward"):
            self.samples[name][:,2] = 0
            self.samples[name][:,7:13] = 0
            self.samples[name][:,14:] = 0
        self.samples["visual-immersive-dark"][:,2] = 12
        self.assertEqual(set(self.samples), set(VISUAL_CHECKS))

    def check(self):
        with redirect_stdout(StringIO()):
            return check_visuals(self.samples)

    def test_both_edges_and_direction(self):
        self.assertTrue(self.check())
        for name, other in (("visual-inward", "visual-linked"), ("visual-outward", "visual-inward"),
                            ("visual-both", "visual-spill"), ("visual-off", "visual-spill")):
            with self.subTest(name=name), patch.dict(self.samples, {name: self.samples[other]}):
                self.assertFalse(self.check())

    def test_run_marker_does_not_count_as_a_hard_video_edge(self):
        import numpy as np
        for start, end in ((360, 361), (360, 390), (338, 366)):
            np.testing.assert_array_equal(self.frame(start, end, 16), self.frame(start, end, 16, marker=True))

    def test_toolbar_cannot_create_or_hide_a_dark_seam(self):
        normal = self.frame(360, 361, 0, toolbar=True)
        stripe = self.frame(360, 361, 0, toolbar=True, seam=True)
        self.assertTrue((normal[:,13] > .55).all())
        self.assertTrue((stripe[:,13] < .55).all())

    def test_unwanted_local_spill_and_video_tint_fail(self):
        for name in ("visual-spill", "visual-restored", "visual-room", "visual-room-normal",
                     "visual-normal-dark", "visual-immersive-dark", "visual-normal-restored"):
            bad = self.samples[name].copy()
            bad[1, 2] += 16
            with self.subTest(name=name), patch.dict(self.samples, {name: bad}):
                self.assertFalse(self.check())
        self.samples["visual-spill"][0, 4] -= 20
        self.assertFalse(self.check())

    def test_exposure_drift_and_missing_mode_change_fail(self):
        for name, other in (("visual-room", "visual-room-normal"),
                            ("visual-immersive-dark", "visual-normal-dark"),
                            ("visual-normal-full", "visual-clean"),
                            ("visual-immersive-full", "visual-spill"),
                            ("visual-normal-restored", "visual-immersive-dark")):
            with self.subTest(name=name), patch.dict(self.samples, {name: self.samples[other]}):
                self.assertFalse(self.check())

    def test_a_wash_in_shadows_or_a_black_rim_fails(self):
        arc = self.samples["visual-room"].copy()
        arc[1,17:20] = [39,16,71]
        with patch.dict(self.samples, {"visual-room": arc}):
            self.assertFalse(self.check())
        for name, rgb in (("visual-clean", (60, 60, 60)), ("visual-room", (7, 30, 9))):
            broken = self.samples[name].copy()
            broken[0,10:13] = rgb
            with self.subTest(name=name), patch.dict(self.samples, {name: broken}):
                self.assertFalse(self.check())
        self.samples["visual-normal-dark"][1,13] = .18
        self.assertFalse(self.check())

    def test_a_coloured_halo_without_room_light_fails(self):
        broken = self.samples["visual-immersive-dark"].copy()
        broken[:,2] = 60
        broken[:,7:10] = 12
        with patch.dict(self.samples, {"visual-immersive-dark": broken}):
            self.assertFalse(self.check())

    def test_immersive_feather_preserves_light_and_dark_surfaces(self):
        self.assertEqual(self.samples["visual-spill"][:,14:17].tolist(), [[150,136,128], [28,24,45]])
        for name in ("visual-both", "visual-spill-outward", "visual-room", "visual-room-outward",
                     "visual-room-normal", "visual-room-normal-outward"):
            for side, delta in ((0, (-8,-8,-8)), (1, (20,20,20)), (1, (0,0,12))):
                broken = self.samples[name].copy()
                broken[side,14:17] += delta
                with self.subTest(name=name, side=side, delta=delta), patch.dict(self.samples, {name: broken}):
                    self.assertFalse(self.check())
        with patch.dict(self.samples, {"visual-room-outward": self.samples["visual-room-bare"]}):
            self.assertFalse(self.check())


class SceneTests(unittest.TestCase):
    def test_black_movie_and_reversed_sides_fail_even_with_coloured_scenery(self):
        from PIL import Image
        emu = SimpleNamespace(adb=["adb"], shell=Mock(return_value="com.abplayer.vr/test"))
        for left, right, visible in (("black", "black", False), ("blue", "red", False), ("red", "blue", True)):
            frame = Image.new("RGB", (256, 256), "black")
            frame.paste("red", (50, 50, 75, 206))
            frame.paste("blue", (181, 50, 206, 206))
            frame.paste(left, (78, 100, 128, 155))
            frame.paste(right, (128, 100, 178, 155))
            data = BytesIO()
            frame.save(data, "PNG")
            with patch("pico_replay.subprocess.check_output", return_value=data.getvalue()):
                for name in ("scene-mist-meadow-wheat", "depth-meadow", "depth-passthrough"):
                    with self.subTest(name=name, left=left):
                        self.assertEqual(Emulator.check_video(emu, name, {}), visible)


class TourSafetyTests(unittest.TestCase):
    def test_reverse_never_replaces_or_removes_another_mapping(self):
        run = Mock(side_effect=["", "device tcp:18791 tcp:12345"])
        with ExitStack() as stack:
            FixturePorts(run).bind_port(stack, "tcp:18791", "tcp:45678")
        self.assertEqual(run.call_args_list, [call("reverse", "--no-rebind", "tcp:18791", "tcp:45678"),
                                              call("reverse", "--list")])

    def test_wrong_model_or_busy_player_stops_before_launch(self):
        args = SimpleNamespace(adb="adb", serial="emulator-5582", visual_tour=True, light_status=False, stayon=False)
        for responses in ((b"", b"other\nother"), (b"", b"swan_x86_64\npico_spaceos_emulator_x86_64", b"987")):
            with patch("pico_xr_check.subprocess.run",
                       side_effect=[SimpleNamespace(returncode=0, stdout=v) for v in responses]) as adb:
                with self.assertRaises(RuntimeError):
                    pico_xr_check.run(args)
                for c in adb.call_args_list:
                    self.assertEqual(c.args[0][:3], ["adb", "-s", args.serial])
                    self.assertNotIn("am start", " ".join(c.args[0]))

    def test_light_status_filters_on_device_and_never_restarts(self):
        front = pico_xr_check.PACKAGE + "/activity"
        for room, spill, expected in ((True, False, 0), (False, True, 0), (False, False, 2), (True, True, 1)):
            line = f"[ABPLight] meshVideo=True room={room} spill={spill} status=fallback:permission"
            shell = Mock(side_effect=["432", front, line, "432", front])
            self.assertEqual(pico_xr_check.light_status(shell, "focus")[0], expected)
            self.assertIn("--pid=432 -s Unity:I | grep -F '[ABPLight]'", shell.call_args_list[2].args[0])
            self.assertTrue(all(c.args[0].startswith(("pidof ", "focus", "logcat ")) for c in shell.call_args_list))
        shell = Mock(side_effect=["432", front, line, "765"])
        self.assertEqual(pico_xr_check.light_status(shell, "focus")[0], 2)

    def test_tour_defers_to_space_confirmation_or_sleep(self):
        args = SimpleNamespace(adb="adb", serial="emulator-5582", visual_tour=True, light_status=False, stayon=False)
        for foreground, power in ((pico_xr_check.ROOM, "Awake"), (pico_xr_check.HOME, "Asleep")):
            replies = ("", "swan_x86_64\npico_spaceos_emulator_x86_64", "", foreground, "mWakefulness=" + power)
            with patch("pico_xr_check.subprocess.run",
                       side_effect=[SimpleNamespace(returncode=0, stdout=s.encode()) for s in replies]) as adb:
                self.assertEqual(pico_xr_check.run(args)[0], 2)
                self.assertTrue(all(c.args[0][-1].startswith(("wait-for-device", "getprop ", "pidof ", "dumpsys "))
                                    for c in adb.call_args_list))


class PlayerProcessTests(unittest.TestCase):
    def read_pid(self, *values, expected=None):
        emu = Mock()
        emu.shell.side_effect = values
        with patch("pico_replay.time.sleep"):
            return Emulator.pid(emu, expected)

    def test_empty_reply_never_means_idle(self):
        self.assertEqual(self.read_pid("", "17519"), "17519")
        self.assertEqual(self.read_pid("absent"), "")
        with self.assertRaises(TransportLost):
            self.read_pid("", "", "")

    def test_confirm_exit_but_never_hide_process_change(self):
        self.assertEqual(self.read_pid("absent", "45", expected="45"), "45")
        self.assertEqual(self.read_pid("46", expected="45"), "46")
        self.assertEqual(self.read_pid("absent", "absent", "absent", expected="45"), "")
        with self.assertRaisesRegex(RuntimeError, "Ambiguous"):
            self.read_pid("45 46", expected="45")


class RestartFixtureTests(unittest.TestCase):
    def setUp(self):
        self.emu = Mock()
        self.media = Path("fixture")
        self.writer = call(self.media, "wave2-live", True)
        self.reader = call(self.media, "wave2-repeat", True)

    def repeat(self, *results, live_passed=False):
        self.emu.replay.side_effect = results
        with redirect_stdout(StringIO()):
            return run_preset(self.emu, self.media, "wave2-repeat", True, live_passed=live_passed)

    def test_standalone_repeat_writes_a_fresh_preference(self):
        self.assertTrue(self.repeat(True, True))
        self.assertEqual(self.emu.replay.call_args_list, [self.writer, self.reader])

    def test_explicit_live_is_not_run_twice(self):
        self.assertTrue(self.repeat(True, live_passed=True))
        self.assertEqual(self.emu.replay.call_args_list, [self.reader])

    def test_failed_writer_never_reads_stale_state(self):
        with self.assertRaisesRegex(RuntimeError, "wave2-live"):
            self.repeat(False)
        self.assertEqual(self.emu.replay.call_args_list, [self.writer])

    def test_disconnected_reader_repeats_both_processes(self):
        self.assertTrue(self.repeat(TransportLost(), True, True, live_passed=True))
        self.assertEqual(self.emu.replay.call_args_list, [self.reader, self.writer, self.reader])

    def test_second_disconnect_propagates(self):
        with self.assertRaises(TransportLost):
            self.repeat(True, TransportLost(), TransportLost())
        self.assertEqual(self.emu.replay.call_args_list, [self.writer, self.reader, self.writer])

    def test_ordinary_failure_is_not_retried(self):
        self.assertFalse(self.repeat(True, False))
        self.assertEqual(self.emu.replay.call_args_list, [self.writer, self.reader])


if __name__ == "__main__":
    unittest.main()
