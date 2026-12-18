"""Pull the latest (or a named) FieldDebug bundle from Quest or PICO over USB/Wi-Fi ADB.

Usage:
  python Tools/pull_debug_report.py                # one online device
  python Tools/pull_debug_report.py --serial "<quest-serial>"
  python Tools/pull_debug_report.py --serial "<quest-lan-ip>:5555" --list
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from field_debug_report import LOGCAT_LINE_RE, build_report
from verify_xr_apk import PACKAGE

REMOTE_ROOT = f"/sdcard/Android/data/{PACKAGE}/files/FieldDebug"
PICO_FIELDS = ("FPS", "MTP", "AppSW", "FrmEarly", "FrmLate", "FrmCpu", "FrmGpu", "FrmTime",
               "ATWGPU", "VsyncDelay", "GPU", "GPUTemp", "LayerCnt", "Stuck", "FrmId", "Skip")


def pico_metrics(lines, start, end):
    for line in lines:
        header, sep, body = line.partition("PxrMetric:")
        if not sep or not header.strip():
            continue
        try:
            stamp = float(header.split()[0])
        except ValueError:
            continue
        if not start <= stamp <= end:
            continue
        fields = dict(item.split("=", 1) for item in body.strip().split(",") if "=" in item)
        if fields.get("Pkg") == PACKAGE:
            yield [round((stamp - start) * 1000), *(fields.get(k, "") for k in PICO_FIELDS)]


def pico_system_events(lines, start, end, pid=None):
    """Only this app's denied buffer reads and the device's skin transitions."""
    for line in lines:
        match = LOGCAT_LINE_RE.match(line)
        if not match:
            continue
        stamp, owner, _, _, tag, msg = match.groups()
        if not start <= float(stamp) <= end:
            continue
        ms = round((float(stamp) - start) * 1000)
        if tag.strip() == "auditd":
            if pid and owner != str(pid):
                continue
            if (f"app={PACKAGE}" in msg.split() and 'name="qcom,system"' in msg and
                    "vendor_dmabuf_system_heap_device" in msg and "permissive=0" in msg and
                    re.search(r"avc:\s*denied\s*\{\s*read\s*\}", msg)):
                yield [ms, "dmabuf_denied", "", "", ""]
        elif tag.strip() == "thermal_changed":
            skin = re.fullmatch(r"\[skin,3,(-?\d+(?:\.\d+)?),(\d+),(\d+)\]", msg.strip())
            if skin:
                yield [ms, "thermal_changed", float(skin[1]), int(skin[3]), int(skin[2])]


def collect_pico_system(adb, dest, start, end, pid):
    # The app's own-PID collector cannot read these system events. Filter on
    # device first, then discard everything except the numeric session rows.
    result = subprocess.run([*adb, "shell", "logcat -d -b events -v epoch -s auditd:I thermal_changed:I "
                             f"| grep -F -e 'app={PACKAGE}' -e 'thermal_changed:'"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
    rows = list(pico_system_events(result.stdout.splitlines(), start, end, pid))
    if not rows:
        print("PICO: no matching system events retained for this interval. This cannot rule out earlier warnings.")
        return
    with (dest / "pico_system.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["t_ms", "event", "skin_c", "thermal_from", "thermal_to"])
        writer.writerows(rows)
    counts = Counter(row[1] for row in rows)
    print(f"PICO system events in pico_system.csv: {dict(counts)}")


def collect_pico_metrics(adb, dest):
    # Optional vendor counters. Only retain this app's samples inside this session.
    meta = json.loads((dest / "meta.json").read_text(encoding="utf-8"))
    if meta.get("appIdentifier") != PACKAGE or meta.get("sessionId") != dest.name:
        return
    start, end = [datetime.fromisoformat(meta[key].replace("Z", "+00:00")).timestamp()
                  for key in ("startedUtc", "endedUtc")]
    collect_pico_system(adb, dest, start, end, meta.get("androidPid"))
    result = subprocess.run([*adb, "shell", f"logcat -d -v epoch -s PxrMetric:I | grep -F 'Pkg={PACKAGE},'"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
    rows = list(pico_metrics(result.stdout.splitlines(), start, end))
    if rows:
        with (dest / "pico_metrics.csv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["t_ms", *PICO_FIELDS])
            writer.writerows(rows)
        print(f"PICO: {len(rows)} compositor samples in pico_metrics.csv")
    else:
        print("PICO: no matching compositor samples left in logcat. Frame trace is still available.")


def print_light_timing(frames):
    """Receiver availability is per rendered frame. Import latency is per video buffer."""
    samples = []
    advanced = 0
    previous = None
    modes = defaultdict(Counter)
    for row in csv.DictReader(frames):
        if "light_swap_to_import_us" not in row:
            return  # Older recorder.
        # Exposure and room state can change while the movie is paused.
        if row.get("room_sampled") == "1" and row.get("light_tops") is not None:
            try:
                blend = int(row["relight_1000"])
                shell = int(row["light_triangles"])
                tops = int(row["light_tops"])
                color = int(row["room_surface_1000"])
                level = int(row["room_level_1000"])
            except (KeyError, ValueError, TypeError):
                pass
            else:
                if 0 <= blend <= 1000 and min(shell, tops, color, level) >= 0:
                    mode = {0: "additive", 1000: "immersive"}.get(blend, "transition")
                    counts = modes[mode]
                    counts["frames"] += 1
                    counts["shell"] += shell > 0
                    counts["tops"] += tops > 0
                    counts["proxy"] += shell == tops == 0
                    counts["color"] += color > 0
                    counts["dark"] += level == 0
                    if row.get("room_mean_ready") in ("0","1") and row.get("room_tint_state") in ("-1","0","1","2"):
                        counts["style"] += 1
                        counts["mean"] += row["room_mean_ready"] == "1"
                        counts["tint"] += row["room_tint_state"] == "2"
                        counts["rejected"] += row["room_tint_state"] == "-1"
                        counts["fallback"] += row["room_tint_state"] in ("-1","0")
        try:
            delay = int(row["light_swap_to_import_us"])
            current = int(row["light_swap_seq_at_import"])
            seq = int(row["light_seq"])
            key = (row["light_buffer"], seq, row["light_pts_ms"])
        except (KeyError, ValueError, TypeError):
            continue  # A live recording can still have a partial last row.
        if delay < 0 or current < 0 or seq < 0:
            previous = None
            continue
        if previous == key:
            continue
        previous = key
        samples.append(delay)
        advanced += int(current > seq)
    for mode, c in modes.items():
        detail = (f"mean ready={c['mean']}/{c['style']}, native tint submitted={c['tint']}, "
                  f"projection fallback={c['fallback']}, tint disabled after rejection={c['rejected']}"
                  if c["style"] else f"stereo color available={c['color']}")
        print(f"PICO light {mode}: sampled frames={c['frames']}, room shell bound={c['shell']}, "
              f"table/cabinet tops bound={c['tops']}, estimated only={c['proxy']}, "
              f"{detail}, ambient off={c['dark']}")
    if samples:
        samples.sort()
        n = len(samples)
        print(f"PICO light: {n} native buffers, EGL swap to Unity import "
              f"p50={samples[(n-1)//2]/1000:.1f}ms p95={samples[(95*n-1)//100]/1000:.1f}ms, "
              f"newer video already submitted on {advanced}/{n} imports")


def print_releases(events):
    ups = {}
    for line in events:
        event = json.loads(line)
        kind = event.get("kind")
        if kind not in {"pinch_down", "pinch_up", "pinch_cancel", "drag_end"}:
            continue
        data = event["data"]
        pointer = data["pointer"]
        if kind == "pinch_up":
            ups[pointer] = event
        else:
            up = ups.pop(pointer, None)
            if kind != "drag_end" or not up or data.get("cancelled"):
                continue
            delay = (event["t"] - up["t"]) * 1000
            frames = event["frame"] - up["frame"]
            unit = "frame" if frames == 1 else "frames"
            print(f'  {up["t"]:.3f}s {data["hand"]} pinch up -> drag end {delay:.0f}ms '
                  f'({frames} {unit}), velocity {data["before"]:.0f} -> {data["velocity"]:.0f} UI units/s')


def default_adb():
    found = shutil.which("adb")
    if found:
        return found
    for env_key in ("ANDROID_SDK_ROOT", "ANDROID_HOME"):
        sdk = os.environ.get(env_key)
        if sdk:
            candidate = Path(sdk) / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
            if candidate.is_file():
                return str(candidate)
    local_candidate = Path(__file__).resolve().parents[3] / ".toolchain" / "android-sdk" / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
    if local_candidate.is_file():
        return str(local_candidate)
    return "adb"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default=default_adb())
    parser.add_argument("--serial", default=os.environ.get("ABPLAYER_QUEST_SERIAL"),
                        help="USB serial or <quest-lan-ip>:5555 (default: ABPLAYER_QUEST_SERIAL or the only online device)")
    parser.add_argument("--session", default="", help="Specific session folder name; defaults to latest")
    parser.add_argument("--out", type=Path, default=Path("Build/FieldDebugReports"), help="Local output folder")
    parser.add_argument("--list", action="store_true", help="List available sessions on headset without pulling")
    args = parser.parse_args()

    if not args.serial:
        try:
            listing = subprocess.run([args.adb, "devices"], capture_output=True, text=True, check=True)
        except (OSError, subprocess.CalledProcessError) as exc:
            parser.exit(1, f"Could not list ADB devices: {getattr(exc, 'stderr', None) or exc}\n")
        online = [fields[0] for line in listing.stdout.splitlines()
                  if len(fields := line.split()) >= 2 and fields[1] == "device"]
        if len(online) != 1:
            parser.error(f"found {len(online)} online ADB devices; specify --serial")
        args.serial = online[0]
    elif ":" in args.serial:
        subprocess.run([args.adb, "connect", args.serial], check=False)

    adb = [args.adb, "-s", args.serial]
    res = subprocess.run([*adb, "shell", f"ls -1 {REMOTE_ROOT} 2>/dev/null"], capture_output=True, text=True)
    sessions = sorted(line.strip() for line in res.stdout.splitlines() if line.strip())
    if not sessions:
        print(f"No FieldDebug sessions found under {REMOTE_ROOT}")
        return 1

    if args.list:
        for s in sessions:
            print(s)
        return 0

    target = args.session or sessions[-1]
    if target not in sessions:
        print(f"Session '{target}' not found. Available: {', '.join(sessions)}")
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    dest = args.out / target
    subprocess.run([*adb, "pull", f"{REMOTE_ROOT}/{target}", str(args.out)], check=True)
    print(f"Pulled FieldDebug bundle -> {dest.resolve()}")
    summary = dest / "summary.txt"
    if summary.exists():
        print("\n" + summary.read_text(encoding="utf-8", errors="replace"))
    if (dest / "pico_frames.csv").is_file():
        try:
            with (dest / "pico_frames.csv").open(encoding="utf-8-sig", newline="") as frames:
                print_light_timing(frames)
            with (dest / "events.jsonl").open(encoding="utf-8") as events:
                print_releases(events)
            if (dest / "meta.json").is_file():
                collect_pico_metrics(adb, dest)
        except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
            print(f"Optional PICO diagnostics incomplete: {exc}", file=sys.stderr)
    else:
        report = build_report(dest)
        print(f"Synced HTML report -> {report['reportPath']} (vrapi={report['vrapiSamples']}s, episodes={report['episodesCount']})")
        for row in report["breakdown"]:
            print(
                f"  {row['segment']:28s} {row['seconds']:3d}s | FPS {row['avg_fps']:4.1f} (min {row['min_fps']:2d}) | "
                f"Stale {row['stale_per_s']:4.1f}/s (max {row['stale_max']:2d}) | App {row['avg_app_ms']:5.2f}ms | "
                f"GPU {row['avg_gpu_pct']:4.1f}%@{row['avg_gpu_mhz']} | CPU {row['avg_cpu_pct']:4.1f}%"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
