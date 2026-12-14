"""Builds AB Player native LiteRT 2.4.1 depth engine for Android ARM64 (.so) and Windows x86_64 (.dll),
and runs the native C++ host test suite against the real bundled DAV2-S WI8 .tflite models."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
THIRD_PARTY = ROOT / "third_party"

ANDROID_OUT = PROJECT / "Assets/Plugins/Android/libabplayer_depth.so"
WIN_OUT = PROJECT / "Assets/Plugins/x86_64/abplayer_depth.dll"
TEST_EXE = Path(tempfile.gettempdir()) / "abplayer_depth_engine_test.exe"

NDK_CLANG = Path(
    os.environ.get(
        "ABPLAYER_NDK_CLANG",
        r"D:\AndroidToolchain\android-sdk\ndk\28.2.13676358\toolchains\llvm\prebuilt\windows-x86_64\bin\aarch64-linux-android29-clang++.cmd",
    )
)
MINGW_GXX = Path(os.environ.get("ABPLAYER_MINGW_GXX", r"C:\msys64\mingw64\bin\g++.exe"))


def run(cmd: list[str], cwd: Path | None = None):
    print("+", " ".join(str(c) for c in cmd))
    subprocess.check_call([str(c) for c in cmd], cwd=str(cwd) if cwd else None)


def build_android():
    if not NDK_CLANG.exists():
        raise FileNotFoundError(f"Android NDK clang++ not found: {NDK_CLANG}")
    ANDROID_OUT.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        NDK_CLANG,
        "-std=c++17",
        "-O2",
        "-fPIC",
        "-fvisibility=hidden",
        "-fvisibility-inlines-hidden",
        "-fno-exceptions",
        "-fno-rtti",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-Wno-macro-redefined",
        "-shared",
        "-static-libstdc++",
        f"-I{ROOT}",
        f"-I{THIRD_PARTY}",
        ROOT / "DepthEngine.cpp",
        "-llog",
        "-ldl",
        "-lm",
        "-Wl,--no-undefined,--exclude-libs,ALL,--build-id=sha1,-z,max-page-size=16384,-soname,libabplayer_depth.so,-s",
        "-o",
        ANDROID_OUT,
    ]
    run(cmd)
    llvm_strip = NDK_CLANG.parent / ("llvm-strip" + (".exe" if os.name == "nt" else ""))
    if llvm_strip.exists():
        run([llvm_strip, "--strip-unneeded", ANDROID_OUT])
    print(f"Built Android ARM64 plugin: {ANDROID_OUT} ({ANDROID_OUT.stat().st_size:,} bytes)")


def build_windows():
    if not MINGW_GXX.exists():
        raise FileNotFoundError(f"MSYS2 MinGW64 g++ not found: {MINGW_GXX}")
    WIN_OUT.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        MINGW_GXX,
        "-std=c++17",
        "-O2",
        "-fvisibility=hidden",
        "-fvisibility-inlines-hidden",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-Wno-attributes",
        "-shared",
        "-static",
        "-static-libgcc",
        "-static-libstdc++",
        f"-I{ROOT}",
        f"-I{THIRD_PARTY}",
        ROOT / "DepthEngine.cpp",
        "-Wl,--kill-at,-s",
        "-o",
        WIN_OUT,
    ]
    run(cmd)
    print(f"Built Windows x86_64 plugin: {WIN_OUT} ({WIN_OUT.stat().st_size:,} bytes)")


def build_and_run_tests():
    TEST_EXE.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        MINGW_GXX,
        "-std=c++17",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-static",
        "-static-libgcc",
        "-static-libstdc++",
        f"-I{ROOT}",
        ROOT / "tests/depth_engine_test.cpp",
        "-o",
        TEST_EXE,
    ]
    run(cmd)
    env = os.environ.copy()
    env["PATH"] = str(WIN_OUT.parent) + os.pathsep + env.get("PATH", "")
    print("+ running depth_engine_test.exe")
    subprocess.check_call([str(TEST_EXE), str(WIN_OUT), str(PROJECT / "Assets/StreamingAssets/Depth")], env=env)


def main():
    args = set(sys.argv[1:])
    do_all = not args or "all" in args
    if do_all or "android" in args:
        build_android()
    if do_all or "windows" in args:
        build_windows()
    if do_all or "test" in args:
        build_and_run_tests()


if __name__ == "__main__":
    main()
