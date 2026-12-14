"""Probe real ASGI routes without executing destructive handlers."""
import re

from fastapi.testclient import TestClient
from starlette.responses import Response
from starlette.routing import Mount


def check_routes(app, monkeypatch, port):
    supplied = "synthetic-credential"
    monkeypatch.setenv("AVM_ACCESS_TOKEN", supplied)
    good = {"X-Access-Token": supplied}
    paths = []

    async def reached(scope, receive, send):
        await Response(status_code=204, headers={"local": str(scope["state"]["is_local"])})(scope, receive, send)

    def visit(routes, prefix=""):
        for route in routes:
            path = prefix + re.sub(r"\{[^}]+\}", "1", route.path)
            if isinstance(route, Mount) and route.routes:
                visit(route.routes, path)
                continue
            monkeypatch.setattr(route, "handle", reached)
            if isinstance(route, Mount):
                path += "/fixture.js"
            for method in getattr(route, "methods", None) or ["GET"]:
                paths.append((method, path))

    visit(app.routes)
    assert len(paths) > 20
    base = f"http://127.0.0.1:{port}"
    # Do not enter lifespan here. Production workers are exercised by the API suites.
    remote = TestClient(app, base_url=base, client=("192.0.2.10", 3210), follow_redirects=False)
    local = TestClient(app, base_url=base, client=("127.0.0.1", 3210), follow_redirects=False)
    try:
        for method, path in paths:
            assert remote.request(method, path).status_code == 401, (method, path)
            response = remote.request(method, path, headers=good)
            assert (response.status_code, response.headers.get("local")) == (204, "False"), (method, path)
        assert remote.get("/?token=" + supplied, headers={"Cookie": "avm_token=" + supplied}).status_code == 401
        assert remote.get("/", headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 401
        assert remote.get("/", headers={"X-Access-Token": "wrong"}).status_code == 401
        for headers in ({"Origin": "https://outside.test"}, {"Origin": "null"}, {"Origin": ""},
                        {"Host": f"outside.test:{port}"}, {"Host": "127.0.0.1:1"}):
            denied = local.get("/", headers=headers)
            assert denied.status_code == 401 and "access-control-allow-origin" not in denied.headers
            assert local.get("/", headers={**headers, **good}).headers["local"] == "False"
        for host in ("localhost", "127.0.0.1"):
            url = f"http://{host}:{port}"
            assert local.get(url + "/", headers={"Origin": url}).headers["local"] == "True"
            assert local.get(url + "/").headers["local"] == "True"
    finally:
        remote.close()
        local.close()
