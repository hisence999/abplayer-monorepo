import hashlib
import io
import zipfile

import pytest

from spatial_3d_server import dependencies
from spatial_3d_server.config import ServerConfig
from spatial_3d_server.pipeline.engine import Spatial3DEngine, _DEPTH_HF_MAP, _STEREO_GH_WEIGHTS, photo_only_install


def test_weight_hash_on_download_and_reuse(tmp_path, monkeypatch):
    path = tmp_path / "fixture.pth"
    good = b"v" * 32768
    bad = b"x" * len(good)
    monkeypatch.setitem(dependencies.CHECKPOINTS, path.name, hashlib.sha256(good).hexdigest())
    monkeypatch.setattr(dependencies, "_fetch", lambda _, dst: dst.write_bytes(bad))
    with pytest.raises(RuntimeError, match="SHA256"):
        dependencies.checkpoint("https://example.invalid", path)
    assert not list(tmp_path.iterdir())
    path.write_bytes(bad)
    monkeypatch.setattr(dependencies, "_fetch", lambda _, dst: dst.write_bytes(good))
    dependencies.checkpoint("https://example.invalid", path)
    assert path.read_bytes() == good

    def interrupted(_, dst):
        dst.write_bytes(bad)
        raise OSError("interrupted")

    monkeypatch.setattr(dependencies, "_fetch", interrupted)
    dependencies.checkpoint("https://example.invalid", path)
    path.write_bytes(bad)
    with pytest.raises(OSError, match="interrupted"):
        dependencies.checkpoint("https://example.invalid", path)
    assert not list(tmp_path.glob("*.part"))
    with pytest.raises(ValueError, match="未登记"):
        dependencies.checkpoint("https://example.invalid", tmp_path / "unknown.pth")


def test_model_mirror_is_opt_in_and_keeps_the_same_pin(tmp_path, monkeypatch):
    good = b"verified weights"
    path = tmp_path / "fixture.pth"
    monkeypatch.setitem(dependencies.CHECKPOINTS, path.name, hashlib.sha256(good).hexdigest())
    seen = []

    def fetch(url, part):
        seen.append(url)
        part.write_bytes(b"bad")

    monkeypatch.setattr(dependencies, "_fetch", fetch)
    hf = "https://huggingface.co/owner/repo/resolve/main/fixture.pth"
    gh = "https://github.com/nagadomi/nunif/releases/download/0.0.0/fixture.pth"
    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    with pytest.raises(RuntimeError, match="SHA256"):
        dependencies.checkpoint(hf, path)
    monkeypatch.setenv("HF_ENDPOINT", "https://hf-mirror.com")
    for url in (hf, gh):
        with pytest.raises(RuntimeError, match="SHA256"):
            dependencies.checkpoint(url, path)
    assert seen == [hf, hf.replace("huggingface.co", "hf-mirror.com"), gh]
    assert not list(tmp_path.iterdir())


def test_all_loadable_weights_have_pins(tmp_path, monkeypatch):
    engine = Spatial3DEngine(ServerConfig(cache_dir=tmp_path))
    files = set()
    monkeypatch.setattr("spatial_3d_server.pipeline.engine.checkpoint", lambda url, dst, **kw: files.add(dst.name))
    monkeypatch.setattr("spatial_3d_server.pipeline.engine.install_source", lambda *args, **kw: None)
    for divergence in (4, 7, 8):
        engine._prefetch_nunif_assets(str(tmp_path), list(_DEPTH_HF_MAP), list(_STEREO_GH_WEIGHTS), divergence)
    assert files == set(dependencies.CHECKPOINTS)
    assert all(len(bytes.fromhex(pin)) == 32 for pin in dependencies.CHECKPOINTS.values())


