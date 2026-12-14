"""删除、扫描、身份回归。只使用临时库和合成媒体。"""
import copy
import os
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app import cli, config, db, dedupe, file_actions, main, scanner, store
from app.jobs import SCAN
from app.roots import norm_win_path


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    for name in ("AVM_READ_ONLY", "AVM_LIBRARY_ID", "AVM_HOST", "AVM_ACCESS_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    for name in ("DATA_DIR", "COVER_DIR", "AVATAR_DIR", "FANART_DIR", "REMUX_DIR"):
        monkeypatch.setattr(config, name, tmp_path / name)
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "library.db")
    monkeypatch.setattr(db, "DB_PATH", config.DB_PATH)
    monkeypatch.setattr(db, "_INITIALIZED", False)
    monkeypatch.setattr(db, "_LIBRARY_ID", "")
    settings = copy.deepcopy(config.DEFAULT_CONFIG)
    settings["server"].update(require_token_remote=True, access_token="synthetic-token")
    media = tmp_path / "media"
    media.mkdir()
    settings["library"].update(paths=[str(media)], min_size_mb=0, missing_grace_days=0, auto_scrape=False)
    monkeypatch.setattr(config, "_CACHE", settings)
    monkeypatch.setattr(scanner, "import_local_nfo_after_scan", lambda cb: 0)
    monkeypatch.setattr(scanner, "batch_local_covers", lambda cb: None)
    SCAN.reset()
    yield media
    SCAN.reset()


@pytest.fixture
def client():
    test = TestClient(main.app, base_url=f"http://127.0.0.1:{main._port()}", client=("127.0.0.1", 1234))
    yield test
    test.close()


def add(path, fid, data=b"live", *, movie=1, missing=False, quick=0, alias=None):
    if data is not None:
        path.write_bytes(data)
    with db.db() as conn:
        conn.execute("INSERT OR IGNORE INTO movies(id,key,title) VALUES(?,?,?)", (movie, str(movie), "test"))
        conn.execute(
            "INSERT INTO movie_files(id,movie_id,path,filename,size,mtime,missing,missing_since,quick_hash) "
            "VALUES(?,?,?,?,?,?,?,'2000-01-01',?)",
            (fid, movie, alias or str(path), path.name, len(data or b""),
             path.stat().st_mtime if data else 0, int(missing), quick))
        store.refresh_aggregate(conn, movie)
    return path


def rows():
    with db.db() as conn:
        return dict(conn.execute("SELECT id,missing FROM movie_files"))


def recycle(path):
    p = Path(path)
    p.rename(p.with_suffix(".recycled"))


def test_missing_record_only_zero_hash_equal_size(client, isolate, monkeypatch):
    # 缺失标记与实际磁盘可能不同，恢复的文件也必须原样保留。
    paths = [add(isolate / f"test{i}.mp4", i, missing=(i == 1)) for i in (1, 2, 3)]
    monkeypatch.setattr(dedupe, "file_stamp", lambda *_: pytest.fail("不应检查磁盘"))
    monkeypatch.setattr(file_actions, "_send_to_trash", lambda *_: pytest.fail("不应操作磁盘"))
    broken = client.get("/api/quality").json()["broken"]
    assert [(f["file_id"], f["missing"]) for f in broken] == [(1, True)]
    assert client.post("/api/files/delete-records", json={"target_file_ids": [1, 2]}).status_code == 400
    assert client.post("/api/files/delete", json={"target_file_ids": [1]}).status_code == 400
    assert client.post("/api/files/delete-records", json={"target_file_ids": [1]}).json()["deleted_ids"] == [1]
    assert rows() == {2: 0, 3: 0}
    assert all(p.read_bytes() == b"live" for p in paths)


@pytest.mark.parametrize("quick", [0, None])
def test_invalid_exact_fingerprint_and_old_implicit_deletes_fail_closed(client, isolate, quick):
    files = [add(isolate / f"{i}.mp4", i, quick=quick) for i in (1, 2)]
    with db.db() as conn:
        assert not dedupe.find_exact_duplicates(conn)
    group = {"kind": "exact", "keep_file_id": 1}
    for api in ("/api/dedup/resolve", "/api/files/delete"):
        for body in (group, {**group, "delete_files": True}, {**group, "target_file_ids": [2]}):
            assert client.post(api, json=body).status_code == 400
    for flag in ("delete_file", "trash_file"):
        assert client.delete(f"/api/movies/1?{flag}=true").status_code == 400
    for ids in ([], "1", [True], ["2"], [1, 1], [0], [-1], [2**63]):
        assert client.post("/api/files/delete", json={"target_file_ids": ids}).status_code == 400
    assert client.post("/api/files/delete", json={"target_file_ids": [2], "to_recycle_bin": "false"}).status_code == 400
    assert rows() == {1: 0, 2: 0}
    assert all(p.exists() for p in files)


