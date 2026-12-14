"""Read one in-memory cookie jar from stdin so yt-dlp cannot recreate files after logout."""

import io
import sys

from yt_dlp import YoutubeDL, parse_options


def main() -> int:
    cookies = sys.stdin.buffer.read().decode("utf-8")
    options = parse_options(["--ignore-config", *sys.argv[1:]])
    with YoutubeDL(options.ydl_opts) as ydl:
        if cookies:
            # The Windows text-mode pipe sends CRLF. A stray CR invalidates the HTTP header.
            ydl.cookiejar.load(io.StringIO(cookies, newline=None))
        return ydl.download(options.urls)


if __name__ == "__main__":
    raise SystemExit(main())
