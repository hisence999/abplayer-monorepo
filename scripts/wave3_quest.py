"""Quest 3 A/B driver. BuildQuest3Debug only. Uses isolated adb reverse fixtures.
Run wave3_media.py once, then pass the same media directory and each Debug APK.
"""
from collections import Counter
from contextlib import ExitStack
from pathlib import Path
import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
import threading
import time
import uuid

from wave3_media import digest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "quest-apk/Tools"))
from replay_quest import PRIVATE, PORT, AVM_PORT, complete_png, package_for_replay
from verify_playmode import serve

SCENES = ("heat", "flat", "switch", "pc", "native", "sphere", "grid", "2x", "loss", "settings")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("media", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("apk", type=Path)
    p.add_argument("--serial")
    p.add_argument("--adb-port", type=int, default=5037, help="Use a separate server when Unity manages ADB")
    p.add_argument("--install", action="store_true")
    p.add_argument("--drop-connections", action="store_true",
                   help="In the loss scene close fixture connections instead of replying HTTP 503")
    p.add_argument("--scenes", nargs="+", choices=SCENES, default=SCENES)
    args = p.parse_args()
    apk = args.apk.resolve()
    package = package_for_replay(apk, None)
    media = args.media.resolve()
    if not (media / "mono-long.mp4").is_file() or args.out.resolve().is_relative_to(ROOT):
        p.error("Use the isolated fixture and an output directory outside the repository")
    bridge = ["adb", "-P", str(args.adb_port)]
    adb = bridge.copy()
    if args.serial:
        adb.extend(["-s", args.serial])

    mappings = {}
    recovery = threading.Lock()

    def call(*cmd, data=None, check=True, timeout=30):
        for attempt in range(4):
            result = subprocess.run(adb + list(cmd), capture_output=True, timeout=timeout, input=data)
            lost = any(v in result.stderr.lower() for v in (b"offline", b"not found", b"closed", b"no devices"))
            if not (result.returncode and lost and args.serial and ":" in args.serial and attempt < 3):
                if check:
                    result.check_returncode()
                return result.stdout
            with recovery:
                subprocess.run(bridge + ["connect", args.serial], capture_output=True, timeout=10)
                for port, endpoint in mappings.items():
                    subprocess.run(adb + ["reverse", "--no-rebind", port, endpoint], capture_output=True, timeout=10)
            time.sleep(.25)

    def shell(*cmd, **kwargs):
        return call("shell", shlex.join(cmd), **kwargs).decode(errors="replace").strip()

    if shell("getprop", "ro.product.model") != "Quest 3":
        raise RuntimeError("Select a connected Quest 3")
    with apk.open("rb") as src:
        sha = hashlib.file_digest(src, "sha256").hexdigest()
    if args.install:
        status = call("install", "-r", "-t", "--streaming", str(apk), timeout=240)
        if b"Success" not in status:
            raise RuntimeError(status)
    base = shell("pm", "path", package).splitlines()[0].removeprefix("package:")
    if shell("sha256sum", base).split()[0] != sha:
        raise RuntimeError("Installed APK differs from requested APK")
    activity = shell("cmd", "package", "resolve-activity", "--brief", "-a", "android.intent.action.MAIN",
                     "-c", "android.intent.category.LAUNCHER", package).splitlines()[-1]
    if not activity.startswith(package + "/"):
        raise RuntimeError(activity)
    shell("run-as", package, "id")
    fixtures = digest(media)
    print("Device APK", sha, "fixture", fixtures, flush=True)

    def sample(preset):
        name = "wave3-" + preset
        uid = uuid.uuid4().hex
        output = args.out / (preset + "-" + uid[:8])
        output.mkdir(parents=True)
        counts = Counter()
        if preset == "loss" and args.drop_connections:
            counts["dropConnections"] = 1
        remote = f"{PRIVATE}/runs/{uid}"
        print(name, uid, flush=True)
        shell("am", "force-stop", package)
        with ExitStack() as stack:
            mappings.clear()
            for role, port in [("spatial", PORT), ("avm", AVM_PORT)]:
                server = stack.enter_context(serve(media, counts, uid, name, role))
                target = "tcp:" + str(server.server_port)
                call("reverse", "--no-rebind", port, target)
                mappings[port] = target
                stack.callback(call, "reverse", "--remove", port, check=False)
                threading.Thread(target=server.serve_forever, daemon=True).start()
                stack.callback(server.shutdown)
            shell("input", "keyevent", "KEYCODE_WAKEUP")
            shell("run-as", package, "mkdir", "-p", PRIVATE)
            shell("run-as", package, "sh", "-c", f"cat > {PRIVATE}/request.new", data=f"{uid} {name}\n".encode())
            shell("run-as", package, "mv", PRIVATE + "/request.new", PRIVATE + "/request")
            shell("am", "start", "-W", "-n", activity)
            stack.callback(shell, "am", "force-stop", package, check=False)
            pid = shell("pidof", package).split()[0]
            captured = []
            captures = []
            stop = threading.Event()
            processes = []

            def finish_trace():
                stop.set()
                for process in processes:
                    if process.poll() is None:
                        process.terminate()
                        process.wait(timeout=5)

            stack.callback(finish_trace)

            def stream():
                # A long-lived logcat stream can be dropped while the application keeps
                # playing. Resume from the device ring, retaining only events after the cut.
                latest = 0
                while not stop.is_set():
                    cut = latest
                    proc = subprocess.Popen(adb + ["logcat", "-v", "epoch", "-T", "4000" if cut else "1",
                                                 "--pid=" + pid, "-s", "VrApi", "Unity", "ABPlayerDepth", "AndroidRuntime:E",
                                                 "ExoPlayerImplInternal:E"],
                                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                    processes.append(proc)
                    for raw in proc.stdout:
                        fields = raw.split(maxsplit=2)
                        if len(fields) < 3 or fields[1] != pid.encode():
                            continue
                        stamp = float(fields[0])
                        if stamp <= cut:
                            continue
                        latest = max(stamp, latest)
                        yield raw.decode(errors="replace").rstrip() + "\n"
                    if not stop.wait(.3):
                        counts["logcatRestarts"] += 1

            def cpu(tid):
                # schedstat counts thread on-CPU nanoseconds. Sleeping for vsync is excluded.
                counter = f"/proc/{pid}/task/{tid}/schedstat"
                sampler = f"date +%s.%N; cat {counter}"
                with (output / "cpu.log").open("w", encoding="ascii") as log:
                    while not stop.is_set():
                        sample = shell("run-as", package, "sh", "-c", sampler, check=False)
                        if re.fullmatch(r"[\d.]+\s+\d+ \d+ \d+", sample):
                            log.write("\n".join(v for v in sample.splitlines() if v) + "\n")
                            log.flush()
                        stop.wait(.5)

            def eyes(label):
                start = time.monotonic()
                i = 0
                while time.monotonic() - start < 4.2 and not stop.is_set() and i < 6:
                    resumed = call("shell", "dumpsys activity activities | grep -E 'topResumedActivity|mResumedActivity'")
                    if (package + "/").encode() not in resumed:
                        break
                    png = call("exec-out", "screencap", "-p", check=False)
                    if complete_png(png):
                        (output / f"eyes-{label}-{i}.png").write_bytes(png)
                        i += 1
                captured.append((label, i))

            def read():
                sampling = False
                with (output / "timing.log").open("w", encoding="utf-8") as log:
                    for line in stream():
                        if "FPS=" in line or "[Wave3]" in line or str(pid) in line[:36] and re.search(
                                r"Exception|Error|ABPlayerReplay|Overlay3DSync|DepthEngine|ABPlayerDepth|ABPlayerCanvas|Caused by", line):
                            log.write(line)
                            log.flush()
                        if "[Wave3]" in line and line.split()[1] == pid:
                            if not sampling and "[Wave3] begin" in line:
                                threading.Thread(target=cpu, args=(int(line.split()[2]),), daemon=True).start()
                                sampling = True
                            print(line.strip(), flush=True)
                            marker = re.search(r"\[Wave3\] eyes ([\w-]+)", line)
                            if marker:
                                worker = threading.Thread(target=eyes, args=(marker[1],), daemon=True)
                                worker.start()
                                captures.append(worker)

            threading.Thread(target=read, daemon=True).start()
            start = time.monotonic()
            next_stat = 0
            while time.monotonic() - start < (1350 if preset == "heat" else 150):
                raw = call("exec-out", "run-as", package, "cat", remote + "/result.json", check=False)
                if raw.lstrip(b"\xef\xbb\xbf \n\r").startswith(b"{"):
                    result = json.loads(raw)
                    if result["run"] != uid or result["preset"] != name:
                        raise RuntimeError("Wrong run")
                    # The OS may still be encoding or transferring the last binocular
                    # capture after Unity has written its report. Keep the app alive.
                    for worker in captures:
                        worker.join(timeout=35)
                    result.update(apk=sha, fixture=fixtures, pid=pid, counts=dict(counts), captured=captured)
                    (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                    print(name, result["passed"], result["stage"], result["error"], captured, flush=True)
                    if result["passed"] and preset == "heat" and not any(k == "heat" and n for k, n in captured):
                        raise RuntimeError("Missing the final paired eye capture")
                    return result["passed"]
                if time.monotonic() - start >= next_stat:
                    if pid not in shell("pidof", package, check=False).split():
                        raise RuntimeError("Unexpected process exit")
                    state = call("shell", "date +%s; dumpsys battery | grep -E 'level:|temperature:'; "
                                 "dumpsys thermalservice | grep 'Thermal Status:'; "
                                 f"dumpsys meminfo {pid} | grep -E 'TOTAL PSS:|TOTAL +[0-9]'; "
                                 "dumpsys activity activities | grep -E 'topResumedActivity|mResumedActivity'", check=False)
                    with (output / "status.log").open("ab") as log:
                        log.write(state)
                    tunnels = call("reverse", "--list").decode().splitlines()
                    for port, target in mappings.items():
                        if not any(s.split()[-2:] == [port, target] for s in tunnels):
                            call("reverse", "--no-rebind", port, target)
                            counts["reconnect"] += 1
                    next_stat += 30 if preset == "heat" else 8
                time.sleep(2 if preset == "heat" else .5)
            raise TimeoutError(name)

    failures = []
    for preset in args.scenes:
        try:
            if not sample(preset):
                failures.append(preset)
        except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
            print(preset, exc, getattr(exc, "stderr", b""), flush=True)
            failures.append(preset)
    if failures:
        sys.exit("Failed: " + ", ".join(failures))


if __name__ == "__main__":
    main()
