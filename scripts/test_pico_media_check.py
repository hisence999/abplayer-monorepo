"""Offline checks. Run python -B scripts/test_pico_media_check.py. No device or encoder required."""
from contextlib import redirect_stdout
from io import BytesIO, StringIO
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pico_media_check as media


SERIAL = "emulator-5582"
DEVICES = (SERIAL + " device product:swan model:swan_x86_64 "
           "device:pico_spaceos_emulator_x86_64 transport_id:2\r\n")


def metrics(case):
    name, w, h, *_ = case
    layout = 2 if name.endswith("tb") else int(name.endswith("sbs"))
    transfer, shader = media.HDR.get(name, ("", "3", "SDR"))[1:]
    output = "3840x2160" if name == "8k24" else f"{w}x{h}"
    log = (f"I/PicoVideo(42): id=0 route=vulkan decoder=test source={w}x{h} layout={layout} "
           f"output={output} packing={2 if layout else 1} sourceTransfer={transfer} "
           f"shader={shader} swapHz=22.0 sourceHz=21.0\r\n")
    if name.startswith("vr"):
        log += f"I/Unity (42): [PICO video] Vulkan panorama v=7 {w}x{h} Equirect{name[2:5]} layout={layout}\r\n"
    if name in media.TRACKS:
        log += ("channels=1 sampleRate=44100 external=true" if name == "external-vtt"
                else "channels=2 sampleRate=48000 external=false") + "\r\naudioAdvancing=true\r\nsubtitleCue=true\r\n"
    return log


def bars(colors):
    return b"".join(bytes(255 if c & i else 0 for i in (1, 2, 4)) * 48 for c in colors) * 72


def mirror(colors, flip=False, cropped=False):
    def row(level):
        line = b"".join(bytes(level if c & i else 0 for i in (1, 2, 4)) * 24 for c in colors * 2)
        return line + line[:144] if cropped else bytes(72) + line + bytes(72)
    top, bottom = row(255), row(158)
    if flip:
        top, bottom = bottom, top
    border = bytes(192 * 3 * 16)
    return border + top * 32 + bottom * 32 + border


