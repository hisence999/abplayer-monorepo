"""Reduce paired Wave 3 Quest runs without mixing APKs, media, or compositor processes."""
from pathlib import Path
import argparse
import json
import re
import statistics
import sys


PLAYBACK = {"1", "2", "3", "4", "5-pc4", "5-pc5", "6-sbs", "6-tb", "7-vr180", "7-vr360", "11"}
GRID = {"8-still", "8-scroll", "8-tasks", "8-taskscroll"}
EXPECTED = PLAYBACK | GRID | {k + "-2x" for k in GRID} | {"9-offline", "9-seek", "10-settings", "10-return"}


def read_eyes(path):
    """Read the two spatially separate codes in one OS image. Reject incomplete codes."""
    import numpy as np
    from PIL import Image
    from scipy.ndimage import find_objects, label
    with Image.open(path) as im:
        rgb = np.asarray(im.convert("RGB"))
    codes = []
    for half in np.array_split(rgb, 2, axis=1):
        r, g, b = half.transpose(2, 0, 1)
        cyan = (r < 100) & (g > 135) & (b > 140)
        ids, _ = label(cyan)
        counts = np.bincount(ids.ravel())
        boxes = find_objects(ids)
        guards = []
        for i in np.argsort(counts[1:])[-10:][::-1]:
            y, x = boxes[i]
            width, height = x.stop - x.start, y.stop - y.start
            # The solid end bars can be tilted by the optics. Reject narrow
            # chroma fringes whose bounding boxes happen to span several bits.
            if counts[i+1] < max(30, .2 * width * height) or width < 4 or height < 5:
                continue
            guards.append(((x.start + x.stop) / 2, (y.start + y.stop) / 2, width, height))
        possible = set()
        for x0, y0, w0, h0 in guards:
            for x1, y1, w1, h1 in guards:
                width = (x1-x0)/11
                if not (width > 4 and .3 < w0/width < 3 and .3 < w1/width < 3
                        and abs(y1-y0) < (x1-x0)*.65 and .35 < h0/h1 < 3):
                    continue
                code = 0
                for k in range(1, 11):
                    x, y = round(x0+k*width), round(y0+(y1-y0)*k/11)
                    dx, dy = max(1, int(width*.16)), max(1, int(min(h0, h1)*.17))
                    patch = half[y-dy:y+dy+1, x-dx:x+dx+1].astype(float)
                    if not patch.size:
                        break
                    red, green, blue = np.median(patch, axis=(0, 1))
                    if green > max(red, blue)+60:
                        code |= 1 << (k-1)
                    elif green+60 > min(red, blue):
                        break
                else:
                    if code < 900:
                        possible.add(code)
        codes.append(next(iter(possible)) if len(possible) == 1 else None)
    return codes


def sustained_playback(start, data, status, depth):
    """Compare equal five-minute intervals, avoiding process startup and partial seconds."""
    windows = []
    for i in range(4):
        lo, hi = start + i * 300, start + (i + 1) * 300
        vr = [r for t, r in data if lo + 1 <= t <= hi]
        mem = [pss for t, pss, _ in status if lo <= t < hi]
        # NativeDepthPipeline publishes ~3 s counters. Never attribute the initial
        # decoder warmup to the timed part of playback or count a window twice.
        video = [v for t, v in depth if lo < t <= hi and t >= start + 3]
        if len(vr) < 270 or len(mem) < 8 or len(video) < 90:
            raise ValueError(f"Missing sustained playback data in quarter {i + 1}")
        windows.append(dict(
            minuteEnd=(i + 1) * 5, samples=len(vr), pssMedian=round(statistics.median(mem)),
            gpu=round(statistics.mean(r["App"] for r in vr), 2),
            tempMax=max(r["Temp"] for r in vr),
            stalePerMinute=round(60 * statistics.mean(r["Stale"] for r in vr), 2),
            staleWorstSecond=int(max(r["Stale"] for r in vr)),
            dropped=int(sum(v["dropped"] for v in video)), overflow=int(sum(v["overflow"] for v in video)),
            inferMedian=round(statistics.median(v["inferMs"] for v in video), 2),
            depthHz=round(statistics.mean(v["depthHz"] for v in video), 2),
        ))
    return windows


