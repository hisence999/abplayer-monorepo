import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from app import main, releases


@pytest.fixture
def upstream(monkeypatch):
    data = b"fake desktop release"
    entry = dict(filename="ABPlayer-Desktop.exe", version="1.14.0", versionCode=releases.__version_code__ + 1,
                 sha256=hashlib.sha256(data).hexdigest())
    prefix = "/qy4747/abplayer-monorepo/releases/latest/download/"

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith(prefix):
                self.send_response(302)
                self.send_header("Location", "/assets/" + self.path[len(prefix):])
                self.end_headers()
                return
            if self.path == "/assets/latest.json":
                body = json.dumps({"avm": entry}).encode()
            elif self.path == "/assets/ABPlayer-Desktop.exe":
                body = data
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        monkeypatch.setattr(releases, "BASE", f"http://127.0.0.1:{server.server_port}" + prefix)
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield entry, data
        finally:
            server.shutdown()
            thread.join()


def test_redirect_and_verified_download(upstream):
    entry, data = upstream
    client = TestClient(main.app, base_url=f"http://127.0.0.1:{main._port()}", client=("127.0.0.1", 8765))
    check = client.get("/api/server/check-update").raise_for_status().json()
    assert check["update_available"] and check["latest"] == entry["version"]
    result = client.get(check["download_url"])
    assert result.status_code == 200 and result.content == data
    assert entry["filename"] in result.headers["Content-Disposition"]
    entry["sha256"] = "0" * 64
    assert client.get(check["download_url"]).status_code == 409
    bad = client.get(releases.check_update()["download_url"])
    assert bad.status_code == 502 and "SHA256" in bad.text and data not in bad.content
    entry["versionCode"] = releases.__version_code__
    assert not releases.check_update()["update_available"]
    entry["filename"] = "../foo.exe"
    assert releases.check_update()["error"]


def test_pico_local_only(monkeypatch):
    monkeypatch.setenv("ABPLAYER_PICO_TEST", "1")
    monkeypatch.setattr(releases, "_latest", lambda: pytest.fail("PICO queried the release channel"))
    monkeypatch.setattr(main.app.state, "bind_port", 18770, raising=False)
    client = TestClient(main.app, base_url="http://127.0.0.1:18770", client=("127.0.0.1", 8765))
    info = client.get("/api/server/info").raise_for_status().json()
    assert not info["update_feed"] and not info["update_repo"] and info["port"] == 18770
    check = client.get("/api/server/check-update").raise_for_status().json()
    assert not check["update_available"] and not check["download_url"] and "PICO" in check["error"]
    assert client.get("/api/server/download-update/" + "0" * 64).status_code == 409


def test_unreachable_release(monkeypatch):
    import socket
    with socket.socket() as bound:
        bound.bind(("127.0.0.1", 0))
        monkeypatch.setattr(releases, "BASE", f"http://127.0.0.1:{bound.getsockname()[1]}/")
        result = releases.check_update()
        assert result["error"] and not result["download_url"]