def test_one_of_three_versions_no_expansion(client, isolate, monkeypatch):
    good = add(isolate / "good.mp4", 1, b"x" * 100)
    low = add(isolate / "low.mp4", 2, b"x" * 10)
    other = add(isolate / "other.mp4", 3, b"x" * 90)
    foreign = add(isolate / "foreign.mp4", 4, movie=2)
    monkeypatch.setattr(file_actions, "_send_to_trash", recycle)
    item, = client.get("/api/quality").json()["version_loser"]
    body = {"kind": "version", "keep_file_id": item["keep_file_id"], "target_file_ids": [item["file_id"]]}
    for invalid in ({"expected_paths": [str(other)]}, {"target_file_ids": [2, 4]}, {"target_file_ids": [1]}):
        assert client.post("/api/files/delete", json={**body, **invalid}).status_code == 400
    result = client.post("/api/files/delete", json={**body, "expected_paths": [item["path"]]}).json()
    assert result == {"ok": True, "deleted_ids": [2], "failed": []}
    assert rows() == {1: 0, 3: 0, 4: 0}
    assert not low.exists() and all(p.exists() for p in (good, other, foreign))
    with db.db() as conn:
        assert db.query_one(conn, "SELECT file_count,size FROM movies WHERE id=1") == {"file_count": 2, "size": 190}


def test_same_size_sample_collision_rejected_on_scan_and_again_before_delete(client, isolate, monkeypatch):
    end = b"x" * 262144
    first = add(isolate / "first.mp4", 1, end + b"a" + end, quick=-9)
    same = add(isolate / "same.mp4", 2, first.read_bytes(), quick=-9, movie=2)
    other = add(isolate / "different.mp4", 3, end + b"b" + end, quick=-9, movie=3)
    assert scanner._compute_quick_hash(str(first), first.stat().st_size) == scanner._compute_quick_hash(str(other), other.stat().st_size)
    with db.db() as conn:
        group, = dedupe.find_exact_duplicates(conn)
        assert {f["id"] for f in group["files"]} == {1, 2}
        assert len(store.health_check(conn)["duplicates"]) == 1
    monkeypatch.setattr(file_actions, "_send_to_trash", recycle)
    body = {"kind": "exact", "keep_file_id": 1, "target_file_ids": [2, 3]}
    assert client.post("/api/files/delete", json=body).status_code == 400
    assert rows() == {1: 0, 2: 0, 3: 0}
    assert client.post("/api/files/delete", json={**body, "target_file_ids": [2]}).json()["deleted_ids"] == [2]
    assert not same.exists() and first.exists() and other.exists()


def test_partial_recycle_failure_never_loses_record(client, isolate, monkeypatch):
    first = add(isolate / "ok.mp4", 1)
    second = add(isolate / "busy.mp4", 2)
    def partial(path):
        if path == str(second):
            raise PermissionError("occupied")
        recycle(path)
    monkeypatch.setattr(file_actions, "_send_to_trash", partial)
    response = client.post("/api/files/delete", json={"target_file_ids": [1, 2]}).json()
    assert response == {"ok": False, "deleted_ids": [1], "failed": [
        {"id": 2, "path": str(second), "error": "occupied"}]}
    assert rows() == {2: 0}
    assert not first.exists() and second.read_bytes() == b"live"


def test_filtered_and_case_variant_paths_survive_scan(isolate):
    p = isolate / "TEST-007.mp4"
    key = str(p).replace("\\", "/").upper().replace("/TEST-", "/./TEST-")
    assert norm_win_path(key) == norm_win_path(p)
    add(p, 1, alias=key)
    add(isolate / "old.mp4", 2, missing=True)
    config._CACHE["library"]["min_size_mb"] = 10
    assert scanner.run_scan()["missing"] == 0
    assert rows() == {1: 0, 2: 1}
    with db.db() as conn:
        assert store.prune_missing(conn, {str(p), str(isolate / "OLD.mp4")}, [str(isolate)]) == 0
    config._CACHE["library"]["min_size_mb"] = 0
    assert scanner.run_scan(incremental=False)["errors"] == 0
    assert rows() == {1: 0, 2: 0}


@pytest.mark.parametrize("error", [PermissionError, OSError])
def test_incomplete_subtree_excluded_from_mark_and_prune(isolate, monkeypatch, error):
    locked = isolate / "hidden"
    locked.mkdir()
    add(locked / "live.mp4", 1, None)
    add(locked / "missing.mp4", 2, None, missing=True)
    add(isolate / "gone.mp4", 3, None)
    scandir = os.scandir
    def guarded(path):
        if path == str(locked):
            raise error("not readable")
        return scandir(path)
    monkeypatch.setattr(os, "scandir", guarded)
    result = scanner.run_scan()
    assert result["incomplete_dirs"] == [norm_win_path(locked)]
    assert result["missing"] == 1 and result["cleaned"]["files"] == 1
    assert rows() == {1: 0, 2: 1}