def metrics(folder, run):
    events = {}
    data = []
    inits = []
    depth = []
    for line in (folder / "timing.log").read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if len(parts) < 5 or parts[1] != run["pid"]:
            continue
        stamp = float(parts[0])
        mark = re.search(r"\[Wave3\] (begin|end) ([\w-]+)", line)
        if mark:
            events[mark[2], mark[1]] = stamp
        init = re.search(r"LiteRT initialized: .*init=([\d.]+)ms", line)
        if init:
            inits.append((stamp, float(init[1])))
        if "Overlay3DSync:" in line:
            values = re.findall(r"(dropped|overflow|depthHz|inferMs)=([\d.]+)", line)
            depth.append((stamp, {k: float(v) for k, v in values}))
        if parts[4] == "VrApi" and "FPS=" in line:
            values = dict(re.findall(r"(FPS|Stale|App|Temp|PLS|CPU&GPU)=([\d.]+)", line))
            if not {"FPS", "Stale", "App", "Temp", "PLS"} <= values.keys():
                raise ValueError("Unrecognized VrApi sample")
            data.append((stamp, {k: float(v) for k, v in values.items()}))
    cpu = [v for v in (folder / "cpu.log").read_text().splitlines() if v.strip()]
    pairs = [(float(t), int(n.split()[0])) for t, n in zip(cpu[::2], cpu[1::2])]
    stats = (folder / "status.log").read_text()
    status = [(int(t), int(pss)/1024, int(thermal)) for t, thermal, pss in
              re.findall(r"(?ms)^(\d{10})\s+level:.*?Thermal Status: (\d+).*?TOTAL PSS:\s+(\d+)", stats)]
    for step in run["steps"]:
        name = step["name"]
        detail = step["details"]
        if "redraws" not in detail:
            continue
        start, stop = events[name, "begin"], events[name, "end"]
        if abs(stop-start-detail["dt"]) > .3:
            raise ValueError("Mismatched Unity and device clocks")
        # A VrApi log sample describes the preceding second. Discard boundary samples.
        rows = [v for t, v in data if start+1 <= t <= stop]
        times = [(t, n) for t, n in pairs if start <= t <= stop]
        if len(rows) < detail["dt"]*.65 or len(times) < 2:
            raise ValueError(f"Incomplete timing window: {name}")
        if times[-1][0]-times[0][0] < detail["dt"]*.7:
            raise ValueError(f"Incomplete thread trace: {name}")
        seconds = times[-1][0] - times[0][0]
        fps = detail["frames"]/detail["dt"]
        cpu_ms = (times[-1][1]-times[0][1])/1e6/seconds/fps
        def avg(key):
            return statistics.mean(r[key] for r in rows)

        peak = max((pss for t, pss, _ in status if start-1 <= t <= stop+1), default=None)
        if name == "11":
            if detail["dt"] < 1200 or detail["lost"] or detail["end"] - detail["at"] < 1195000:
                raise ValueError("Interrupted sustained playback")
            battery = [(int(t), int(level), int(temp) / 10) for t, level, temp in
                       re.findall(r"(?m)^(\d{10})\s+level: (\d+)\s+temperature: (\d+)", stats)]
            samples = []
            for offset in range(0, 1201, 300):
                t, level, temp = min(battery, key=lambda v: abs(v[0] - start - offset))
                if abs(t - start - offset) > 20:
                    raise ValueError("Missing battery reading")
                samples.append(dict(second=round(t - start), percent=level, tempC=temp))
            detail = dict(detail, quarters=sustained_playback(start, data, status, depth),
                          battery=samples, endEyeCapture=any(folder.glob("eyes-heat-*.png")))
        yield name, dict(cpu=round(cpu_ms, 2), gpu=round(avg("App"), 2), fps=round(fps, 2),
                         gpuP95=round(statistics.quantiles((v["App"] for v in rows), n=20, method="inclusive")[18], 2),
                         vrFps=round(avg("FPS"), 2), stale=round(avg("Stale"), 3),
                         staleTotal=int(sum(r["Stale"] for r in rows)), n=len(rows),
                         panels=round(detail["redraws"]/detail["dt"], 2),
                         peakPssMiB=round(peak) if peak else None,
                         temp=(rows[0]["Temp"], max(r["Temp"] for r in rows), rows[-1]["Temp"]),
                         pls=max(r["PLS"] for r in rows), thermal=max((s[2] for s in status), default=None),
                         engineInitMs=[ms for t, ms in inits if start <= t <= stop],
                         **detail)


def runs(base, *, require_ux=False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "quest-apk/Tools"))
    from replay_quest import panel_chart
    seen = {}
    fixtures, apks = set(), set()
    for path in sorted(base.glob("*/result.json")):
        run = json.loads(path.read_text(encoding="utf-8-sig"))
        if not run["passed"]:
            print("Excluded failed run", path)
            continue
        fixtures.add(run["fixture"])
        apks.add(run["apk"])
        for name, detail in metrics(path.parent, run):
            key = name + ("-2x" if run["preset"] == "wave3-2x" else "")
            if key in seen:
                raise ValueError("Duplicate scene " + key)
            seen[key] = detail
        steps = {step["name"]: step["details"] for step in run["steps"]}
        if require_ux:
            if run["preset"] == "wave3-settings" and not (
                    steps["open"]["active"] and steps["continuity"]["continuous"]):
                raise ValueError("Settings interrupted playback")
            if run["preset"] == "wave3-loss":
                failures = [steps[f"failure-{i}"] for i in range(3)]
                if (not run["counts"].get("outage") or failures[0]["state"] == "Offline"
                        or failures[-1]["state"] != "Offline" or any(
                            f["Source"] != "local" or not f["drawer"] for f in failures + [steps["recovered"]])):
                    raise ValueError("Network loss changed the selected library or drawer")
        for step in run["steps"]:
            if step["name"] in {"depth", "switch", "open", "continuity", "recovered", "grid"} or step["name"].startswith("failure-"):
                print(run["preset"], step["name"], step["details"])
        for image in sorted(path.parent.glob("eyes-*.png")):
            if image.name.startswith("eyes-grid-"):
                print(run["preset"], image.name, panel_chart(image.read_bytes()))
            else:
                print(image.name, read_eyes(image))
    if len(fixtures) != 1 or len(apks) != 1:
        raise ValueError("Each side must contain one APK and one identical fixture set")
    return fixtures.pop(), apks.pop(), seen


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("before", type=Path)
    p.add_argument("after", type=Path)
    args = p.parse_args()
    old_fixture, old_apk, pre = runs(args.before)
    new_fixture, new_apk, post = runs(args.after, require_ux=True)
    if old_fixture != new_fixture or old_apk == new_apk or post.keys() != pre.keys() or pre.keys() != EXPECTED:
        raise ValueError("Unpaired capture")
    for name in sorted(pre):
        print(name, json.dumps([pre[name], post[name]], ensure_ascii=False))


if __name__ == "__main__":
    main()