def test_photo_downloads_do_not_fetch_video_or_other_estimator(tmp_path, monkeypatch):
    engine = Spatial3DEngine(ServerConfig(cache_dir=tmp_path))
    engine._hub_model_dir = str(tmp_path)
    monkeypatch.setattr(engine, "_ensure_runtime_ready", lambda: None)
    downloads, sources = {}, []
    monkeypatch.setattr("spatial_3d_server.pipeline.engine.checkpoint", lambda url, dst, **kw: downloads.update({dst.name: url}))
    monkeypatch.setattr("spatial_3d_server.pipeline.engine.install_source", lambda src, dst, **kw: sources.append(src))
    engine.prepare_photo_assets("v3")
    assert sources == [dependencies.DA3]
    assert downloads["da3mono-large.safetensors"].endswith("/DA3MONO-LARGE/resolve/main/model.safetensors?download=true")
    assert "iw3_mlbw_l2s_d1_20250627.pth" in downloads and "iw3_row_flow_v3_sym_20250628.pth" in downloads
    assert not any("anything" in name for name in downloads)
    downloads.clear()
    sources.clear()
    engine.prepare_photo_assets("v2")
    assert sources == [dependencies.DA] and "depth_anything_v2_vits.pth" in downloads
    assert "iw3_mlbw_l2s_d1_20250627.pth" in downloads and "iw3_row_flow_v3_sym_20250628.pth" in downloads
    assert not any(name.startswith(("video_", "da3")) for name in downloads)

    checkpoints = tmp_path / "checkpoints"
    checkpoints.mkdir()
    (checkpoints / "depth_anything_v2_vits.pth").touch()
    assert photo_only_install(tmp_path, "VDA_S") and photo_only_install(tmp_path, "Any_V2_S")
    (tmp_path / "video-depth.txt").write_text("depth_anything_v2_vits.pth", "ascii")
    assert not photo_only_install(tmp_path, "Any_V2_S")
    (checkpoints / "video_depth_anything_vits.pth").touch()
    assert not photo_only_install(tmp_path, "VDA_S")


def test_headset_does_not_fetch_missing_or_damaged_assets(tmp_path, monkeypatch):
    monkeypatch.delenv("ABPLAYER_VENDOR_DIR", raising=False)
    engine = Spatial3DEngine(ServerConfig(cache_dir=tmp_path))
    engine._hub_model_dir = str(tmp_path)
    monkeypatch.setattr(dependencies, "_fetch", lambda *_: pytest.fail("unexpected download"))
    with pytest.raises(FileNotFoundError):
        engine._photo_estimator("Any_V3_Mono", 518)
    with pytest.raises(FileNotFoundError):
        engine._get_stereo_model("mlbw_l2", 4, local_only=True)
    path = tmp_path / "da3mono-large.safetensors"
    path.write_bytes(b"damaged")
    with pytest.raises(FileNotFoundError):
        dependencies.checkpoint("https://example.invalid", path, local_only=True)
    assert path.read_bytes() == b"damaged"


def source_fixture(monkeypatch, name="hubconf.py", corrupt=False):
    monkeypatch.setenv("PATH", "")
    body = b"import torch\n"
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("fixture-abc/" + name, body)
        z.writestr("fixture-abc/LICENSE", b"Copyright")
    archive = data.getvalue()
    tree = hashlib.sha256(b"hubconf.py\0" + hashlib.sha256(body).digest()).hexdigest()

    def fetch(url, dst):
        assert url == "https://codeload.github.com/nagadomi/fixture/zip/abc"
        dst.write_bytes(archive + b"x" if corrupt else archive)

    monkeypatch.setattr(dependencies, "_fetch", fetch)
    return dependencies.Source("fixture", "abc", hashlib.sha256(archive).hexdigest(), tree)


