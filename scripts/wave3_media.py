"""Generate once for both Quest captures. All fixtures are synthetic, no media library access."""
from pathlib import Path
import hashlib
import subprocess
import sys


def fixtures(root):
    root.mkdir(parents=True, exist_ok=False)

    def encode(*args):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-n", *map(str, args)], check=True)

    # A moving grey background with a central binary frame number and cyan guards.
    # One code per frame in a 30 s cycle. Green = 1, magenta = 0.
    filters = ["hue=s=0"]
    for col in range(12):
        spec = f"drawbox=x={600+60*col}:y=490:w=60:h=100:t=fill:c="
        if col in (0, 11):
            filters.append(spec + "cyan")
        else:
            filters.append(spec + "magenta")
            filters.append(spec + f"lime:enable='mod(floor(n/{2**(col-1)}),2)'")
    encode("-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=30:d=30", "-vf", ",".join(filters),
           "-c:v", "h264_nvenc", "-pix_fmt", "yuv420p", "-g", 30, "-b:v", "5M",
           "-movflags", "+faststart", root / "mono.mp4")
    encode("-stream_loop", 41, "-i", root / "mono.mp4", "-c", "copy", "-movflags", "+faststart",
           root / "mono-long.mp4")
    for name, width, height, stack in (("a", 1920, 1080, "hstack"), ("tb", 1920, 1080, "vstack"),
                                       ("pano", 1920, 1920, "hstack"), ("pc5", 2560, 1440, "hstack")):
        graph = (f"scale={width}:{height},setsar=1,split=2[left][right];"
                 f"[right]crop=iw-12:ih:12:0,pad={width}:{height}:0:0[r];[left][r]{stack}")
        encode("-i", root / "mono.mp4", "-filter_complex", graph, "-c:v", "hevc_nvenc",
               "-tag:v", "hvc1", "-b:v", "16M", "-g", 30, "-movflags", "+faststart", root / (name + ".mp4"))
        if name in ("a", "pc5"):
            output = root / ("pc4" if name == "a" else "pc5")
            output.mkdir()
            encode("-i", root / (name + ".mp4"), "-c", "copy", "-hls_time", "2", "-hls_playlist_type",
                   "vod", "-hls_segment_filename", output / "%03d.ts", output / "index.m3u8")
    # A 360 degree field would put the two guard bars outside the headset's
    # field of view. Keep the same angular span as VR180 in both eye images.
    graph = ("scale=960:960,pad=1920:960:480:0,setsar=1,split=2[left][right];"
             "[right]crop=iw-6:ih:6:0,pad=1920:960:0:0[r];[left][r]hstack")
    encode("-i", root / "mono.mp4", "-filter_complex", graph, "-c:v", "hevc_nvenc",
           "-tag:v", "hvc1", "-b:v", "16M", "-g", 30, "-movflags", "+faststart", root / "pano360.mp4")
    for name in ("a", "b"):
        encode("-ss", 3, "-i", root / "mono.mp4", "-frames:v", 1, "-vf", "scale=480:270",
               root / (name + ".jpg"))
    from verify_playmode import make_media
    make_media(root, preset="panel-sweep")
    print("Fixture SHA256", digest(root))


def digest(root):
    sha = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if path.is_file():
            sha.update(path.relative_to(root).as_posix().encode())
            with path.open("rb") as data:
                sha.update(hashlib.file_digest(data, "sha256").digest())
    return sha.hexdigest()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "quest-apk/Tools"))
    fixtures(Path(sys.argv[1]).resolve())
