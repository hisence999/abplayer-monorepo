"""Run the producer/render/Unity lifetime test without a headset.

python Tools/VulkanSurface/tests/run.py "<Unity Editor Data directory>" --cxx g++
Requires a host C++17 compiler (MinGW g++ on Windows) and Unity's Android NDK.
"""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


@contextmanager
def build_directory():
    scratch = os.environ.get("ABPLAYER_VERIFY_SCRATCH")
    if scratch:
        Path(scratch).mkdir(parents=True, exist_ok=True)
    if os.name != "nt" and not scratch:
        with tempfile.TemporaryDirectory(prefix="abplayer-vulkan-test-") as directory:
            yield Path(directory)
        return
    build = Path(tempfile.mkdtemp(prefix="abplayer-vulkan-test-", dir=scratch)).resolve()
    try:
        yield build
    finally:
        if not scratch:
            command = ("Add-Type -AssemblyName Microsoft.VisualBasic; "
                       "[Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory("
                       "$env:ABPLAYER_VULKAN_TEST, 'OnlyErrorDialogs', 'SendToRecycleBin', 'ThrowException')")
            subprocess.run(["pwsh", "-NoProfile", "-Command", command],
                           env=dict(os.environ, ABPLAYER_VULKAN_TEST=str(build)), check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("unity_data", type=Path)
    parser.add_argument("--cxx", default="c++")
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[1]
    editor = args.unity_data.resolve()
    llvm = editor / "PlaybackEngines/AndroidPlayer/NDK/toolchains/llvm/prebuilt"
    sysroot, = llvm.glob("*/sysroot/usr/include")
    with build_directory() as build:
        # Use the pinned Vulkan/JNI declarations without replacing host libc headers.
        for name in ("vulkan", "vk_video"):
            shutil.copytree(sysroot / name, build / name)
        shutil.copy2(sysroot / "jni.h", build / "jni.h")
        executable = build / "bridge-test.exe"
        subprocess.run([args.cxx, "-std=c++17", "-DVK_USE_PLATFORM_ANDROID_KHR",
                        "-I", str(build), "-I", str(source / "tests/include"),
                        "-I", str(editor / "PluginAPI"), "-I", str(source),
                        "VulkanFrames.cpp", "VulkanSurface.cpp", "tests/bridge_test.cpp",
                        "-o", str(executable)], cwd=source, check=True)
        subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    main()