class SmokeTests(unittest.TestCase):
    def test_pico_video_contract(self):
        plugins = Path(__file__).resolve().parents[1] / "quest-apk/Assets/Plugins/Android"
        video = (plugins / "VideoOutput.java").read_text(encoding="utf-8")
        shader = (plugins / "ABPlayerMedia3~/FlatVideo.frag").read_text(encoding="utf-8")
        # The compatibility budget must not cap real hardware or the 360 mesh.
        self.assertIn("input.reducedPicoRgb || (picoPanoramaVersion == 0 && bridge.IsPicoEmulator())", video)
        self.assertIn("HardwareBuffer.isSupported(", video)
        self.assertIn("reducePicoRgb(input, targetW, targetH", video)
        self.assertIn("reducePicoRgb(input, lighting.width, lighting.height", video)
        # Wrap eye-local UV after disparity. Wrapping after packing leaks the opposite eye.
        self.assertIn("picoMode && output == 1 && projection == 2", video)
        wrap = shader.index("sampleUV.x = fract(sampleUV.x)")
        self.assertLess(shader.index("sampleUV.x += (0.5-eye)"), wrap)
        self.assertLess(wrap, shader.index("baseUV = eyeMin + clamp(sampleUV"))

    def test_target(self):
        self.assertTrue(media.swan(SERIAL, DEVICES))
        for serial, listing in [("Swan", DEVICES.replace(SERIAL, "Swan")), ("emulator-5584", DEVICES),
                                (SERIAL, DEVICES.replace("device ", "offline ")),
                                (SERIAL, DEVICES.replace("swan_x86_64", "Space_Pro"))]:
            self.assertFalse(media.swan(serial, listing))

    def test_range(self):
        for value, expected in [(None, (0, 8)), ("bytes=3-", (3, 8)), ("bytes=-3", (5, 8)),
                                ("bytes=2-2", (2, 3)), ("bytes=0-19", (0, 8))]:
            self.assertEqual(media.byte_range(value, 8), expected)
        for value in ("bytes=-", "bytes=-0", "bytes=8-", "bytes=1-0", "bytes=1-2,4-5", "../"):
            with self.assertRaises(ValueError):
                media.byte_range(value, 8)

    def test_loopback_handler(self):
        server = SimpleNamespace(clips={"/a.vtt": b"WEBVTT"}, fetched=set())
        for method, path, start, status, data in [
                ("HEAD", "/a.vtt", 2, 206, b""), ("GET", "/a.vtt", 6, 416, b""),
                ("GET", "/a.vtt", 2, 206, b"BVTT"), ("GET", "/missing", 1, 404, None)]:
            request = BytesIO(f"{method} {path} HTTP/1.0\r\nRange: bytes={start}-\r\n\r\n".encode())
            response = BytesIO()
            conn = SimpleNamespace(makefile=lambda *_: request, sendall=response.write)
            server.fetched.clear()
            media.Video(conn, ("127.0.0.1", 1), server)
            header, body = response.getvalue().split(b"\r\n\r\n", 1)
            self.assertIn(f" {status} ".encode(), header)
            if status == 206:
                self.assertIn(b"Content-Range: bytes 2-5/6", header)
                self.assertIn(b"Content-Type: text/vtt", header)
            if data is not None:
                self.assertEqual(body, data)
            self.assertEqual(bool(server.fetched), bool(data))

    def test_session_metrics(self):
        for case in media.CASES + media.STRESS + media.EXTENDED:
            name, *_, colors, _ = case
            log = metrics(case)
            with self.subTest(case=name):
                self.assertTrue(media.stats(log, case))
                self.assertIsNone(media.stats(log.replace("output=", "output=1024x1024 "), case))
                for key in ("route", "layout", "packing", "sourceHz", "swapHz"):
                    self.assertIsNone(media.stats(log.replace(key + "=", "bad="), case))
                if name.startswith("vr"):
                    self.assertIsNone(media.stats(log.replace("Equirect", "Flat"), case))
                if name in media.HDR:
                    self.assertIsNone(media.stats(log.replace("sourceTransfer", "oldTransfer"), case))
                    self.assertEqual(len(media.hdr_yuv(colors, name == "hdr10")), 24 * 16 * 3)
                if name in media.TRACKS:
                    for key in ("channels", "sampleRate", "external", "audioAdvancing", "subtitleCue"):
                        self.assertIsNone(media.stats(log.replace(key, "bad"), case))
                self.assertTrue(media.bars_visible(bars(colors), colors)[0])
                self.assertEqual(media.eye_order(bars(colors), colors), "left-pattern")
                self.assertEqual(media.eye_order(bars(colors[::-1]), colors), "right-pattern")
                for blank in (bytes(144 * 72 * 3), b"\xff" * 144 * 72 * 3):
                    self.assertFalse(media.bars_visible(blank, colors)[0])
                    self.assertFalse(media.eye_order(blank, colors))

    def test_markers(self):
        for case in media.CASES + media.STRESS + media.EXTENDED:
            name, *_, colors, _ = case
            with self.subTest(case=name):
                self.assertTrue(media.geometry(mirror(colors), case)[0])
                self.assertFalse(media.geometry(mirror(colors, flip=True), case)[0])
                self.assertEqual(media.geometry(mirror(colors[::-1]), case)[0], name.endswith(("sbs", "tb")))
                self.assertEqual(media.geometry(mirror(colors, cropped=True), case)[0], name.startswith("vr"))

    def test_cleanup(self):
        # Every command is intercepted. Exercise the actual finally block without
        # opening a socket, interacting with Android, or calling a media tool.
        for running, changed, occupied in [(False, False, False), (True, False, False),
                                           (False, True, False), (False, False, True)]:
            with self.subTest(running=running, changed=changed, occupied=occupied):
                self.exercise_session(running, changed, occupied)

    def exercise_session(self, running, changed, occupied):
        args = SimpleNamespace(serial=SERIAL, adb="mock", ffmpeg="encoder", reuse_running=running,
                               extended=False, stress=False, only=["flat"])
        calls = []
        started = False
        with patch.object(media, "LocalServer") as mock, patch.object(media, "clip", return_value=b"mp4"), \
                patch.object(media.time, "sleep"), redirect_stdout(StringIO()):
            server = mock.return_value.__enter__.return_value

            def run(*cmd, **kwargs):
                nonlocal started
                if cmd[0] == "encoder":
                    return mirror(media.CASES[0][4])
                if cmd[1] == "devices":
                    return DEVICES.encode()
                self.assertEqual(cmd[1:3], ("-s", SERIAL))
                cmd = cmd[3:]
                calls.append(cmd)
                if cmd[:2] == ("shell", "getprop"):
                    return b"x86_64,arm64-v8a\r\n"
                if cmd[:2] == ("shell", "pidof"):
                    if cmd[2] == media.RUNTIME:
                        return b"88"
                    return b"42" if running or started else b""
                if cmd == ("reverse", "--list"):
                    registered = ("reverse", "--no-rebind", media.TCP, media.TCP) in calls
                    return f"swan {media.TCP} {media.TCP}\r\n".encode() if occupied or registered else b""
                if cmd[:2] == ("shell", "date"):
                    return b"123.456\r\n"
                if cmd[:3] == ("shell", "am", "start"):
                    started = True
                    server.fetched.update(server.clips)
                if cmd[0] == "logcat":
                    self.assertIn("123.456", cmd)
                    self.assertIn("--pid=42", cmd)
                    return metrics(media.CASES[0]).encode()
                if cmd[0] == "exec-out" and changed:
                    # Simulate relaunch between the screenshot and the final PID check.
                    started = False
                return b""

            with patch.object(media, "run", side_effect=run):
                if changed or occupied:
                    with self.assertRaisesRegex(RuntimeError, "unstable|existing reverse"):
                        media.check(args)
                else:
                    media.check(args)
        self.assertEqual(("shell", "am", "force-stop", media.APP) in calls, not (running or changed or occupied))
        self.assertEqual(("reverse", "--remove", media.TCP) in calls, not occupied)


if __name__ == "__main__":
    unittest.main()
