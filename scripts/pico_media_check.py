"""Smoke-test an installed ABPlayer on a running PICO swan emulator. No APK or media files written."""
import argparse
from itertools import groupby
import http.server
import re
import secrets
from statistics import median
import struct
import subprocess
import sys
import threading
import time

APP = "com.abplayer.vr"
RUNTIME = "com.pico.xr.openxr_runtime"
PORT = 18770
TCP = f"tcp:{PORT}"
CASES = [
    # title marker, width, height, fps, RGB bit masks, number of bar groups
    ("flat", 1920, 1080, 24, (1, 2, 4), 2),
    ("sbs", 3840, 1080, 24, (6, 5, 3), 4),
    ("vr360-mono", 3840, 1920, 24, (1, 3, 4), 10),
    ("flat-return", 1920, 1080, 24, (6, 2, 5), 2),
    ("vr360-mono-repeat", 3840, 1920, 24, (1, 3, 4), 10),
]
STRESS = [("4k60", 3840, 2160, 60, (3, 2, 5), 2), ("8k24", 7680, 4320, 24, (6, 1, 4), 2)]
EXTENDED = [
    ("tb", 1920, 2160, 24, (3, 1, 6), 2),
    ("vr180-sbs", 3840, 1920, 24, (5, 6, 4), 12),
    ("vr360-tb", 3072, 3072, 24, (1, 2, 6), 10),
    ("aac-srt", 1280, 720, 30, (3, 4, 5), 2),
    ("external-vtt", 1280, 720, 30, (2, 6, 1), 2),
    ("hdr10", 1920, 1080, 24, (1, 4, 3), 2),
    ("hlg", 1920, 1080, 24, (6, 2, 5), 2),
]
TRACKS = {"aac-srt": "srt", "external-vtt": "vtt"}
HDR = {"hdr10": ("smpte2084", "6", "PQ"), "hlg": ("arib-std-b67", "7", "HLG")}
MUX = ("-movflags", "frag_keyframe+empty_moov+default_base_moof", "-f", "mp4", "pipe:1")


def run(*args, data=None, missing=False, timeout=20):
    result = subprocess.run(args, input=data, capture_output=True, timeout=timeout)
    if result.returncode and not (missing and result.returncode == 1 and not result.stderr and not result.stdout):
        raise RuntimeError(result.stderr.decode(errors="replace")[:300] or f"{args[0]} exited {result.returncode}")
    return result.stdout


def hdr_yuv(colors, pq, markers=False):
    # Limited-range 10-bit BT.2020 non-constant luminance. Nominal diffuse white
    # is 203 nits for ST 2084 and a 75% signal for HLG. No optional zscale filter.
    planes = [bytearray() for _ in range(3)]
    for dim in (False, markers):
        n = ((45 if dim else 203) / 10000) ** (2610 / 16384)
        white = ((3424 / 4096 + (2413 / 128) * n) / (1 + (2392 / 128) * n)) ** (2523 / 32) if pq else (.45 if dim else .75)
        y, cb, cr = bytearray(), bytearray(), bytearray()
        for color in colors:
            r, g, b = (white if color & bit else 0 for bit in (1, 2, 4))
            luma = .2627 * r + .678 * g + .0593 * b
            y += struct.pack("<H", round(64 + 876 * luma)) * 8
            cb += struct.pack("<H", round(512 + 896 * (b - luma) / 1.8814)) * 4
            cr += struct.pack("<H", round(512 + 896 * (r - luma) / 1.4746)) * 4
        for out, half in zip(planes, (y * 8, cb * 4, cr * 4)):
            out.extend(half)
    return b"".join(planes)


