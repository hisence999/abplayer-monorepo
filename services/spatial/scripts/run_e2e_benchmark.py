from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from spatial_3d_server.app import create_app  # noqa: E402
from spatial_3d_server.config import ServerConfig  # noqa: E402
from spatial_3d_server.pipeline.engine import Spatial3DEngine  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Run real RTX 5090 E2E 2D->3D HLS conversion & API verification")
    parser.add_argument(
        "--sample",
        type=Path,
        default=ROOT / "samples" / "blender_showcase_cc_by_32s.mp4",
        help="Input 2D video clip",
    )
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        default=None,
        help="Optional directory to export preview_sbs.png, preview_depth.png, preview_anaglyph.png",
    )
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--keep-cache", action="store_true", help="Keep rendered HLS cache after verification")
    args = parser.parse_args()

    cfg = ServerConfig(port=args.port)
    engine = Spatial3DEngine(cfg)
    print(f"[1/6] Warming up models on GPU ({engine.gpu_name}) ...")
    engine.ensure_loaded()

    app = create_app(config=cfg, engine=engine)
    uvi_cfg = uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning")
    server = uvicorn.Server(uvi_cfg)
    srv_thread = threading.Thread(target=server.run, daemon=True)
    srv_thread.start()

    base_url = f"http://127.0.0.1:{args.port}"
    client = httpx.Client(base_url=base_url, timeout=30.0, trust_env=False)

    try:
        for _ in range(50):
            try:
                r = client.get("/api/spatial/health")
                if r.status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(0.1)

        health = client.get("/api/spatial/health").json()
        print(f"[2/6] Health check OK: {json.dumps(health, ensure_ascii=False)}")
        assert health["ok"] is True
        assert "5090" in health["gpu"] or "NVIDIA" in health["gpu"]

        print(f"[3/6] Submitting real conversion job for {args.sample} ...")
        submit_t0 = time.perf_counter()
        created = client.post(
            "/api/spatial/jobs",
            json={
                "source": "local",
                "uri": str(args.sample.resolve()),
                "title": "Blender 3.0 Showcase (CC-BY 4.0)",
                "stereo_mode": "sbs",
            },
        )
        created.raise_for_status()
        item = created.json()
        job_id = item["id"]
        print(f"      Created job {job_id}: initial status={item['status']} size={item['width']}x{item['height']}")

        observed_statuses: list[str] = [item["status"]]
        partial_verified = False

        while True:
            st = client.get(f"/api/spatial/items/{job_id}/status").json()
            curr_status = st["status"]
            if curr_status != observed_statuses[-1]:
                observed_statuses.append(curr_status)
                print(
                    f"      -> Status transition: {curr_status} | progress={st['progress']*100:.1f}% "
                    f"| buffered={st['buffered_seconds']:.1f}s | seekable={st['seekable']}"
                )

            if curr_status == "buffering":
                assert st["seekable"] is False

            if curr_status == "ready_partial" and not partial_verified:
                assert st["seekable"] is False, "ready_partial MUST have seekable=False!"
                m3u8_res = client.get(st["hls_url"])
                assert m3u8_res.status_code == 200
                assert "#EXT-X-PLAYLIST-TYPE:EVENT" in m3u8_res.text
                assert "#EXT-X-ENDLIST" not in m3u8_res.text
                seg0_range = client.get(
                    f"/api/spatial/media/{job_id}/seg_00000.ts",
                    headers={"Range": "bytes=0-1023"},
                )
                assert seg0_range.status_code == 206
                assert len(seg0_range.content) == 1024
                partial_verified = True
                print("      [OK] Verified ready_partial: seekable=False, EVENT m3u8 active, HTTP 206 segment range OK!")

            if curr_status == "ready_full":
                assert st["seekable"] is True, "ready_full MUST have seekable=True!"
                break
            if curr_status == "error":
                raise RuntimeError(f"Conversion failed: {st['error']}")

            time.sleep(0.25)

        wall_elapsed = time.perf_counter() - submit_t0
        metrics = client.get(f"/api/spatial/items/{job_id}/metrics").json()
        m3u8_final = client.get(f"/api/spatial/media/{job_id}/index.m3u8")
        assert "#EXT-X-ENDLIST" in m3u8_final.text
        cover_res = client.get(f"/api/spatial/media/{job_id}/cover.jpg")
        assert cover_res.status_code == 200 and len(cover_res.content) > 1000

        print(f"[4/6] Conversion finished in {wall_elapsed:.2f}s! Metrics: {json.dumps(metrics, ensure_ascii=False)}")

        job_dir = cfg.cache_dir / job_id
        probe_cmd = [
            cfg.ffprobe_bin,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(job_dir / "index.m3u8"),
        ]
        probe_out = subprocess.run(probe_cmd, capture_output=True, text=True, check=True, encoding="utf-8")
        probe_json = json.loads(probe_out.stdout)
        streams_summary = [
            {
                "codec_type": s.get("codec_type"),
                "codec_name": s.get("codec_name"),
                "profile": s.get("profile"),
                "width": s.get("width"),
                "height": s.get("height"),
                "r_frame_rate": s.get("r_frame_rate"),
                "sample_rate": s.get("sample_rate"),
                "channels": s.get("channels"),
            }
            for s in probe_json.get("streams", [])
        ]
        print(f"[5/6] ffprobe HLS verification: {json.dumps(streams_summary, ensure_ascii=False)}")

        if args.artifact_dir is not None:
            args.artifact_dir.mkdir(parents=True, exist_ok=True)
            for name in ("preview_sbs.png", "preview_depth.png", "preview_anaglyph.png"):
                src = job_dir / name
                assert src.exists(), f"Missing preview image {src}"
                dst = args.artifact_dir / name
                shutil.copy2(src, dst)
                print(f"      Exported {dst} ({dst.stat().st_size // 1024} KB)")

        summary = {
            "job_id": job_id,
            "observed_statuses": observed_statuses,
            "partial_verified": partial_verified,
            "final_status": st,
            "metrics": metrics,
            "hls_streams": streams_summary,
            "hls_format_duration": probe_json.get("format", {}).get("duration"),
        }
        print("[6/6] E2E SUMMARY JSON:")
        print(json.dumps(summary, ensure_ascii=False, indent=2))

        if not args.keep_cache:
            del_r = client.delete(f"/api/spatial/items/{job_id}")
            assert del_r.status_code == 200
            print(f"      Cleaned job cache {job_id} via DELETE endpoint.")
    finally:
        client.close()
        server.should_exit = True
        srv_thread.join(timeout=10.0)


if __name__ == "__main__":
    main()