def test_source_install_without_git_and_verified_reuse(tmp_path, monkeypatch):
    src = source_fixture(monkeypatch)
    dst = tmp_path / "fixture"
    dependencies.install_source(src, dst)
    assert (dst / "LICENSE").read_bytes() == b"Copyright"
    monkeypatch.setattr(dependencies, "_fetch", lambda *_: pytest.fail("unexpected download"))
    dependencies.install_source(src, dst)
    (dst / "hubconf.py").write_bytes(b"modified")
    with pytest.raises(RuntimeError, match="不符"):
        dependencies.install_source(src, dst)
    assert (dst / "hubconf.py").read_bytes() == b"modified"


@pytest.mark.parametrize("name", ["../escape", "C:/escape", r"..\escape", "aux.py", "a:b"])
def test_source_rejects_unsafe_paths(tmp_path, monkeypatch, name):
    with pytest.raises(ValueError, match="路径"):
        dependencies.install_source(source_fixture(monkeypatch, name), tmp_path / "fixture")
    assert not list(tmp_path.iterdir())


def test_source_rejects_damaged_zip_before_install(tmp_path, monkeypatch):
    with pytest.raises(RuntimeError, match="SHA256"):
        dependencies.install_source(source_fixture(monkeypatch, corrupt=True), tmp_path / "fixture")
    assert not list(tmp_path.iterdir())


