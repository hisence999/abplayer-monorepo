"""Build and verify the replay-only read-only OpenXR observer."""
import math
from pathlib import Path
import subprocess


def build_trace(home: Path, project: Path, unity: Path, write):
    toolchain = unity.parent / "Data/PlaybackEngines/AndroidPlayer/NDK/toolchains/llvm/prebuilt"
    compiler, = toolchain.glob("*/bin/clang++.exe")
    sdk = home / "sdk/native/OpenXR_Native_SDK/OpenXR"
    tools = Path(__file__).resolve().parents[1] / "quest-apk/Tools"
    name = "libabplayerframetrace.so"
    binary = project / "Library/ABPlayerFrameTrace" / name
    binary.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(compiler), "--target=aarch64-linux-android29", "-std=c++17", "-O2", "-fPIC",
                    "-fvisibility=hidden", "-fvisibility-inlines-hidden", "-fno-exceptions", "-fno-rtti",
                    "-Wall", "-Wextra", "-Werror", "-shared", "-static-libstdc++", "-I", str(sdk),
                    str(tools / "PicoFrameTrace.cpp"), "-llog",
                    "-Wl,--no-undefined,--exclude-libs,ALL,-z,max-page-size=16384,-soname," + name + ",-s",
                    "-o", str(binary)], check=True)
    metadata = (tools / "VulkanSurface/PluginImporter.meta.in").read_text()
    meta = metadata.replace("94f71b249a264c7d823b56c47a01e315", "e1ab691c6e6b401581c72bda85c77dfc")
    if metadata == meta:
        raise RuntimeError("Unexpected Android ARM64 plugin template")
    path = "Assets/Plugins/Android/" + name
    write(path, source=binary)
    write(path + ".meta", text=meta)


def _verify_pair(eyes, projection):
    left, right = eyes
    regions = []
    for eye in eyes:
        image, index = map(int, eye["image"].split(":"))
        x, y, w, h = map(int, eye["rect"].split(","))
        if not (eye["pose"] == "1" and eye["fov"].startswith("1(") and image > 0 and
                min(index, x, y) >= 0 and min(w, h) > 0):
            raise ValueError("eye pose, FOV or swapchain region unverified")
        regions.append((x, y, x + w, y + h))
    a, b = regions
    if left["image"] == right["image"] and a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
        raise ValueError("both eyes sample overlapping pixels")

    ipd = float(projection["ipdMm"])
    dx, dy, dz = map(float, projection["eyeDeltaMm"].split(","))
    if not (projection["ok"] == "1" and projection["overlap"] == "0" and
            20 < ipd < 120 and dx > 0 and abs(math.hypot(dx, dy, dz) - ipd) < .01):
        raise ValueError("invalid stereo projection or reversed baseline")
    # The native check compares vertical separation to the matching located eyes,
    # preserving device calibration. A missing sample has locateFlags=-1.
    flags = int(projection["locateFlags"])
    matched = flags >= 0 and flags & 3 == 3
    if matched and not abs(float(projection["locatedIpdMm"]) - ipd) < 2:
        raise ValueError("submitted IPD differs from xrLocateViews")
    return ipd, abs(dy), matched


def check_trace(output: str) -> str:
    """Validate a single cold launch's PID-filtered logcat, including xrEndFrame #1."""
    frames = {}
    for line in output.splitlines():
        message = line.partition("ABPlayerFrame:")[2].strip()
        if message.startswith("frame="):
            fields = dict(token.split("=", 1) for token in message.split() if "=" in token)
            frames.setdefault(fields["frame"], []).append(fields)
    if "1" not in frames:
        raise RuntimeError("Missing ABPlayerFrame xrEndFrame #1; cold-start trace required")

    pairs = []
    for frame, rows in frames.items():
        header, *layers = rows
        try:
            # Startup and periodic samples carry cumulative counts for every
            # intervening frame. Never waive a failure on a projection-free frame.
            if (int(header["result"]) < 0 or header["ok"] != "1" or
                    int(header["rejected"]) or int(header["warnings"])):
                bad = [(r.get("layer"), r.get("type", "projection")) for r in layers
                       if r.get("pose") == "0" or r.get("ok") == "0"]
                raise ValueError(f"result={header['result']} rejected={header['rejected']} "
                                 f"warnings={header['warnings']} invalid(layer,type)={bad}")
            groups = {}
            for row in layers:
                if "pose" in row and row["pose"] != "-1":
                    if row["pose"] != "1" or not .979 < float(row["q2"]) < 1.021:
                        raise ValueError(f"invalid pose in layer {row['layer']}")
                groups.setdefault(int(row["layer"]), []).append(row)
            if set(groups) != set(range(int(header["layers"]))):
                raise ValueError("missing layer records")
            for group in groups.values():
                if "type" in group[0] and len(group) == 1:
                    continue  # Passthrough has no pose. Other poses checked above.
                left, right, projection = group
                if (left["eye"], right["eye"]) != ("0", "1"):
                    raise ValueError("missing left/right eye")
                pairs.append(_verify_pair((left, right), projection))
        except (KeyError, ValueError) as exc:
            raise RuntimeError(f"ABPlayerFrame xrEndFrame #{frame}: {exc}") from exc
    matches = sum(pair[2] for pair in pairs)
    if not matches:
        raise RuntimeError("No stereo projection matched xrLocateViews time and space")
    return (f"xrEndFrame #1 OK, samples={len(frames)} stereo={len(pairs)} matched={matches} "
            f"ipdMm={pairs[0][0]:.3f} maxVerticalMm={max(p[1] for p in pairs):.3f} overlap=0")
