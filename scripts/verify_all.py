"""Tier 1. Default runs every stage, without launching or deploying live services."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
from export_services import ROOT, recycle

QUEST = ROOT / "quest-apk"
AVM = ROOT / "services/avm"
SPATIAL = ROOT / "services/spatial"
DEV = ROOT.parent / "abplayer-data"
STEPS = ("go", "avm", "spatial", "web", "depth", "dotnet", "unity", "apk")


def unity_editor():
    version = (QUEST / "ProjectSettings/ProjectVersion.txt").read_text().splitlines()[0].split()[-1]
    return os.getenv("UNITY_EDITOR") or str(ROOT.parent / ".toolchain/Unity" / version / "Editor/Unity.exe")


def verify(steps, work):
    python = DEV / "venvs/tier1/Scripts/python.exe"
    python = os.getenv("ABPLAYER_TEST_PYTHON") or (str(python) if python.is_file() else sys.executable)
    sub = DEV / "venvs/subtitles/Scripts/python.exe"
    data = work / "data"
    db = data / "avm/library.db"
    db.parent.mkdir(parents=True)
    (data / "spatial").mkdir()
    env = {key: val for key, val in os.environ.items()
           if not key.upper().startswith(("AVM_", "SPATIAL_", "ABPLAYER_", "PYTHONPATH", "PYTEST_"))}
    env.update(ABPLAYER_DATA_DIR=str(data), AVM_DATA_DIR=str(db.parent), AVM_DB_PATH=str(db),
               SPATIAL_DATA_DIR=str(data / "spatial"), SPATIAL_AVM_DB=str(db), AVM_PORT="18770", SPATIAL_PORT="18790",
               ABPLAYER_VERIFY_SCRATCH=str(work), UNITY_EDITOR=unity_editor(),
               PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", TEMP=str(work), TMP=str(work), TMPDIR=str(work),
               NO_PROXY="localhost,127.0.0.1,::1", HF_HUB_OFFLINE="1")
    # Reuse installed libraries and model weights only. Databases and HLS stay in scratch.
    env["SPATIAL_NUNIF_DIR"] = os.getenv("SPATIAL_NUNIF_DIR") or str(DEV / "spatial/vendor/nunif")
    env["NUNIF_HOME"] = os.getenv("NUNIF_HOME") or str(DEV / "spatial/models")
    if os.getenv("SPATIAL_SUBTITLE_PYTHON") or sub.is_file():
        env["SPATIAL_SUBTITLE_PYTHON"] = os.getenv("SPATIAL_SUBTITLE_PYTHON") or str(sub)

    def run(folder, *args, **extra):
        print(f"[{folder.name}] {subprocess.list2cmdline(args)}", flush=True)
        subprocess.run(args, cwd=folder, env={**env, **extra}, check=True)

    if "go" in steps:
        folder = ROOT / "desktop"
        tags = "mygo_noinspector,embed_bundle"
        run(folder, "go", "vet", "-tags", tags, "./...", CGO_ENABLED="1")
        # Windows/amd64 supports the race detector with MinGW-w64 v8 or newer.
        # A missing compiler on this target is a setup error, not a successful run.
        target = subprocess.check_output(["go", "env", "GOOS", "GOARCH"], cwd=folder, text=True).split()
        race = target[1] == "amd64" or target in (["linux", "arm64"], ["darwin", "arm64"])
        if not race:
            print("Go race unavailable on", target, flush=True)
        run(folder, "go", "test", *(["-race"] if race else []), "-count=1", "-v", "-tags", tags, "./...",
            CGO_ENABLED="1" if race else "0")
    for name, folder in (("avm", AVM), ("spatial", SPATIAL)):
        if name in steps:
            run(folder, python, "-B", "-m", "pytest", "-q", "-ra", "-p", "no:cacheprovider",
                "--basetemp", str(work / name), "tests")
    if "web" in steps:
        web = AVM / "web_src"
        vite = web / "node_modules/vite/bin/vite.js"
        if not vite.is_file():
            run(web, shutil.which("npm.cmd") or "npm", "ci", "--prefer-offline", "--no-audit", "--no-fund")
        # Never empty the imported online web_dist during verification.
        run(web, "node", str(vite), "build", "--outDir", str(work / "web_dist"))
        if not (work / "web_dist/index.html").is_file():
            raise RuntimeError("Missing frontend build")
    if "depth" in steps:
        run(QUEST, python, "-B", "Tools/DepthEngine/build.py", "test",
            ABPLAYER_MINGW_GXX=os.getenv("ABPLAYER_MINGW_GXX") or shutil.which("g++") or r"C:\msys64\mingw64\bin\g++.exe")
    if "dotnet" in steps:
        run(QUEST, "dotnet", "test", "Tools/PlaybackRules.Tests", "--artifacts-path", str(work / "dotnet"),
            "--configuration", "Release", DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1")
    if "unity" in steps:
        # PlayVerification.Run first imports/compiles and calls VerifyAndRenderStaticPreviews.
        play = work / "play"
        run(QUEST, python, "-B", str(ROOT / "scripts/unity_batch.py"), "--playmode", "--unity", env["UNITY_EDITOR"],
            "--scratch", str(play), "--suite", "all")
        for report in ("static_verification_report.json", "breakpoints_closed_loop_report.json"):
            result = json.loads((play / report).read_text(encoding="utf-8-sig"))
            if result.get("passed") is not True:
                raise RuntimeError(f"Unity gate failed: {report}")
            print(report, "OK", flush=True)
        log = (play / "play.log").read_text(encoding="utf-8", errors="replace")
        exception = re.search(r"(?m)^[\w.]+Exception:.*", log)
        if exception:
            raise RuntimeError(f"Unhandled Unity exception in {play / 'play.log'}: {exception[0]}")
    if "apk" in steps:
        run(ROOT, "pwsh", "-NoProfile", "-NonInteractive", "-File", "scripts/build_apk.ps1", "-BaselineCheck")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--desktop-only", action="store_true")
    group.add_argument("--only", nargs="+", choices=STEPS, help="rerun specific stages after a failure")
    args = parser.parse_args()
    steps = ("go",) if args.desktop_only else (args.only or STEPS)
    logs = DEV / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="tier1-", dir=logs))
    print("Isolated scratch:", work, flush=True)
    verify(steps, work)
    recycle(work)
    print("Tier 1 OK" if not args.only and not args.desktop_only else "Passed: " + ", ".join(steps))


if __name__ == "__main__":
    main()
