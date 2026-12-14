from pathlib import Path

from fastapi.testclient import TestClient
from app import main


def test_every_route(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from access_checks import check_routes
    check_routes(main.app, monkeypatch, main._port())


def test_remote_subtitle_paths(monkeypatch):
    monkeypatch.setenv("AVM_ACCESS_TOKEN", "fixture")
    client = TestClient(main.app, headers={"X-Access-Token": "fixture"}, client=("192.0.2.1", 1234))
    assert client.post("/api/subtitles/match", json={"directory": "C:/path"}).status_code == 403
    assert client.post("/api/subtitles/align", json={"items": [{"subtitle_path": "C:/path"}]}).status_code == 403


def test_health_tracks_verified_lan_peer_across_dynamic_ip(monkeypatch):
    from app.access import reset_lan_peer

    reset_lan_peer()
    monkeypatch.setenv("AVM_ACCESS_TOKEN", "fixture")
    port = main._port()
    local = TestClient(main.app, base_url=f"http://127.0.0.1:{port}", client=("127.0.0.1", 50000))

    # Before any authenticated LAN hit, local health reports no LAN peer.
    h0 = local.get("/api/health").json()
    assert h0["ok"] is True
    assert "lan_peer_ip" not in h0

    # Unauthenticated LAN hit must NOT record a peer.
    unauth = TestClient(main.app, base_url=f"http://192.0.2.5:{port}", client=("192.0.2.10", 50001))
    assert unauth.get("/api/health").status_code == 401
    assert "lan_peer_ip" not in local.get("/api/health").json()

    # Authenticated LAN hit records dynamic peer IP for localhost health, hidden from remote callers.
    quest1 = TestClient(
        main.app,
        base_url=f"http://192.0.2.5:{port}",
        headers={"X-Access-Token": "fixture"},
        client=("192.0.2.10", 50002),
    )
    remote_h = quest1.get("/api/health").json()
    assert remote_h["ok"] is True
    assert "lan_peer_ip" not in remote_h

    h1 = local.get("/api/health").json()
    assert h1["lan_peer_ip"] == "192.0.2.10"
    assert h1["lan_peer_active"] is True
    assert h1["lan_peer_seen"] is True

    # Dynamic DHCP IP change on Quest updates peer IP seamlessly via token auth.
    quest2 = TestClient(
        main.app,
        base_url=f"http://192.0.2.5:{port}",
        headers={"X-Access-Token": "fixture"},
        client=("192.0.2.88", 50003),
    )
    assert quest2.get("/api/health").status_code == 200
    h2 = local.get("/api/health").json()
    assert h2["lan_peer_ip"] == "192.0.2.88"
    assert h2["lan_peer_active"] is True
    reset_lan_peer()
