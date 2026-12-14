"""Shared stream-proxy primitives (MediaRouteError, MediaRead, FFmpeg input builder)."""

from __future__ import annotations


class MediaRouteError(RuntimeError):
    """An operator-readable error without private headers or signed media URLs."""


class MediaRead:
    def __init__(self, status, headers, body, close):
        self.status, self.headers, self.body, self.close = status, headers, body, close


def ffmpeg_inputs(ffmpeg: str, urls: list[str]) -> list[str]:
    cmd = [ffmpeg, "-nostdin", "-v", "error", "-y"]
    for url in urls:
        cmd.extend(["-http_proxy", "", "-rw_timeout", "20000000", "-i", url])
    return cmd + ["-map", "0:v:0", "-map", "1:a:0" if len(urls) > 1 else "0:a:0", "-c", "copy", "-strict", "-2"]