def clip(ffmpeg, case, markers=False):
    name, w, h, fps, colors, repeats = case
    palette = ("", "red", "lime", "yellow", "blue", "magenta", "cyan")
    # Opposite colour orders distinguish the two views without requiring a specific mirror eye.
    rows = [colors * repeats]
    if name.endswith("tb"):
        rows.append(colors[::-1] * repeats)
    elif name.endswith("sbs"):
        rows = [(colors * (repeats // 2)) + (colors[::-1] * (repeats // 2))]
    bars = ",".join(f"drawbox=x={8*i}:y={16*j}:w=8:h=16:c={palette[c]}:t=fill"
                    for j, row in enumerate(rows) for i, c in enumerate(row))
    size = f"{24*repeats}x{16*len(rows)}"
    if markers:
        # Darken the bottom of EACH encoded eye. Keep the original hues for the visibility test.
        dim = ["0x" + "".join("99" if c & i else "00" for i in (1, 2, 4)) for c in range(7)]
        bars += "".join(f",drawbox=x={8*i}:y={16*j+8}:w=8:h=8:c={dim[c]}:t=fill"
                        for j, row in enumerate(rows) for i, c in enumerate(row))
    source = ["-f", "lavfi", "-i", f"color=black:s={size}:r={fps}:d=12,{bars}"]
    data = None
    audio = ["-an"]
    if name in TRACKS:
        audio = ["-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:d=12",
                 "-af", "volume=0.01", "-ac", "2", "-c:a", "aac"]
    video = ["-pix_fmt", "yuv420p"]
    filters = f"scale={w}:{h}:flags=neighbor,setsar=1"
    encoder = "log-level=error:pools=6:frame-threads=3"
    if name in HDR:
        transfer = HDR[name][0]
        data = hdr_yuv(rows[0], name == "hdr10", markers) * (12 * fps)
        source = ["-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-s", size, "-r", str(fps), "-i", "pipe:0"]
        video = ["-pix_fmt", "yuv420p10le", "-color_primaries", "bt2020", "-colorspace", "bt2020nc",
                 "-color_trc", transfer]
        filters += f",setparams=color_primaries=bt2020:color_trc={transfer}:colorspace=bt2020nc"
        encoder += f":colorprim=9:transfer={16 if name == 'hdr10' else 18}:colormatrix=9"
        if name == "hdr10":
            encoder += ":master-display=G(8500,39850)B(6550,2300)R(35400,14600)WP(15635,16450)L(10000000,1):max-cll=203,100"
    return run(ffmpeg, "-nostdin", "-v", "error", *source, *audio, "-vf", filters,
               "-c:v", "libx265", "-preset", "ultrafast", *video, "-g", str(fps),
               "-x265-params", encoder, "-tag:v", "hvc1", *MUX, data=data, timeout=240)


def sidecars(ffmpeg, name):
    files = {}
    if name in TRACKS:
        srt = "1\n00:00:00,100 --> 00:00:10,000\nABPlayer SRT\n\n"
        vtt = "WEBVTT\n\n00:00:00.100 --> 00:00:10.000\nABPlayer VTT\n\n"
        files["subs"] = (TRACKS[name], (srt if name == "aac-srt" else vtt).encode())
    if name == "external-vtt":
        files["audio_url"] = ("m4a", run(ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                                       "sine=frequency=660:sample_rate=44100:d=12", "-af", "volume=0.01",
                                       "-ac", "1", "-c:a", "aac", *MUX))
    return files


def byte_range(header, size):
    if header is None:
        return 0, size
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if not match or not any(match.groups()):
        raise ValueError
    left, right = match.groups()
    start = int(left) if left else max(0, size - int(right))
    end = min(size, int(right) + 1) if left and right else size
    if start >= end:
        raise ValueError
    return start, end


class LocalServer(http.server.ThreadingHTTPServer):
    allow_reuse_address = False


class Video(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_HEAD(self):
        data = self.server.clips.get(self.path)
        if not data:
            self.send_error(404)
            return
        header = self.headers.get("Range")
        try:
            start, end = byte_range(header, len(data))
        except ValueError:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(data)}")
            self.end_headers()
            return
        self.send_response(206 if header else 200)
        if header:
            self.send_header("Content-Range", f"bytes {start}-{end-1}/{len(data)}")
        self.send_header("Accept-Ranges", "bytes")
        mime = {"m4a": "audio/mp4", "vtt": "text/vtt", "srt": "application/x-subrip"}
        self.send_header("Content-Type", mime.get(self.path.rsplit(".", 1)[-1], "video/mp4"))
        self.send_header("Content-Length", str(end - start))
        self.end_headers()
        if self.command == "GET":
            self.server.fetched.add(self.path)
            try:
                self.wfile.write(memoryview(data)[start:end])
            except ConnectionError:
                pass  # Media3 can cancel an in-flight read on a switch.

    do_GET = do_HEAD


def swan(serial, devices):
    if not re.fullmatch(r"emulator-\d+", serial):
        return False
    required = {"product:swan", "model:swan_x86_64", "device:pico_spaceos_emulator_x86_64"}
    return any(parts[:2] == [serial, "device"] and required.issubset(parts)
               for parts in map(str.split, devices.splitlines()))


def stats(log, case):
    name, w, h, _, _, _ = case
    layout = 2 if name.endswith("tb") else int(name.endswith("sbs"))
    projection = re.match(r"vr(180|360)", name)
    # Only the swan flat mirror caps display buffers at a 4K pixel budget.
    scale = 1 if projection else min(1, (3840 * 2160 / (w * h)) ** .5)
    expected = f"{int(w * scale) & ~1}x{int(h * scale) & ~1}"
    if projection and not re.search(fr"Vulkan panorama v=\d+ {w}x{h} Equirect{projection[1]} layout={layout}\b", log):
        return None
    if name in TRACKS:
        audio = "channels=1 sampleRate=44100 external=true" if name == "external-vtt" else "channels=2 sampleRate=48000 external=false"
        if any(token not in log for token in (audio, "audioAdvancing=true", "subtitleCue=true")):
            return None
    for row in reversed(log.splitlines()):
        if "PicoVideo" not in row or "route=vulkan" not in row:
            continue
        fields = dict(re.findall(r"(\w+)=([\w.]+)", row))
        if name in HDR and (fields.get("sourceTransfer") != HDR[name][1] or
                            fields.get("shader") not in ("SDR", HDR[name][2])):
            continue
        if (fields.get("source") == f"{w}x{h}" and fields.get("layout") == str(layout)
                and fields.get("packing") == ("2" if layout else "1") and fields.get("output") == expected
                and float(fields.get("sourceHz", 0)) > 0 and float(fields.get("swapHz", 0)) > 0):
            return fields


def color_masks(rgb):
    for r, g, b in zip(rgb[::3], rgb[1::3], rgb[2::3]):
        peak = max(r, g, b)
        if peak >= 90 and min(r, g, b) < peak * .48:
            yield (r > peak * .6) + 2 * (g > peak * .6) + 4 * (b > peak * .6)
        else:
            yield 0


def eye_order(rgb, colors):
    # screencap may mirror only one eye. Identify which pattern appeared, without
    # inferring that the other eye, or the headset's physical eye ordering, passed.
    votes = [0, 0]
    pixels = list(color_masks(rgb))
    for start in range(0, len(pixels), 144):
        row = [c for c, group in groupby(pixels[start:start+144])
               if c in colors and len(list(group)) >= 3]
        for a, b, c in zip(row, row[1:], row[2:]):
            if len({a, b, c}) == 3:
                votes[(colors.index(b) - colors.index(a)) % 3 - 1] += 1
    return "+".join(eye for eye, count in zip(("left-pattern", "right-pattern"), votes)
                    if count >= max(5, max(votes) // 3))


def bars_visible(rgb, colors):
    if not rgb or len(rgb) % 3:
        return False, []
    counts = [0] * 8
    for mask in color_masks(rgb):
        counts[mask] += 1
    ratios = [round(300 * counts[c] / len(rgb), 1) for c in colors]
    return min(ratios) >= 1 and sum(ratios) >= 7, ratios


def center(rgb):
    # Keep the same 144x72 centre crop as the original black-screen check.
    return b"".join(rgb[(192*y+24)*3:(192*y+168)*3] for y in range(12, 84))


def geometry(rgb, case):
    """Measure the mirrored viewport only. Panoramas intentionally show a crop."""
    name, _, _, _, colors, _ = case
    stereo = name.endswith(("sbs", "tb"))
    pano = name.startswith("vr")
    if len(rgb) != 192 * 96 * 3:
        return False, "", "bad screenshot size"
    order = eye_order(center(rgb), colors)
    mask = list(color_masks(rgb))
    rows = []
    for y in range(96):
        x, runs = 0, []
        for hue, group in groupby(mask[y*192:(y+1)*192]):
            span = len(list(group))
            if hue in colors and span >= 3:
                runs.append((x, x + span, hue))
            x += span
        if len({c for _, _, c in runs}) == 3:
            rows.append((y, runs))
    if len(rows) < 8:
        return False, order, f"too few complete rows={len(rows)}"

    # Compare identical hues across the two halves. The colour transfer and display
    # exposure can change absolute values, but must preserve the brightness ordering.
    def levels(section):
        values = {c: [] for c in colors}
        for y, runs in section:
            for start, end, hue in runs:
                pos = (y * 192 + (start + end) // 2) * 3
                values[hue].append(max(rgb[pos:pos+3]))
        return [median(values[c]) for c in colors]

    quarter = len(rows) // 4
    contrast = round(median(a - b for a, b in zip(levels(rows[:quarter]), levels(rows[-quarter:]))))
    left = round(median(r[0][0] for _, r in rows))
    right = round(median(r[-1][1] for _, r in rows))
    top, bottom = rows[0][0], rows[-1][0] + 1
    edge = left <= 1 or right >= 191 or top <= 1 or bottom >= 95
    # Flat clips have two full triplets per eye. Accept unoccluded rows even if
    # controls cover part of the screen. A panorama has a variable field of view.
    intact = sum(len(r) >= 6 for _, r in rows)
    detail = (f"pattern={order} yDelta={contrast} box={left},{top}-{right},{bottom} "
              f"edge={edge} sixBars={intact}/{len(rows)}")
    good = (bool(order) and (stereo or order == "left-pattern") and contrast >= 10
            and (pano or (intact >= 4 and not edge)))
    return good, order, detail


def check(args):
    if not swan(args.serial, run(args.adb, "devices", "-l").decode()):
        raise RuntimeError("Expected an online emulator-N with product swan, model swan_x86_64 and PICO emulator device")

    def adb(*cmd, missing=False):
        return run(args.adb, "-s", args.serial, *cmd, missing=missing).decode(errors="replace").strip()

    def pid(package):
        return adb("shell", "pidof", package, missing=True)

    def forwarded():
        return any(line.split()[-2:] == [TCP, TCP] for line in adb("reverse", "--list").splitlines())

    if "x86_64" not in adb("shell", "getprop", "ro.product.cpu.abilist").split(","):
        raise RuntimeError("Expected x86_64 in the emulator ABI list")
    if pid(APP) and not args.reuse_running:
        raise RuntimeError("ABPlayer is running. --reuse-running replaces playback and leaves the app running")
    if any(line.split()[-2:-1] == [TCP] for line in adb("reverse", "--list").splitlines()):
        raise RuntimeError(f"An existing reverse mapping owns {TCP}")
    cases = CASES + (EXTENDED if args.extended else []) + (STRESS if args.stress else [])
    if args.only:
        cases = [case for case in CASES + EXTENDED + STRESS if case[0] in args.only]
    prefix = "/" + secrets.token_hex(10)
    print("Encoding synthetic HEVC bars in memory...", flush=True)
    clips = {}
    for case in cases:
        base = case[0].removesuffix("-repeat")
        if base not in clips:
            clips[base] = clip(args.ffmpeg, case, args.extended)
    extras = {name: sidecars(args.ffmpeg, name) for name, *_ in cases}
    before = current = pid(APP)
    runtime = pid(RUNTIME)
    if before and not args.reuse_running:
        raise RuntimeError("ABPlayer started during encoding, retry with the app idle")
    with LocalServer(("127.0.0.1", PORT), Video) as server:
        server.clips = {f"{prefix}/{name}.mp4": clips[name.removesuffix("-repeat")] for name, *_ in cases}
        server.fetched = set()
        adb("reverse", "--no-rebind", TCP, TCP)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        try:
            worker.start()
            reference_eye = ""
            for case in cases:
                name, _, _, _, colors, _ = case
                path = f"{prefix}/{name}.mp4"
                intent = []
                requested = {path}
                for key, (ext, data) in extras[name].items():
                    uri = f"{prefix}/{name}.{ext}"
                    server.clips[uri] = data
                    requested.add(uri)
                    intent.extend(["--es", key, f"http://127.0.0.1:{PORT}{uri}"])
                # Same PID across warm intents. Scope logcat to a new device-side time before each launch.
                since = adb("shell", "date", "+%s.%N")
                if not re.fullmatch(r"\d+\.\d+", since):
                    raise RuntimeError("Cannot determine Android log timestamp")
                if pid(APP) != current:
                    raise RuntimeError("ABPlayer process changed before launch")
                reply = adb("shell", "am", "start", "-a", "android.intent.action.VIEW",
                            "-d", f"http://127.0.0.1:{PORT}{path}", "--es", "title", f"pico-{name}",
                            *intent, "-t", "video/mp4", "-n", APP + "/com.abplayer.xr.AbPlayerActivity")
                if "Error" in reply or "Exception" in reply:
                    raise RuntimeError(f"Intent rejected: {name}")
                deadline = time.monotonic() + 35
                found, ratios, order, geometry_info = None, [], "", ""
                while time.monotonic() < deadline:
                    time.sleep(.8)
                    app, xr = pid(APP), pid(RUNTIME)
                    current, runtime = current or app, runtime or xr
                    if app != current or xr != runtime:
                        raise RuntimeError(f"{name}: ABPlayer or OpenXR runtime exited/restarted")
                    if not app or not requested.issubset(server.fetched):
                        continue
                    log = adb("logcat", "-d", "-T", since, f"--pid={app}", "-s", "PicoVideo:I", "Unity:I")
                    found = stats(log, case)
                    if not found:
                        continue
                    png = run(args.adb, "-s", args.serial, "exec-out", "screencap", "-p")
                    full = run(args.ffmpeg, "-v", "error", "-i", "pipe:0", "-vf", "scale=192:96",
                              "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1", data=png)
                    rgb = center(full)
                    visible, ratios = bars_visible(rgb, colors)
                    order = eye_order(rgb, colors) if found["layout"] != "0" else "mono"
                    if visible and order:
                        if args.extended:
                            good, pattern, geometry_info = geometry(full, case)
                            if not good:
                                continue
                            if order != "mono":
                                if reference_eye and pattern != reference_eye:
                                    geometry_info += f" expected={reference_eye}"
                                    continue
                                reference_eye = pattern
                        break
                else:
                    missing = [path.rsplit(".", 1)[-1] for path in requested - server.fetched]
                    raise RuntimeError(f"{name}: timeout missing={missing} metrics={bool(found)} bars%={ratios} pattern={order} {geometry_info}")
                if pid(APP) != current or not runtime or pid(RUNTIME) != runtime:
                    raise RuntimeError(f"{name}: unstable ABPlayer/OpenXR processes")
                extra = (f" sourceTransfer={found['sourceTransfer']} codecTransfer={found.get('codecTransfer')} "
                         f"dataSpace={found.get('dataSpace')} shader={found['shader']}") if name in HDR else ""
                print(f"PASS {name} {found['source']} -> {found['output']} layout={found['layout']} {order}{extra} "
                      f"sourceHz={found['sourceHz']} swapHz={found['swapHz']} bars%={ratios} pid={current}/{runtime} {geometry_info}", flush=True)
        finally:
            try:
                if worker.is_alive():
                    server.shutdown()
                if not before and current and current == pid(APP):
                    adb("shell", "am", "force-stop", APP)
            finally:
                if forwarded():
                    adb("reverse", "--remove", TCP)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True, help="explicit emulator serial, e.g. emulator-5582")
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--stress", action="store_true", help="also switch to 4K60 and 8K24 HEVC")
    parser.add_argument("--extended", action="store_true", help="also test TB, stereo VR180/360, audio, subtitles, PQ and HLG")
    parser.add_argument("--only", nargs="+", choices=[case[0] for case in CASES + EXTENDED + STRESS],
                        help="only run selected cases in their normal order")
    parser.add_argument("--reuse-running", action="store_true", help="replace existing playback, leave ABPlayer running")
    try:
        check(parser.parse_args())
    except (RuntimeError, OSError, subprocess.SubprocessError, KeyboardInterrupt) as exc:
        sys.exit(f"FAIL {str(exc) or 'interrupted'}")