def test_bundled_vendor_offline_source_and_checkpoint(tmp_path, monkeypatch):
    vendor = tmp_path / "vendor"
    (vendor / "sources").mkdir(parents=True)
    (vendor / "checkpoints").mkdir(parents=True)
    monkeypatch.setenv("ABPLAYER_VENDOR_DIR", str(vendor))

    # Build a valid source zip and place it in vendor/sources/
    body = b"import torch\n"
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("fixture-abc/hubconf.py", body)
    archive = data.getvalue()
    tree = hashlib.sha256(b"hubconf.py\0" + hashlib.sha256(body).digest()).hexdigest()
    src = dependencies.Source("fixture", "abc", hashlib.sha256(archive).hexdigest(), tree)
    (vendor / "sources" / "fixture-abc.zip").write_bytes(archive)

    # Place a valid checkpoint in vendor/checkpoints/
    weight = b"bundled-iw3-weights"
    monkeypatch.setitem(dependencies.CHECKPOINTS, "iw3_fixture.pth", hashlib.sha256(weight).hexdigest())
    (vendor / "checkpoints" / "iw3_fixture.pth").write_bytes(weight)

    monkeypatch.setattr(dependencies, "_fetch", lambda *_: pytest.fail("offline vendor should not fetch"))
    out_src = tmp_path / "out_src"
    dependencies.install_source(src, out_src)
    assert (out_src / "hubconf.py").read_bytes() == body
    out_ckpt = tmp_path / "out_ckpt" / "iw3_fixture.pth"
    out_ckpt.parent.mkdir()
    dependencies.checkpoint("https://github.com/nagadomi/nunif/releases/download/0.0.0/iw3_fixture.pth", out_ckpt)
    assert out_ckpt.read_bytes() == weight

    # local_only=True must also unpack/copy verified offline vendor assets without network access.
    out_src_local = tmp_path / "out_src_local"
    engine = Spatial3DEngine(ServerConfig(cache_dir=tmp_path / "cache_local", nunif_dir=tmp_path / "nunif"))
    engine._verify_or_install_source(src, out_src_local, local_only=True)
    assert (out_src_local / "hubconf.py").read_bytes() == body
    out_ckpt_local = tmp_path / "out_ckpt_local" / "iw3_fixture.pth"
    engine._verify_or_fetch_checkpoint(
        "https://github.com/nagadomi/nunif/releases/download/0.0.0/iw3_fixture.pth",
        out_ckpt_local,
        local_only=True,
    )
    assert out_ckpt_local.read_bytes() == weight

    # Damaged destination checkpoint heals from verified vendor under local_only=True,
    # whereas damaged source directory must still refuse overwrite with RuntimeError.
    damaged_ckpt = tmp_path / "damaged_ckpt" / "iw3_fixture.pth"
    damaged_ckpt.parent.mkdir()
    damaged_ckpt.write_bytes(b"damaged-on-disk")
    engine._verify_or_fetch_checkpoint(
        "https://github.com/nagadomi/nunif/releases/download/0.0.0/iw3_fixture.pth",
        damaged_ckpt,
        local_only=True,
    )
    assert damaged_ckpt.read_bytes() == weight
    damaged_src = tmp_path / "damaged_src"
    damaged_src.mkdir()
    (damaged_src / "hubconf.py").write_bytes(b"tampered")
    with pytest.raises(RuntimeError):
        engine._verify_or_install_source(src, damaged_src, local_only=True)

    # Missing or tampered bundled files under local_only=True must fail closed with zero disk writes.
    (vendor / "checkpoints" / "iw3_fixture.pth").write_bytes(b"corrupted")
    (vendor / "sources" / "fixture-abc.zip").write_bytes(b"corrupted-zip")
    corrupt_ckpt_dir = tmp_path / "out_ckpt_corrupt"
    with pytest.raises(FileNotFoundError):
        engine._verify_or_fetch_checkpoint(
            "https://github.com/nagadomi/nunif/releases/download/0.0.0/iw3_fixture.pth",
            corrupt_ckpt_dir / "iw3_fixture.pth",
            local_only=True,
        )
    assert not corrupt_ckpt_dir.exists()
    corrupt_src_dir = tmp_path / "out_src_corrupt"
    with pytest.raises(FileNotFoundError):
        engine._verify_or_install_source(src, corrupt_src_dir, local_only=True)
    assert not corrupt_src_dir.exists()
    # Existing damaged checkpoint stays intact when vendor is also invalid under local_only=True.
    damaged_ckpt.write_bytes(b"damaged-keep")
    with pytest.raises(FileNotFoundError):
        dependencies.checkpoint(
            "https://github.com/nagadomi/nunif/releases/download/0.0.0/iw3_fixture.pth",
            damaged_ckpt,
            local_only=True,
        )
    assert damaged_ckpt.read_bytes() == b"damaged-keep"

    # ensure_photo_assets_ready must remain strictly read-only when large depth weights are missing,
    # even when vendor contains DA3 source and small iw3 weights.
    da3_body = b"da3 = True\n"
    da3_buf = io.BytesIO()
    with zipfile.ZipFile(da3_buf, "w") as z:
        z.writestr(f"{dependencies.DA3.name}-{dependencies.DA3.revision}/hubconf.py", da3_body)
    da3_archive = da3_buf.getvalue()
    da3_tree = hashlib.sha256(b"hubconf.py\0" + hashlib.sha256(da3_body).digest()).hexdigest()
    fake_da3 = dependencies.Source(
        dependencies.DA3.name,
        dependencies.DA3.revision,
        hashlib.sha256(da3_archive).hexdigest(),
        da3_tree,
        include_yaml=True,
    )
    monkeypatch.delenv("NUNIF_HOME", raising=False)
    monkeypatch.delenv("TORCH_HOME", raising=False)
    monkeypatch.setattr("spatial_3d_server.pipeline.engine.DA3", fake_da3)
    (vendor / "sources" / f"{fake_da3.name}-{fake_da3.revision}.zip").write_bytes(da3_archive)
    nunif_stub = tmp_path / "nunif_ro"
    (nunif_stub / "iw3").mkdir(parents=True)
    (nunif_stub / "iw3" / "__init__.py").write_text("", "utf-8")
    models_ro = tmp_path / "models_ro"
    models_ro.mkdir()
    eng_ro = Spatial3DEngine(ServerConfig(cache_dir=tmp_path / "cache_ro", nunif_dir=nunif_stub, models_dir=models_ro))
    with pytest.raises(FileNotFoundError):
        eng_ro.ensure_photo_assets_ready("v3")
    assert not list(models_ro.iterdir())

    # Tampered bundled file must not be trusted and should fall back to fetch when local_only=False.
    fetched = []
    monkeypatch.setattr(dependencies, "_fetch", lambda url, part: (fetched.append(url), part.write_bytes(weight)))
    out_ckpt2 = tmp_path / "out_ckpt2" / "iw3_fixture.pth"
    out_ckpt2.parent.mkdir()
    dependencies.checkpoint("https://github.com/nagadomi/nunif/releases/download/0.0.0/iw3_fixture.pth", out_ckpt2)
    assert len(fetched) == 1 and out_ckpt2.read_bytes() == weight


