"""Replay ABPlayer on a USB or Wi-Fi ADB Quest using a fresh synthetic stereo clip.

From the Unity project directory, with Python, ffmpeg and adb on PATH:
  python Tools/replay_quest.py --apk Build/ABPlayer-Debug.apk --preset tour --headset-captures

Runs are saved under ABPLAYER_VERIFY_SCRATCH/runs or the system temp folder's abplayer-replay/runs.
Use --out to select a dedicated directory outside the Unity project.

For subsequent runs the APK is already installed. --live sends the signal to the running app.
tour drives the right controller through recenter, panel movement, sizing, discovery, playback, seek and Back.
left and hand exercise the same selection with the left controller and a tracked index pinch.
presentation measures transitions and operates VR180. formats switches through SBS, VR180, mono and top/bottom.
relight records room mesh or fallback status at four brightness and mode settings during playback.
relight-mesh requires a visible scanned room mesh. relight-no-room requires scene permission and a completed lookup with no rooms.
keyboard clicks the search field and types a fixture query through the Quest system IME.
avm opens an ordinary mono movie through a fresh 8770-format ticket in the isolated catalog.
avm-only starts with the spatial service offline and verifies that discovery opens without issuing a ticket.
faults drops tracking during a swipe, interrupts HLS after its first frame, and retries the same URL.
player-contract cycles both decoders and checks authorized requests, stereo switching and rapid pano transitions.
motion covers head and panel movement. blocked-ray passes when the disabled ray fails at hover.
panel-sweep compares a fixed chart across two cover sets and measures both eyes as a room-anchored panel approaches.
Its image measurements use Pillow, NumPy and SciPy. Use --cover-pattern leaves for two different sets.
Each run has a unique media URL, image marker and output folder. The PNGs without a prefix are the
Unity eye camera. headset- PNGs come from the Android display, which can include the local surroundings.
Pillow measures the red left-eye and blue right-eye markers when a headset video frame is captured.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import statistics
import subprocess
import tempfile
import threading
import time
import uuid
from zipfile import ZipFile

from verify_playmode import make_media, serve
from verify_xr_apk import PACKAGE as DEFAULT_PACKAGE, manifest_tree

PRIVATE = "files/abplayer-replay"
PORT = "tcp:18791"
AVM_PORT = "tcp:18792"


@contextmanager
def replay_media(directory, keep, *, unique=False):
    if os.name != "nt" and not keep:
        with tempfile.TemporaryDirectory(dir=directory, prefix="media-") as temporary:
            yield Path(temporary)
        return
    folder = ("media-" + uuid.uuid4().hex) if unique else "media"
    media = directory / folder
    media.mkdir()
    try:
        yield media
    finally:
        if not keep:
            if media.resolve() != directory.resolve() / folder:
                raise ValueError(f"Unexpected replay media directory: {media}")
            recycle = ("$ErrorActionPreference='Stop'; Add-Type -AssemblyName Microsoft.VisualBasic; "
                       "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory("
                       "$env:ABPLAYER_REPLAY_MEDIA, 'OnlyErrorDialogs', 'SendToRecycleBin', 'ThrowException')")
            subprocess.run(["pwsh", "-NoProfile", "-Command", recycle], check=True,
                           env=dict(os.environ, ABPLAYER_REPLAY_MEDIA=str(media.resolve())))


def complete_png(data):
    return data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82")


def has_display_content(path):
    from PIL import Image
    with Image.open(path) as capture:
        sample = capture.convert("L").resize((96, 54))
        low, high = sample.getextrema()
        return high - low > 15


def stereo_markers(path):
    from PIL import Image
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        rgb.thumbnail((1024, 600))
        eyes = []
        for eye in range(2):
            half = rgb.width // 2
            panel = rgb.crop((eye * half, 0, (eye + 1) * half, rgb.height))
            pixels = panel.get_flattened_data() if hasattr(panel, "get_flattened_data") else panel.getdata()
            red = sum(r > 130 and r > g * 1.7 and r > b * 1.7 for r, g, b in pixels)
            blue = sum(b > 110 and b > g * 1.55 and b > r * 1.65 for r, g, b in pixels)
            eyes.append({"red": red, "blue": blue})
    left, right = eyes
    mono = all(min(e["red"], e["blue"]) > 80 for e in eyes) and all(min(left[c], right[c]) > .65 * max(left[c], right[c]) for c in ("red", "blue"))
    return {"left": left, "right": right, "bothEyesSeeBothColors": mono, "leftRedRightBlue": left["red"] > max(80, right["red"] * 1.6)
            and right["blue"] > max(80, left["blue"] * 1.6)}


def panel_chart(png, views=2):
    """Measure the center card in each OS eye using its magenta frame."""
    import numpy as np
    from PIL import Image, ImageFilter
    from scipy.ndimage import find_objects, label
    image = Image.open(io.BytesIO(png)).convert("RGB")
    eyes = []
    for side in range(views):
        half = image.width // views
        rgb = np.asarray(image.crop((side * half, 0, (side + 1) * half, image.height)))
        r, g, b = rgb[::3, ::3].astype(np.int16).transpose(2, 0, 1)
        components, count = label((r > 110) & (b > 85) & (g * 1.65 < np.minimum(r, b)))
        if not count: return None
        region = find_objects(components)[np.bincount(components.ravel())[1:].argmax()]
        y0, y1, x0, x1 = region[0].start * 3, region[0].stop * 3, region[1].start * 3, region[1].stop * 3
        if x1-x0 < 55 or y1-y0 < 30: return None
        chart = Image.fromarray(rgb[y0+(y1-y0)//3:y1-(y1-y0)//3, x0+(x1-x0)//4:x1-(x1-x0)//4]).convert("L")
        def edge_score(frame):
            # Edge count is fixed. A spread edge has lower squared gradient energy.
            a = np.asarray(frame, dtype=np.float32)
            return float(np.square(np.diff(a, axis=1)).sum(axis=1).mean() / 255**2)
        edge = edge_score(chart)
        if edge < .15 or np.ptp(np.asarray(chart)) < 75: return None
        eyes.append({"width": x1-x0, "edge": round(edge, 3), "blurControl": round(edge_score(chart.filter(ImageFilter.GaussianBlur(1.5))), 3)})
    return eyes


def room_marker(png, views=2):
    import numpy as np
    from PIL import Image
    from scipy.ndimage import label, find_objects
    rgb = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    half = rgb.shape[1] // views
    eyes = []
    for side in range(views):
        r, g, b = rgb[:, side*half:(side+1)*half].astype(np.int16).transpose(2, 0, 1)
        mask = (g > 150) & (r < g*.35) & (b < g*.48)
        components, count = label(mask)
        if not count: return None
        area = np.bincount(components.ravel())[1:]
        index = area.argmax()
        if area[index] < 16: return None
        row, col = find_objects(components)[index]
        eyes.append({"x": ((col.stop+col.start)/2)/half, "y": ((row.stop+row.start)/2)/rgb.shape[0],
                     "width": col.stop-col.start, "height": row.stop-row.start})
    return eyes


def presentation_refresh(result):
    # ABPlayer on Quest 3 targets 90 Hz. Cross-check Unity's eye target against the
    # active app's compositor samples after startup, independently of the FPS numerator.
    eyes = [step["details"] for step in result.get("steps", []) if step["name"] == "xr-eye-target"]
    tail = [sample["refreshHz"] for sample in result.get("appFrameRateSamples", [])[-5:]]
    targets = [eye.get("refreshHz") for eye in eyes]
    supported = bool(eyes) and all(90 in (eye.get("supported") or []) for eye in eyes)
    passed = supported and all(hz is not None and abs(hz - 90) < .1 for hz in targets) and tail == [90] * 5
    return {"targetHz": 90, "targetSupported": supported, "unityHz": targets, "compositorHz": tail, "passed": passed}


def steady_grid_delivery(samples, foreground):
    # Compare a quiet discovery grid to ABPlayer's measured 89–91 FPS at 90 Hz.
    # Keep the first eight one-second samples, including any stalls in that window.
    window = samples[:8]
    fps = [app for app, _ in window]
    median = statistics.median(fps) if fps else None
    slow = sum(app < 90 * .95 for app in fps)
    passed = foreground and len(window) == 8 and all(hz == 90 for _, hz in window) and median >= 89 and slow <= 1
    return {"foreground": foreground, "samples": [{"fps": app, "refreshHz": hz} for app, hz in window],
            "medianFps": median, "secondsBelow95Percent": slow, "passed": passed}


def reconnect(adb, serial):
    try:
        subprocess.run([adb, "connect", serial], capture_output=True, timeout=10)
        state = subprocess.run([adb, "-s", serial, "get-state"], capture_output=True, timeout=5)
        return state.stdout.strip() == b"device"
    except subprocess.TimeoutExpired:
        return False


def package_for_replay(apk, requested):
    if requested and requested != DEFAULT_PACKAGE:
        raise ValueError(f"Expected distribution package {DEFAULT_PACKAGE}")
    if apk:
        with ZipFile(apk) as archive:
            declared = manifest_tree(archive.read("AndroidManifest.xml")).get("package")
        if declared != DEFAULT_PACKAGE:
            raise ValueError(f"The APK declares {declared}, expected {DEFAULT_PACKAGE}")
    return DEFAULT_PACKAGE


def clean_device_run(shell, private_read, run, package):
    if not re.fullmatch("[0-9a-f]{32}", run):
        raise ValueError("Invalid replay directory ID")
    for filename in ("request.new", "request"):
        path = f"{PRIVATE}/{filename}"
        if private_read(path, check=False).stdout.split()[:1] == [run.encode()]:
            shell("run-as", package, "rm", "-f", path)
    runs = f"{PRIVATE}/runs"
    owned = {f"{runs}/{run}"}
    if shell("run-as", package, "test", "-d", runs, check=False).returncode == 0:
        stale = shell("run-as", package, "find", runs, "-mindepth", "1", "-maxdepth", "1", "-type", "d", "-mmin", "+1440")
        owned.update(p for p in stale.stdout.decode().splitlines() if re.fullmatch(re.escape(runs) + "/[0-9a-f]{32}", p))
    for path in sorted(owned):
        shell("run-as", package, "rm", "-rf", path)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--adb", default=shutil.which("adb") or "adb")
    parser.add_argument("--serial", help="ADB serial when more than one headset is connected")
    parser.add_argument("--apk", type=Path, help="install the development build before running")
    parser.add_argument("--package", default=os.environ.get("ABPLAYER_ANDROID_PACKAGE_ID"),
                        help="installed application ID; an APK is identified from its manifest when aapt2 is available")
    parser.add_argument("--preset", choices=["stage3", "tour", "left", "hand", "motion", "presentation", "relight", "relight-mesh", "relight-no-room", "formats", "keyboard", "avm", "avm-only", "faults", "blocked-ray", "panel-sweep", "player-contract", "ui-audit", "guided-audit", "depth-timing",
                        "wave2-live", "wave2-repeat", "wave2-pc", "wave2-parts", "wave2-long", "wave2-seek"], default="tour")
    parser.add_argument("--out", type=Path,
                        default=Path(os.environ.get("ABPLAYER_VERIFY_SCRATCH") or Path(tempfile.gettempdir()) / "abplayer-replay") / "runs",
                        help="external parent folder for per-run PNGs and result.json")
    parser.add_argument("--keep-media", action="store_true", help="keep generated media in the run folder for inspection or recycling")
    parser.add_argument("--headset-captures", action="store_true", help="also request Android display captures when ABPlayer is focused")
    parser.add_argument("--live", action="store_true", help="signal an already running development app; it opens the fixture scene itself")
    parser.add_argument("--keep-open", action="store_true", help="leave the last synthetic scene on the headset after export")
    parser.add_argument("--cover-pattern", choices=("lines", "leaves"), default="lines", help="background covers for the stationary panel-sweep chart")
    args = parser.parse_args()
    args.out = args.out.resolve()
    project = Path(__file__).resolve().parents[1]
    if args.out == project or project in args.out.parents or args.out in project.parents:
        parser.error("--out must be a dedicated directory outside the Unity project")
    package = package_for_replay(args.apk, args.package)
    lines = subprocess.check_output([args.adb, "devices"], text=True).splitlines()[1:]
    devices = [v.split()[0] for v in lines if len(v.split()) >= 2 and v.split()[1] == "device"]
    if len(devices) != 1 and not args.serial:
        parser.error("Specify one connected Quest with --serial. Online device count: " + str(len(devices)))
    serial = args.serial or devices[0]
    if serial not in devices:
        if ":" not in serial:
            parser.error("Selected Quest is offline")
        for _ in range(5):
            if reconnect(args.adb, serial):
                break
            time.sleep(1)
        else:
            parser.error("Selected Quest is offline")
    adb = [args.adb, "-s", serial]
    fixture_endpoints = {}

    def execute(*args, check=True, data=None):
        for attempt in range(3):
            proc = subprocess.run([*adb, *args], input=data, capture_output=True, timeout=120)
            # A USB logcat dump can end with 255 and no diagnostic. Re-read the
            # same bounded PID/time window. Never retry an action or skip errors.
            if args[0] == "logcat" and "-d" in args and proc.returncode == 255 and not proc.stderr and attempt < 2:
                time.sleep(.4)
                continue
            problem = (proc.stderr + proc.stdout[:180]).decode(errors="replace").lower() if proc.returncode else ""
            lost = any(hint in problem for hint in ("device offline", "not found", "transport error", "connection reset", "error: closed"))
            if proc.returncode == 0 or not lost or attempt == 2 or ":" not in serial:
                if check and proc.returncode:
                    raise RuntimeError(f"adb {args[0]} exited {proc.returncode}: {problem[:220]}")
                return proc
            if reconnect(adb[0], serial):
                for port, endpoint in fixture_endpoints.items():
                    subprocess.run([*adb, "reverse", "--no-rebind", port, endpoint], capture_output=True, timeout=12)
            time.sleep(.3)

    def shell(*args, **kw):
        return execute("shell", shlex.join(args), **kw)

    def private_read(path, check=True):
        return execute("exec-out", "run-as", package, "cat", path, check=check)

    def fixture_is_foreground():
        focus = execute("shell", "dumpsys window | grep mCurrentFocus", check=False).stdout
        package_component = (package + "/").encode()
        if package_component in focus:
            return True
        if b"Window{" in focus:
            return False
        # An immersive app can be resumed with no focused 2D Android window.
        resumed = execute("shell", "dumpsys activity activities | grep -E 'topResumedActivity|mResumedActivity'", check=False).stdout
        return package_component in resumed

    if args.apk:
        apk = args.apk.resolve()
        with apk.open("rb") as payload:
            local_hash = hashlib.file_digest(payload, "sha256").hexdigest()
        temporary = "/data/local/tmp/abplayer-install-" + uuid.uuid4().hex + ".apk"
        try:
            # adb on Windows can misinterpret non-ASCII parent paths. Give it the basename.
            subprocess.run([*adb, "push", "-Z", apk.name, temporary], cwd=apk.parent,
                           capture_output=True, timeout=150, check=True)
            if shell("sha256sum", temporary).stdout.decode().split()[0] != local_hash:
                raise RuntimeError("ADB upload checksum differs from the local APK")
            installed = shell("pm", "install", "-r", "-t", temporary)
            if b"Success" not in installed.stdout: raise RuntimeError("Android package manager did not install the APK")
        finally:
            shell("rm", "-f", temporary, check=False)
    shell("run-as", package, "id")
    base = next(p.removeprefix("package:") for p in shell("pm", "path", package).stdout.decode().splitlines()
                if p.endswith("/base.apk"))
    apk_hash = shell("sha256sum", base).stdout.decode().split()[0]
    if args.apk:
        if local_hash != apk_hash:
            raise RuntimeError("Installed and local APK hashes differ")
    activity = shell("cmd", "package", "resolve-activity", "--brief", "-a", "android.intent.action.MAIN",
                     "-c", "android.intent.category.LAUNCHER", package).stdout.decode().strip().splitlines()[-1]
    if not activity.startswith(package + "/"):
        raise SystemExit("Quest launcher activity not found in this APK")
    run = uuid.uuid4().hex
    directory = args.out.resolve() / run
    directory.mkdir(parents=True)
    counts = Counter()
    with replay_media(directory, args.keep_media) as media:
        make_media(media, run, args.preset, args.cover_pattern)
        with serve(media, counts, run, args.preset, role="spatial") as server, serve(media, counts, run, args.preset, role="avm") as avm:
            endpoint = "tcp:" + str(server.server_port)
            execute("reverse", "--no-rebind", PORT, endpoint)
            fixture_endpoints[PORT] = endpoint
            avm_endpoint = "tcp:" + str(avm.server_port)
            try:
                execute("reverse", "--no-rebind", AVM_PORT, avm_endpoint)
            except BaseException:
                execute("reverse", "--remove", PORT, check=False)
                raise
            fixture_endpoints[AVM_PORT] = avm_endpoint
            threading.Thread(target=server.serve_forever, daemon=True).start()
            threading.Thread(target=avm.serve_forever, daemon=True).start()
            try:
                test = execute("shell", "(printf 'GET /__verification/ready HTTP/1.0\\r\\n\\r\\n'; sleep 1) | "
                               "toybox nc -4 -w 3 -W 3 127.0.0.1 18791", check=False)
                if run.encode() not in test.stdout:
                    raise RuntimeError("Quest could not reach this run's synthetic catalog through adb reverse")
                if not args.live:
                    shell("am", "force-stop", package)
                log_start = shell("date", "+%m-%d %H:%M:%S.%3N").stdout.decode().strip()
                if args.headset_captures:
                    shell("input", "keyevent", "KEYCODE_WAKEUP")
                existing_pid = shell("pidof", package, check=False).stdout.decode().strip()
                shell("run-as", package, "mkdir", "-p", PRIVATE)
                shell("run-as", package, "sh", "-c", f"cat > {PRIVATE}/request.new",
                      data=f"{run} {args.preset}{' headset' if args.headset_captures else ''}\n".encode())
                shell("run-as", package, "mv", PRIVATE + "/request.new", PRIVATE + "/request")
                shell("am", "start", "-n", activity)
                remote = f"{PRIVATE}/runs/{run}"
                captured = set()
                seen_process = False
                replay_pid = None
                last_pid_check = 0
                failure = None
                keyboard_sent = False
                ready_since = None
                hardware_enter = False
                keyboard_display = "0"
                keyboard_state = {}
                avm_display = {}
                measured_formats = {}
                acknowledged_video = set()
                display_probes = Counter()
                charts = {}
                depths = {}
                panel_capture_issues = Counter()

                def panel_screenshot():
                    for _ in range(3):
                        png = execute("exec-out", "screencap", "-p", check=False).stdout
                        if complete_png(png): return png
                        panel_capture_issues["truncatedTransfer"] += 1
                    panel_capture_issues["missingFrame"] += 1
                    return None

                end = time.monotonic() + (900 if args.preset == "guided-audit" else 440 if args.preset == "wave2-long" else 280 if args.preset in ("panel-sweep", "ui-audit") else 125)
                next_sample = time.monotonic() + 15
                while time.monotonic() < end:
                    response = private_read(remote + "/result.json", check=False)
                    if response.returncode == 0 and response.stdout.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"{"):
                        break
                    if time.monotonic() - last_pid_check > 2:
                        last_pid_check = time.monotonic()
                        pid = shell("pidof", package, check=False).stdout.strip()
                        if seen_process and not pid:
                            failure = "ABPlayer process exited before publishing the result"
                            break
                        seen_process |= bool(pid)
                        if pid.isdigit():
                            replay_pid = pid.decode()
                        if args.preset == "wave2-long":
                            # An ADB restart can lose the reverse mappings even
                            # when a USB device remains listed as online.
                            listing = execute("reverse", "--list", check=False)
                            if listing.returncode == 0:
                                mappings = listing.stdout.decode(errors="replace").splitlines()
                                for port, endpoint in fixture_endpoints.items():
                                    if not any(m.split()[-2:] == [port, endpoint] for m in mappings):
                                        execute("reverse", "--no-rebind", port, endpoint)
                                        counts["restoredTunnels"] += 1
                            if time.monotonic() >= next_sample:
                                stage = private_read(remote + "/stage", check=False).stdout.decode(errors="replace").strip()
                                print("long replay", stage, "catalogs", counts["spatialCatalogs"],
                                      "streams", counts["localStream"], "tunnels restored", counts["restoredTunnels"], flush=True)
                                next_sample += 30
                                if replay_pid:
                                    dump = execute("logcat", "-b", "main", "-d", "-T", log_start, "--pid=" + replay_pid,
                                                   "-s", "ExoPlayerImplInternal:E", "PlayerAPI:E", check=False).stdout
                                    causes = re.findall(rb"Caused by: ([\w.$]+)|\b(ECONNREFUSED|ECONNRESET|ETIMEDOUT)\b", dump)
                                    if causes:
                                        print("media diagnostics", sorted({(a or b).decode() for a,b in causes}), flush=True)
                    if args.preset == "panel-sweep":
                        name = private_read(remote + "/checkpoint", check=False).stdout.decode(errors="replace").strip()
                        if re.fullmatch(r"chart-[01]-[01]-(away|0|2|5|handle)", name) and name not in charts:
                            samples = []
                            for shot in range(2):
                                png = panel_screenshot()
                                if png is None: continue
                                eyes = panel_chart(png)
                                if eyes:
                                    samples.append(eyes)
                                else:
                                    panel_capture_issues["chartMissingInCompleteImage"] += 1
                                    (directory / f"unreadable-{name}-{shot}.png").write_bytes(png)
                                if shot == 0: (directory / (name + ".png")).write_bytes(png)
                            charts[name] = samples
                            shell("run-as", package, "touch", remote + "/" + name + ".ack")
                        if re.fullmatch(r"depth-[14]-(200|55|39|20|8|back)", name) and name not in depths:
                            png = panel_screenshot()
                            depths[name] = room_marker(png) if png else None
                            if png: (directory / (name + ".png")).write_bytes(png)
                            shell("run-as", package, "touch", remote + "/" + name + ".ack")
                    if args.preset == "keyboard" and not keyboard_sent:
                        stage_now = private_read(remote + "/stage", check=False).stdout.strip()
                        send_query = stage_now == b"quest-keyboard-entry" and not keyboard_sent
                        if send_query:
                            ime = shell("dumpsys", "input_method").stdout.decode(errors="replace")
                            # Bind input to the active editor in this test app and the Quest system IME.
                            current = re.search(r"(?ms)^ *mCurClient=.*?\bmInputShown=", ime)
                            editor = current.group() if current else ""
                            owns_editor = any(package in line for line in editor.splitlines()
                                              if "mCurFocusedWindow=" in line or "packageName=" in line)
                            if replay_pid and re.search(r"\bmPid=" + re.escape(replay_pid) + r"\b",
                                                        "\n".join(line for line in editor.splitlines()
                                                                  if "mCurClient=" in line or "mCurFocusedWindowClient=" in line)):
                                owns_editor = True
                            shown = bool(re.search(r"\bmInputShown=true\b", ime))
                            quest_ime = any("com.oculus." in line and "keyboard" in line.lower() for line in ime.splitlines()
                                            if "mCurId=" in line or "mSelectedMethodId=" in line)
                            keyboard_state = dict(appEditor=owns_editor, shown=shown, questIME=quest_ime)
                            if owns_editor and shown and quest_ime:
                                if ready_since is None:
                                    ready_since = time.monotonic()
                                if send_query and time.monotonic() - ready_since < .4:
                                    continue
                                client = re.search(r"mCurFocusedWindowClient=[^\n]*mSelfReportedDisplayId=(\d+)", editor)
                                keyboard_display = client[1] if client else "0"
                                shell("run-as", package, "touch", remote + "/ime-ready.ack")
                                keyboard_sent = True
                            else:
                                ready_since = None
                    if args.preset == "avm" or (args.preset == "formats" and not args.headset_captures):
                        name = private_read(remote + "/checkpoint", check=False).stdout.decode(errors="replace").strip()
                        if name in {"avm-flat-mono", "video-first-frame", "flat-mono", "flat-tb"} and name not in acknowledged_video:
                            display_probes["checkpoint"] += 1
                            if fixture_is_foreground():
                                display_probes["foreground"] += 1
                                shell("input", "keyevent", "KEYCODE_WAKEUP")
                                data = execute("exec-out", "screencap", "-p", check=False).stdout
                                if not complete_png(data) or not has_display_content(io.BytesIO(data)):
                                    display_probes["blank" if complete_png(data) else "incomplete"] += 1
                                    remote_frame = "/data/local/tmp/abplayer-frame-" + run + ".png"
                                    try:
                                        if shell("screencap", "-p", remote_frame, check=False).returncode == 0:
                                            transfer = subprocess.run([*adb, "pull", remote_frame, "screen.png"], cwd=media,
                                                                      capture_output=True, timeout=20)
                                            if transfer.returncode == 0:
                                                data = (media / "screen.png").read_bytes()
                                    finally:
                                        shell("rm", "-f", remote_frame, check=False)
                                same_step = private_read(remote + "/checkpoint", check=False).stdout.decode(errors="replace").strip() == name
                                if not same_step: display_probes["checkpointChanged"] += 1
                                if same_step and complete_png(data) and has_display_content(io.BytesIO(data)):
                                    display_probes["nonblankCapture"] += 1
                                    measured_formats[name] = stereo_markers(io.BytesIO(data))
                                    if name == "avm-flat-mono":
                                        avm_display = measured_formats[name]
                                    criterion = "bothEyesSeeBothColors" if name in {"avm-flat-mono", "flat-mono"} else "leftRedRightBlue"
                                    if measured_formats[name][criterion]:
                                        (directory / ("headset-" + name + ".png")).write_bytes(data)
                                        acknowledged_video.add(name)
                                        shell("run-as", package, "touch", remote + "/" + name + ".ack")
                    if args.headset_captures:
                        checkpoint = private_read(remote + "/checkpoint", check=False)
                        name = checkpoint.stdout.decode(errors="replace").strip()
                        if checkpoint.returncode == 0 and re.fullmatch(r"[a-z0-9-]+", name) and name not in captured:
                            if name in {"recentered", "play-card-hover", "video-first-frame", "returned-to-grid", "pano-controls", "flat-mono", "flat-tb", "tags-default", "tags-selected", "resize-visible-default", "resize-visible-selected", "resize-visible-cleared", "resize-visible-empty"} or name.startswith(("relight-", "audit-", "issue-")):
                                if fixture_is_foreground():
                                    dest = f"/data/local/tmp/abplayer-{run}-{name}.png"
                                    local = directory / f"headset-{name}.png"
                                    incoming = media / f"headset-{name}.part"
                                    try:
                                        for attempt in range(3):
                                            if not fixture_is_foreground():
                                                break
                                            if shell("screencap", "-p", dest, check=False).returncode == 0:
                                                copy = execute("pull", dest, str(incoming), check=False)
                                                if (copy.returncode == 0 and incoming.is_file() and
                                                        complete_png(incoming.read_bytes()) and has_display_content(incoming)):
                                                    shutil.copyfile(incoming, local)
                                                    break
                                                if attempt == 0:
                                                    shell("input", "keyevent", "KEYCODE_WAKEUP", check=False)
                                            time.sleep(.2)
                                        else:
                                            print("Incomplete headset capture", name, flush=True)
                                    finally:
                                        shell("rm", "-f", dest, check=False)
                                if not (directory / f"headset-{name}.png").is_file():
                                    time.sleep(.2)
                                    continue
                            shell("run-as", package, "touch", remote + "/" + name + ".ack", check=False)
                            captured.add(name)
                    time.sleep(.2)
                else:
                    failure = "No result or foreground replay before timeout"
                if failure:
                    stage = private_read(remote + "/stage", check=False).stdout.decode(errors="replace").strip()
                    if not replay_pid:
                        messages = execute("logcat", "-b", "main", "-d", "-T", log_start,
                                           "-e", "Launch is blocked because", check=False).stdout.decode(errors="replace")
                        reasons = [line.partition("Launch is blocked because:")[2].partition("Caching launch")[0].strip()
                                   for line in messages.splitlines() if package in line and "Launch is blocked because:" in line]
                        if reasons:
                            failure = "Horizon OS blocked the app launch: " + reasons[-1]
                    result = {"run": run, "preset": args.preset, "passed": False, "platform": "Android", "error": failure,
                              "stage": stage if re.fullmatch(r"[a-z0-9-]+", stage) else "startup"}
                else:
                    result = json.loads(response.stdout)
                if result.get("run") != run or result.get("preset") != args.preset:
                    raise RuntimeError("Run identity mismatch")
                result["fixtureRequests"] = dict(counts)
                if args.preset == "panel-sweep":
                    result["coverPattern"] = args.cover_pattern
                    result["panelCaptureIssues"] = dict(panel_capture_issues)
                    result["headsetCharts"] = charts
                    result["headsetDepthMarks"] = depths
                result["apkSHA256"] = apk_hash
                if args.preset == "keyboard":
                    result["systemKeyboard"] = {**keyboard_state, "display": keyboard_display,
                                                "sentFixtureQuery": keyboard_sent, "hardwareEnter": hardware_enter}
                if args.preset == "avm":
                    result["avmMonoDisplay"] = avm_display
                result["launchMode"] = "live" if args.live and existing_pid else "cold"
                if args.live and existing_pid:
                    result["sameProcess"] = existing_pid == replay_pid
                if replay_pid:
                    log = ("logcat", "-b", "main", "-d", "-T", log_start, "--pid=" + replay_pid, "-s")
                    errors = execute(*log, "Unity:E").stdout.decode(errors="replace")
                    result["unityExceptionTypes"] = sorted(set(re.findall(
                        r"\b(?:[A-Za-z_]\w*\.)*(?:[A-Za-z_]\w*)?Exception(?=:)", errors)))
                    if args.preset == "faults":
                        media_log = execute(*log, "ExoPlayerImplInternal:E", "PlayerAPI:I", check=False).stdout.decode(errors="replace")
                        result["mediaErrors"] = sorted(set(re.findall(
                            r"Response code: \d{3}|Caused by: [\w.$]+|decoder_preload_state=[a-z_]+", media_log)))
                    perf = execute(*log, "VrApi:I", check=False).stdout
                    fps = [(int(app), int(hz)) for app, hz in re.findall(rb"\bFPS=(\d+)/(\d+)", perf)]
                    if fps:
                        result["appFrameRateSamples"] = [{"fps": app, "refreshHz": hz} for app, hz in fps[-40:]]
                    if args.preset in ("presentation", "panel-sweep") and result["passed"]:
                        # The replay has returned to discovery and finished its GPU readbacks.
                        time.sleep(1)
                        focused = fixture_is_foreground()
                        since = shell("date", "+%m-%d %H:%M:%S.%3N").stdout.decode().strip()
                        steady_log = ("logcat", "-b", "main", "-d", "-T", since, "--pid=" + replay_pid, "-s", "VrApi:I")
                        steady = []
                        until = time.monotonic() + 12
                        while len(steady) < 8 and time.monotonic() < until:
                            time.sleep(1)
                            data = execute(*steady_log, check=False).stdout
                            steady = [(int(app), int(hz)) for app, hz in re.findall(rb"\bFPS=(\d+)/(\d+)", data)]
                        result["steadyGridDelivery"] = steady_grid_delivery(steady, focused and fixture_is_foreground())
                    records = execute("logcat", "-b", "main", "-d", "--pid=" + replay_pid, "-s", "PlayerAPI:I", check=False).stdout
                    selected = None
                    formats = {}
                    for line in records.decode(errors="replace").splitlines():
                        if "playback_request content_id=" in line or "decoder_switch content_id=" in line:
                            match = re.search(r"content_id=spatial:(probe|pano|mono|tb|startup)-" + run + r"\b", line)
                            selected = match[1] if match else None
                        if selected:
                            sizes = re.search(r"onVideoSizeChanged called videoWidth: (\d+) videoHeight: (\d+)", line)
                            if sizes and int(sizes[1]) and int(sizes[2]):
                                formats.setdefault(selected, set()).add((int(sizes[1]), int(sizes[2])))
                    result["selectedDecoderFormats"] = sorted(formats.get("probe", ()))
                    result["decoderFormatsByClip"] = {key: sorted(value) for key, value in formats.items()}
                for name in shell("run-as", package, "ls", remote, check=False).stdout.decode().splitlines():
                    if not re.fullmatch(r"[a-z0-9-]+\.png", name):
                        continue
                    for attempt in range(3):
                        image = private_read(remote + "/" + name, check=False).stdout
                        if complete_png(image):
                            (directory / name).write_bytes(image)
                            break
                    else:
                        result.setdefault("incompleteCaptures", []).append(name)
                frame_capture = directory / "headset-video-first-frame.png"
                if frame_capture.exists():
                    try:
                        result["displayStereo"] = stereo_markers(frame_capture)
                    except ImportError:
                        result["displayStereo"] = {"error": "Install Pillow to measure the two eye images"}
                format_ok = True
                if args.preset in {"avm", "formats"}:
                    result["displayProbes"] = dict(display_probes)
                if args.preset == "formats" and not args.headset_captures:
                    result["formatDisplays"] = measured_formats
                    format_ok = all(measured_formats.get(name, {}).get(criterion, False) for name, criterion in
                                    (("video-first-frame", "leftRedRightBlue"), ("flat-tb", "leftRedRightBlue"),
                                     ("flat-mono", "bothEyesSeeBothColors")))
                if args.preset == "formats" and args.headset_captures:
                    result["formatDisplays"] = {}
                    for layout, criterion in (("mono", "bothEyesSeeBothColors"), ("tb", "leftRedRightBlue")):
                        screen = directory / f"headset-flat-{layout}.png"
                        measurement = stereo_markers(screen) if screen.is_file() else {}
                        result["formatDisplays"][layout] = measurement
                        format_ok &= bool(measurement.get(criterion))
                fetched = args.preset in {"motion", "keyboard", "guided-audit"} or (counts[".m3u8"] and counts[".ts"])
                if args.preset == "stage3": fetched = counts["queuePosts"] == 1 and counts["stream2d"] > 0 and counts[".ts"] > 0
                if args.preset == "depth-timing":
                    fetched = counts["localStream"] > 0 and counts["queuePosts"] == 0 and counts["bili_playurl"] == 0
                if args.preset.startswith("wave2-"):
                    queued = args.preset in ("wave2-pc", "wave2-long")
                    fetched = counts["queuePosts"] == int(queued) and counts["unexpectedQueue"] == 0
                    fetched &= not any(counts[k] for k in ("lock", "unlock", "separateMetrics", "avmStateMismatch"))
                    if args.preset == "wave2-parts":
                        fetched &= all(counts[k] for k in ("avmTickets", "partTwoRequested", "signedMp4", ".ts", "bili_playurl"))
                        fetched &= all(counts[k] for k in ("avmPreview17", "avmPreview18", "sheet2000000-0",
                                                           "sheet2000000-1", "sheet3000000-0", "sheet3000000-1"))
                    else:
                        fetched &= counts["localStream"] > 0 and counts["bili_playurl"] == 0
                    if queued:
                        fetched &= counts[".ts"] > 0 and counts["extraFocus"] == int(args.preset == "wave2-pc")
                    if args.preset == "wave2-seek":
                        fetched &= all(counts[k] for k in ("scrubPreview", "seekManifest", "seekSegment"))
                if args.preset == "faults": fetched = counts["faultResponses"] and counts[".ts"]
                if args.preset == "player-contract":
                    fetched = all(counts[k] for k in ("switchOpenManifest", "switchFullManifest", "switchLaterSegment", "switchRangeSeek"))
                if args.preset == "panel-sweep": fetched = counts[".png"] >= 12 and counts["avmTickets"] == 0
                if args.preset == "avm-only": fetched = counts["avmCatalogs"] and not counts["avmTickets"]
                if args.preset == "avm":
                    fetched = counts["avmTickets"] > 0 and counts["signedMp4"] > 0
                display_ok = not args.headset_captures or args.preset in {"motion", "keyboard", "avm", "player-contract", "ui-audit", "guided-audit"} or frame_capture.exists()
                if args.headset_captures and args.preset in ("ui-audit", "guided-audit"):
                    display_ok = (directory / "headset-audit-01-cold-start.png").is_file()
                if args.headset_captures and args.preset == "presentation":
                    display_ok &= all((directory / f"headset-{name}.png").is_file() for name in
                                      ("tags-default", "tags-selected", "resize-visible-default", "resize-visible-selected", "resize-visible-cleared", "resize-visible-empty"))
                if args.preset == "blocked-ray":
                    result["expectedBreakpointObserved"] = not result["passed"] and result["stage"] == "open-discovery-hover"
                    ok = result["expectedBreakpointObserved"]
                else:
                    ok = result["passed"] and fetched and display_ok and format_ok and result.get("unityExceptionTypes") == []
                    if args.preset == "presentation":
                        result["displayRefresh"] = presentation_refresh(result)
                        ok = ok and result["displayRefresh"]["passed"] and result.get("steadyGridDelivery", {}).get("passed", False)
                    if args.preset == "keyboard":
                        ok = ok and keyboard_sent
                    if args.preset == "avm":
                        ok = ok and avm_display.get("bothEyesSeeBothColors", False)
                    if args.preset == "panel-sweep":
                        groups = {}
                        for group in range(2):
                            for side in range(2):
                                base = [eyes[side]["edge"] for name, samples in charts.items() for eyes in samples
                                        if name.startswith(f"chart-{group}-") and name.endswith("-away")]
                                values = [eyes[side]["edge"] for name, samples in charts.items() for eyes in samples if name.startswith(f"chart-{group}-")]
                                controls = [eyes[side]["blurControl"] / eyes[side]["edge"] for name, samples in charts.items() for eyes in samples
                                            if name.startswith(f"chart-{group}-")]
                                if len(base) != 4 or len(values) != 20: continue
                                ref = statistics.median(base)
                                groups[f"{group}-{side}"] = {"minRatio": min(values)/ref, "maxRatio": max(values)/ref,
                                                              "blurControlRatio": statistics.median(controls)}
                        result["chartSharpness"] = groups
                        ok = ok and len(groups) == 4 and all(.88 <= v["minRatio"] and v["maxRatio"] <= 1.12 and
                            v["blurControlRatio"] < .75 for v in groups.values())
                        depth_checks = {}
                        for scale in (1, 4):
                            marks = [depths.get(f"depth-{scale}-{d}") for d in (200, 55, 39, 20, 8, "back")]
                            if any(not m for m in marks): continue
                            gaps = [m[0]["x"] - m[1]["x"] for m in marks]
                            increasing = all(a+.005 < b for a,b in zip(gaps[:3], gaps[1:4]))
                            growth = all(marks[3][eye]["width"] > marks[1][eye]["width"]*2 for eye in (0, 1))
                            depth_checks[str(scale)] = {"disparity": gaps, "passed": increasing and growth}
                        result["roomProjection"] = depth_checks
                        ok = ok and len(depth_checks) == 2 and all(c["passed"] for c in depth_checks.values()) and result.get("steadyGridDelivery", {}).get("passed", False)
                    if args.headset_captures and args.preset not in {"motion", "keyboard", "avm", "player-contract", "ui-audit", "guided-audit"}:
                        ok = ok and result.get("displayStereo", {}).get("leftRedRightBlue", False)
                result["verificationPassed"] = bool(ok and not result.get("incompleteCaptures") and result.get("sameProcess", True))
                (directory / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                print(args.preset, result["stage"], result["error"], "verified:", result["verificationPassed"], directory)
                return 0 if result["verificationPassed"] else 1
            finally:
                server.shutdown()
                avm.shutdown()
                try:
                    if not args.keep_open:
                        shell("am", "force-stop", package, check=False)
                    clean_device_run(shell, private_read, run, package)
                finally:
                    fixture_endpoints.clear()
                    try:
                        execute("reverse", "--remove", PORT, check=False)
                    finally:
                        execute("reverse", "--remove", AVM_PORT, check=False)


if __name__ == "__main__":
    raise SystemExit(main())
