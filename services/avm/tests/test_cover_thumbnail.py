import io
import os
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from starlette.requests import Request

from app import api


class CoverThumbnailTests(unittest.TestCase):
    def test_width_revision_and_original(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cover.png"
            Image.new("RGBA", (800, 536), (49, 95, 128, 77)).save(path)
            row = {"code": "demo", "title": "demo", "cover": path.name}

            def get(width=None, tag=None):
                headers = [(b"if-none-match", tag.encode())] if tag else []
                request = Request({"type": "http", "headers": headers})
                return api.get_cover(1, request, width)

            with patch.object(api, "db", return_value=nullcontext(None)), \
                 patch.object(api, "query_one", return_value=row), \
                 patch.object(api.images, "cover_path", return_value=path):
                original = get()
                self.assertEqual(original.path, path)
                thumb = get(480, original.headers["etag"])
                self.assertEqual(thumb.status_code, 200)
                with Image.open(io.BytesIO(thumb.body)) as image:
                    self.assertEqual(image.size, (480, 322))
                    self.assertEqual(image.getpixel((100, 100))[3], 77)
                self.assertEqual(get(480, thumb.headers["etag"]).status_code, 304)
                smaller = get(240, thumb.headers["etag"])
                self.assertNotEqual(smaller.headers["etag"], thumb.headers["etag"])
                self.assertNotEqual(smaller.body, thumb.body)
                previous_time = path.stat().st_mtime_ns
                Image.new("RGB", (90, 140), "green").save(path)
                os.utime(path, ns=(previous_time, previous_time + 2_000_000_000))
                updated = get(480, thumb.headers["etag"])
                self.assertEqual(updated.status_code, 200)
                with Image.open(io.BytesIO(updated.body)) as image:
                    self.assertEqual(image.size, (90, 140))
                self.assertEqual(updated.media_type, "image/jpeg")
