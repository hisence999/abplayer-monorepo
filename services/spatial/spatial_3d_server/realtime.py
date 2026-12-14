"""A VOD view of a progressive conversion. Times use the encoder's exact GOP grid."""
from __future__ import annotations

import math
import subprocess
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from .pipeline.hls_writer import segment_frames

# Media3 DefaultLoadControl(2.5s..10s) pauses segment fetches for ~7.5-10s once buffered,
# and window prefetch switches early; keep seek segments warm across buffer cycles & short pauses.
SEEK_IDLE_SECONDS = 30.0
SEEK_COVER_AHEAD_SEGMENTS = 3


@dataclass(frozen=True)
class Timeline:
    duration: float
    period: float
    count: int

    @classmethod
    def create(cls, duration: float, source_rate: str, fps: float, seconds: float) -> Timeline | None:
        if not 0 < duration < math.inf or not 0 < fps < math.inf or not 0 < seconds < math.inf:
            return None
        # The GPU profile can decimate 60 -> 30 etc. The status FPS is rounded.
        try:
            rate = Fraction(source_rate)
        except (ValueError, ZeroDivisionError):
            return None
        if rate <= 0:
            return None
        output = rate / max(1, round(float(rate) / fps))
        gop = segment_frames(fps, seconds)
        period = float(gop / output)
        count = math.ceil(round(duration * float(output)) / gop)
        if not 0 < count <= 86400 or abs(float(output) - fps) > .001:
            return None
        return cls(duration, period, count)

    def manifest(self) -> str:
        last = self.duration - (self.count - 1) * self.period
        lines = ["#EXTM3U", "#EXT-X-VERSION:6", "#EXT-X-PLAYLIST-TYPE:VOD",
                 "#EXT-X-INDEPENDENT-SEGMENTS", f"#EXT-X-TARGETDURATION:{math.ceil(max(last, self.period))}"]
        for number in range(self.count):
            duration = last if number == self.count - 1 else self.period
            lines.append(f"#EXTINF:{duration:.6f},\n{number}.ts")
        return "\n".join(lines) + "\n#EXT-X-ENDLIST\n"


@dataclass
class SequentialRead:
    """Identify the current linear encode, including its catch-up after a seek."""
    segments: int = 0


@dataclass
class SeekWindow:
    job: str
    first: int
    stop: int
    produced: int = 0
    cancelled: threading.Event = field(default_factory=threading.Event)
    finished: bool = False
    requested: int = -1
    last_request: float = field(default_factory=time.monotonic)

    @classmethod
    def start(cls, job: str, number: int, timeline: Timeline) -> SeekWindow:
        return cls(job, number, min(timeline.count, number + max(2, round(20 / timeline.period))))

    def touch(self) -> None:
        self.last_request = time.monotonic()

    def read(self, number: int) -> None:
        self.last_request = time.monotonic()
        if self.first <= number < self.stop:
            self.requested = max(self.requested, number)

    def needs_next(self, timeline: Timeline) -> bool:
        # Reserve enough seconds for starting the next FFmpeg/GPU pipeline and LAN transfer.
        return (self.finished and not self.cancelled.is_set() and self.stop < timeline.count
                and self.first + self.produced == self.stop and self.first <= self.requested
                and (self.stop - self.requested) * timeline.period <= 8)

    def covers(self, job: str, number: int) -> bool:
        # Reuse sequential prefetch and in-flight cold-start windows. A distant jump still seeks immediately.
        return (self.job == job and not self.cancelled.is_set() and not self.finished
                and self.first <= number < self.stop
                and number <= self.first + self.produced + SEEK_COVER_AHEAD_SEGMENTS)


class SegmentCache:
    """Bounded, process-local seek data. The job's persisted prefix stays contiguous."""

    def __init__(self, limit: int = 256 << 20):
        self.limit = limit
        self.size = 0
        self._data: OrderedDict[tuple[str, int], bytes] = OrderedDict()

    def put(self, job: str, index: int, data: bytes, *, min_keep: int | None = None) -> None:
        if not data or len(data) > self.limit:
            raise ValueError("Invalid seek segment size")
        key = (job, index)
        self.size += len(data) - len(self._data.pop(key, b""))
        self._data[key] = data
        while self.size > self.limit:
            victim = None
            if min_keep is not None:
                for cand in self._data:
                    if cand != key and (cand[0] != job or cand[1] < min_keep):
                        victim = cand
                        break
            if victim is not None:
                self.size -= len(self._data.pop(victim))
            else:
                self.size -= len(self._data.popitem(last=False)[1])

    def get(self, job: str, index: int) -> bytes | None:
        key = (job, index)
        if key in self._data:
            self._data.move_to_end(key)
            return self._data[key]
        return None

    def discard(self, job: str) -> None:
        for key in tuple(self._data):
            if key[0] == job:
                self.size -= len(self._data.pop(key))


def scrub_frame(ffmpeg: str, source: Path, seconds: float, layout: str = "2d") -> bytes:
    """Use the original or one eye of a restored segment, independent of GPU work."""
    seek = ["-ss", f"{seconds:.3f}"]
    inputs = ["-i", str(source)]
    crop = {"sbs": "crop=iw/2:ih:0:0,", "ou": "crop=iw:ih/2:0:0,"}.get(layout, "")
    result = subprocess.run(
        [ffmpeg, "-nostdin", "-v", "error", "-threads", "2",
         *(inputs + seek if crop else seek + inputs), "-an", "-sn", "-frames:v", "1", "-vf",
         crop + "scale=320:180:force_original_aspect_ratio=decrease,pad=320:180:(ow-iw)/2:(oh-ih)/2",
         "-c:v", "mjpeg", "-threads", "1", "-q:v", "5", "-f", "image2pipe", "pipe:1"],
        capture_output=True, timeout=3, check=True,
    )
    if not result.stdout:
        raise ValueError("No preview frame")
    return result.stdout
