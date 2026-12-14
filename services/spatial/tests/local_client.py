from fastapi.testclient import TestClient


def local_client(app):
    return TestClient(app, base_url=f"http://127.0.0.1:{app.state.config.port}", client=("127.0.0.1", 4321))


def synthetic_cdn(monkeypatch, server):
    from spatial_3d_server import bili_http
    send = bili_http._send

    def local_send(request, host, port, address, timeout):
        assert host == "fixture.bilivideo.com"
        return send(request, host, server.server_port, "127.0.0.1", timeout)

    monkeypatch.setattr(bili_http, "_send", local_send)
    monkeypatch.setattr(bili_http, "public_address", lambda *_: "fixture")
    return "http://fixture.bilivideo.com"