def test_ensure_nunif_importable_unpacks_from_vendor_dir(tmp_path, monkeypatch):
    nunif_dir = tmp_path / "vendor" / "nunif"
    calls = []

    def fake_install(src, dst):
        calls.append((src, dst))
        (dst / "iw3").mkdir(parents=True)
        (dst / "iw3" / "__init__.py").write_text("", "utf-8")

    monkeypatch.setattr("spatial_3d_server.pipeline.engine.install_source", fake_install)
    engine = Spatial3DEngine(ServerConfig(cache_dir=tmp_path / "cache", nunif_dir=nunif_dir))
    engine._ensure_nunif_importable()
    assert calls == [(dependencies.NUNIF, nunif_dir)]
    assert str(nunif_dir.resolve()) in __import__("sys").path


def test_prewarm_error_recovers_after_weights_appear(tmp_path):
    import threading
    import time
    from spatial_3d_server.job_manager import SpatialJobManager

    class RecoveringEngine:
        gpu_name = "Test GPU"
        gpu_profile_label = "Tier 2"
        pipeline_description = "test"

        def __init__(self, nunif_dir):
            self.nunif_dir = nunif_dir
            self.calls = 0

        def warmup(self):
            self.calls += 1
            if not (self.nunif_dir / "iw3" / "__init__.py").is_file():
                raise RuntimeError("missing nunif")

    nunif = tmp_path / "nunif"
    models = tmp_path / "models"
    cfg = ServerConfig(
        cache_dir=tmp_path / "cache",
        samples_dir=tmp_path / "samples",
        models_dir=models,
        nunif_dir=nunif,
        prewarm_gpu=True,
        allow_software_for_tests=True,
    )
    eng = RecoveringEngine(nunif)
    mgr = SpatialJobManager(config=cfg, engine=eng, feed_service=object())
    try:
        assert mgr.gpu_startup_done.wait(timeout=5)
        assert mgr.engine_state == "error"
        assert not mgr.maybe_recover_prewarm()
        (nunif / "iw3").mkdir(parents=True)
        (nunif / "iw3" / "__init__.py").write_text("", "utf-8")
        ckpts = models / "iw3" / "pretrained_models" / "hub" / "checkpoints"
        ckpts.mkdir(parents=True)
        (ckpts / "video_depth_anything_vits.pth").write_bytes(b"ok")
        assert mgr.maybe_recover_prewarm()
        deadline = time.monotonic() + 5
        while mgr.engine_state != "ready" and time.monotonic() < deadline:
            time.sleep(0.05)
        assert mgr.engine_state == "ready"
        assert eng.calls == 2
    finally:
        mgr.shutdown()


def test_fetch_emits_progress_lines(tmp_path, capsys, monkeypatch):
    import http.server
    import threading

    payload = b"z" * (256 * 1024)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy"):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setattr(dependencies.shutil, "which", lambda *_: None)
        part = tmp_path / "weights.pth.part"
        dependencies._fetch(f"http://127.0.0.1:{srv.server_port}/weights.pth", part)
        assert part.read_bytes() == payload
        out = capsys.readouterr().out
        assert "Downloading weights.pth 0.0%" in out
        assert "Downloading weights.pth 100.0%" in out
    finally:
        srv.shutdown()