def test_cancel_during_scan_never_marks_or_prunes(isolate, monkeypatch):
    add(isolate / "gone.mp4", 1, None)
    def cancelled(*args, **kwargs):
        SCAN.cancel()
        yield str(isolate / "absent.mp4")
    monkeypatch.setattr(scanner, "iter_video_files", cancelled)
    monkeypatch.setattr(store, "prune_missing", lambda *_a, **_k: pytest.fail("取消后进入清理"))
    assert scanner.run_scan()["cancelled"]
    assert SCAN.is_cancelled() and not SCAN.running
    assert rows() == {1: 0}


def test_auto_cleanup_off_and_quick_check_permission_error(isolate, monkeypatch):
    p = add(isolate / "gone.mp4", 1, None)
    (isolate / "marker.txt").write_text("present")
    config._CACHE["library"]["auto_cleanup"] = False
    original = os.stat
    def stat(path, *args, **kwargs):
        if path == str(p):
            raise PermissionError("denied")
        return original(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(os, "stat", stat)
        with db.db() as conn:
            assert store.check_missing_files(conn)["marked"] == 0
    result = scanner.run_scan()
    assert result["missing"] == 1 and rows() == {1: 1}


def test_identity_persisted_health_lightweight_and_token_checked_on_loopback(client, monkeypatch):
    identity = str(uuid.uuid4())
    monkeypatch.setenv("AVM_LIBRARY_ID", identity)
    monkeypatch.setenv("AVM_ACCESS_TOKEN", "override-token")
    db.init_db()
    monkeypatch.setenv("AVM_LIBRARY_ID", str(uuid.uuid4()))
    db._INITIALIZED = False
    db.init_db()
    with db.db() as conn:
        assert db.scalar(conn, "SELECT value FROM meta WHERE key='library_id'") == identity
    monkeypatch.setattr(db, "_open_database", lambda: pytest.fail("健康检查不应重开数据库"))
    for host, scope in (("127.0.0.1", "loopback"), ("::1", "loopback"), ("0.0.0.0", "lan")):
        monkeypatch.setenv("AVM_HOST", host)
        body = client.get("/api/health").json()
        assert body == {"ok": True, "library_id": identity, "db_path": str(db.DB_PATH),
                        "bind_scope": scope, "version": main.__version__}
    for conn in [client, TestClient(main.app, client=("192.0.2.1", 1234))]:
        assert conn.get("/api/quest/verify").status_code == 401
        assert conn.get("/api/quest/verify", headers={"X-Access-Token": "synthetic-token"}).status_code == 401
        assert conn.get("/api/quest/verify", headers={"X-Access-Token": "override-token"}).json() == {
            "ok": True, "library_id": identity}
    config._CACHE["server"]["require_token_remote"] = False
    assert client.get("/api/quest/verify").status_code == 401
    assert client.get("/api/quest/verify", headers={"X-Access-Token": "bad"}).status_code == 401


def test_readonly_legacy_library_not_modified(client, monkeypatch):
    with closing(sqlite3.connect(db.DB_PATH)) as conn:
        conn.execute("CREATE TABLE movies(id INTEGER)")
    original = db.DB_PATH.read_bytes()
    monkeypatch.setenv("AVM_READ_ONLY", "1")
    main._startup()
    assert uuid.UUID(client.get("/api/health").json()["library_id"]) == uuid.UUID(db.library_id())
    assert client.post("/api/files/delete", json={"target_file_ids": [1]}).status_code == 403
    with pytest.raises(sqlite3.OperationalError), db.db() as conn:
        conn.execute("INSERT INTO movies VALUES (1)")
    assert db.DB_PATH.read_bytes() == original


def test_backup_uses_selected_library_and_includes_wal(tmp_path, monkeypatch):
    path = tmp_path / "alternate.db"
    monkeypatch.setattr(db, "DB_PATH", path)
    with db.db() as conn:
        conn.execute("INSERT INTO movies(key) VALUES ('latest')")
        conn.commit()
        main._backup_database()
        snap, = tmp_path.glob("alternate.db.bak????????")
        with closing(sqlite3.connect(snap)) as backup:
            assert db.scalar(backup, "SELECT value FROM meta WHERE key='library_id'") == db.library_id()
            assert db.scalar(backup, "SELECT key FROM movies") == "latest"


def test_startup_and_cli_never_log_token(monkeypatch, capsys):
    monkeypatch.setenv("AVM_ACCESS_TOKEN", "synthetic-remote-secret")
    monkeypatch.setattr(main, "_start_auto_scan", lambda: None)
    monkeypatch.setattr(main, "_backup_database", lambda: None)
    monkeypatch.setattr(main, "_record_version", lambda: None)
    monkeypatch.setattr(main.app.state, "bind_host", "0.0.0.0", raising=False)
    monkeypatch.setattr(main.app.state, "bind_port", 18770, raising=False)
    server = Mock()
    monkeypatch.setattr("uvicorn.run", server)
    cli.main(["serve", "--host", "0.0.0.0", "--port", "18770", "--no-browser"])
    main._startup()
    assert server.call_args.kwargs["access_log"] is False
    assert "synthetic-remote-secret" not in capsys.readouterr().out
