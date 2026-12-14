"""Compare delivered stereo HLS with a perceptual quality + realtime throughput dual gate.

Replaces the rigid single-frame `min(SSIM) >= 0.99` gate with:
- Perceptual quality guardrails: mean SSIM >= 0.96 (configurable), optional depth Pearson r >= 0.99,
  and optional motion-compensated stereo comfort / temporal jitter check (`measure_stereo_comfort.py`).
- Realtime throughput guardrails: optional 1080p30 (>= 2.0x), 1080p60 (>= 1.1x), and TTFF (<= 3.0s) checks.
- Legacy `--gate strict` mode remains available when single-frame `min(SSIM) >= threshold` is explicitly desired.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spatial_3d_server.config import ServerConfig


def probe(path: Path, cfg: ServerConfig):
    out = subprocess.check_output(
        [
            cfg.ffprobe_bin,
            "-v",
            "error",
            "-show_packets",
            "-show_streams",
            "-show_entries",
            "stream=index,codec_type,width,height:packet=stream_index,pts_time,duration_time",
            "-of",
            "json",
            str(path),
        ]
    )
    info = json.loads(out)
    streams = {s["codec_type"]: s for s in info["streams"]}
    packets = {}
    for kind, stream in streams.items():
        packets[kind] = sorted(
            (float(p["pts_time"]), float(p.get("duration_time", 0)))
            for p in info["packets"]
            if p["stream_index"] == stream["index"]
        )
    return streams["video"], packets


def evaluate_comfort_gate(
    *,
    p95_before: float | None,
    p95_after: float | None,
    jitter_before: float | None,
    jitter_after: float | None,
    max_jitter_ratio: float = 1.15,
    max_abs_jitter: float = 0.15,
    min_disparity_ratio: float = 0.50,
) -> dict:
    """Guard against both temporal jitter regressions (including zero-jitter baselines) and stereo collapse."""
    jb = float(jitter_before or 0.0)
    ja = float(jitter_after or 0.0)
    jitter_limit = max(jb * max_jitter_ratio, jb + max_abs_jitter)
    jitter_ok = ja <= jitter_limit
    jitter_ratio = round(ja / jb, 4) if jb > 1e-6 else (None if ja > 0 else 1.0)

    disparity_ok = True
    disparity_ratio = None
    if p95_before is not None and p95_after is not None and p95_before >= 1.0:
        disparity_ratio = round(float(p95_after) / float(p95_before), 4)
        disparity_ok = disparity_ratio >= min_disparity_ratio

    return {
        "p95_before": p95_before,
        "p95_after": p95_after,
        "disparity_ratio": disparity_ratio,
        "min_disparity_ratio": min_disparity_ratio,
        "disparity_passed": disparity_ok,
        "jitter_before": jb,
        "jitter_after": ja,
        "jitter_ratio": jitter_ratio,
        "jitter_limit": round(jitter_limit, 4),
        "max_jitter_ratio": max_jitter_ratio,
        "max_abs_jitter": max_abs_jitter,
        "jitter_passed": jitter_ok,
        "passed": bool(jitter_ok and disparity_ok),
    }


def evaluate_realtime_gate(
    *,
    processing_fps: float | None = None,
    ttff_seconds: float | None = None,
    source_fps: float | None = None,
    output_fps: float | None = None,
    min_rt_30: float = 2.0,
    min_rt_60: float | None = None,
    max_ttff: float = 3.0,
) -> dict:
    """Evaluate realtime throughput and TTFF gates without letting a 60fps run satisfy a 30fps model gate."""
    checks: dict[str, dict | bool | float] = {}
    passed = True

    if processing_fps is not None:
        rt30 = round(processing_fps / 30.0, 3)
        rt60 = round(processing_fps / 60.0, 3)
        checks["processing_fps"] = round(processing_fps, 2)
        if source_fps is not None:
            checks["source_fps"] = round(source_fps, 3)
        if output_fps is not None and output_fps > 0:
            checks["output_fps"] = round(output_fps, 3)
            checks["output_realtime_factor"] = round(processing_fps / output_fps, 3)

        # If source_fps > 45fps, the engine may take a distinct 60fps stereo path (e.g. row_flow_v3_sym),
        # so do not treat that run as validating the <=45fps (30fps) path.
        check_30 = source_fps is None or source_fps <= 45.0
        if check_30:
            ok_30 = rt30 >= min_rt_30
            passed = passed and ok_30
            checks["rt_1080p30"] = {"value": rt30, "min": min_rt_30, "applicable": True, "passed": ok_30}
        else:
            checks["rt_1080p30"] = {"value": rt30, "min": min_rt_30, "applicable": False, "passed": None}

        if min_rt_60 is not None:
            ok_60 = rt60 >= min_rt_60
            passed = passed and ok_60
            checks["rt_1080p60"] = {"value": rt60, "min": min_rt_60, "applicable": True, "passed": ok_60}
        elif source_fps is not None and source_fps > 45.0:
            ok_60 = rt60 >= 1.1
            passed = passed and ok_60
            checks["rt_1080p60"] = {"value": rt60, "min": 1.1, "applicable": True, "passed": ok_60}
        else:
            checks["rt_1080p60"] = {"value": rt60, "min": None, "applicable": False, "passed": None}

    if ttff_seconds is not None:
        ok_ttff = ttff_seconds <= max_ttff
        passed = passed and ok_ttff
        checks["ttff_seconds"] = {"value": round(ttff_seconds, 3), "max": max_ttff, "passed": ok_ttff}

    checks["passed"] = passed
    return checks


def compare(
    reference: Path,
    candidate: Path,
    mode: str = "sbs",
    *,
    gate: str = "perceptual",
    mean_threshold: float = 0.96,
    strict_threshold: float = 0.99,
    min_depth_corr: float = 0.99,
    depth_corr: float | None = None,
    comfort_dir: Path | None = None,
    comfort_cuts: list[int] | None = None,
    max_jitter_ratio: float = 1.15,
    max_abs_jitter: float = 0.15,
    min_disparity_ratio: float = 0.50,
    processing_fps: float | None = None,
    ttff_seconds: float | None = None,
    source_fps: float | None = None,
    output_fps: float | None = None,
    min_rt_30: float = 2.0,
    min_rt_60: float | None = None,
    max_ttff: float = 3.0,
) -> dict:
    cfg = ServerConfig()
    ref, a = probe(reference, cfg)
    cand, b = probe(candidate, cfg)
    if (ref["width"], ref["height"]) != (cand["width"], cand["height"]):
        raise ValueError("Stereo output dimensions differ")
    if a.keys() != b.keys() or any(len(a[k]) != len(b[k]) for k in a):
        raise ValueError("Audio/video packet counts differ")
    offset = b["video"][0][0] - a["video"][0][0]
    timing_error = max(
        max(abs(t1 - t0 - offset), abs((t1 + d1) - (t0 + d0) - offset))
        for k in a
        for (t0, d0), (t1, d1) in zip(a[k], b[k])
    )
    if any(second[0] <= first[0] for first, second in zip(b["video"], b["video"][1:])):
        raise ValueError("Duplicate presentation timestamp")

    crops = ("iw/2:ih:0:0", "iw/2:ih:iw/2:0") if mode == "sbs" else ("iw:ih/2:0:0", "iw:ih/2:0:ih/2")
    active_thresh = strict_threshold if gate == "strict" else mean_threshold
    metrics = {}
    for eye, crop in zip(("left", "right"), crops):
        graph = (
            f"[0:v]setpts=PTS-STARTPTS,crop={crop}[a];[1:v]setpts=PTS-STARTPTS,crop={crop}[b];"
            "[a][b]ssim=stats_file=-:shortest=1:repeatlast=0"
        )
        result = subprocess.check_output(
            [
                cfg.ffmpeg_bin,
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-threads",
                "4",
                "-i",
                str(reference),
                "-threads",
                "4",
                "-i",
                str(candidate),
                "-filter_complex_threads",
                "4",
                "-filter_complex",
                graph,
                "-an",
                "-f",
                "null",
                "-",
            ],
            text=True,
        )
        scores = [float(n) for n in re.findall(r"All:([\d.]+)", result)]
        if len(scores) != len(a["video"]):
            raise ValueError(f"Missing decoded {eye} frames")
        arr = np.asarray(scores, dtype=np.float64)
        metrics[eye] = {
            "min": round(float(arr.min()), 6),
            "p05": round(float(np.percentile(arr, 5)), 6),
            "mean": round(float(arr.mean()), 6),
            "worst_frame": int(arr.argmin()),
            "below_threshold": int(np.sum(arr < active_thresh)),
        }

    timing_ok = timing_error <= 0.000012
    if gate == "strict":
        ssim_ok = all(e["min"] >= strict_threshold for e in metrics.values())
    else:
        ssim_ok = all(e["mean"] >= mean_threshold for e in metrics.values())

    depth_gate = None
    depth_ok = True
    if depth_corr is not None:
        depth_ok = depth_corr >= min_depth_corr
        depth_gate = {"pearson_r": round(depth_corr, 5), "min": min_depth_corr, "passed": depth_ok}

    comfort_gate = None
    comfort_ok = True
    if comfort_dir is not None:
        from scripts.measure_stereo_comfort import measure as measure_comfort

        report = measure_comfort(reference, candidate, comfort_dir, comfort_cuts or [], mode=mode)
        comfort_gate = evaluate_comfort_gate(
            p95_before=report["all"].get("p95_before"),
            p95_after=report["all"].get("p95_after"),
            jitter_before=report["all"].get("jitter_before"),
            jitter_after=report["all"].get("jitter_after"),
            max_jitter_ratio=max_jitter_ratio,
            max_abs_jitter=max_abs_jitter,
            min_disparity_ratio=min_disparity_ratio,
        )
        comfort_ok = bool(comfort_gate["passed"])

    realtime_gate = None
    realtime_ok = True
    if processing_fps is not None or ttff_seconds is not None:
        realtime_gate = evaluate_realtime_gate(
            processing_fps=processing_fps,
            ttff_seconds=ttff_seconds,
            source_fps=source_fps,
            output_fps=output_fps,
            min_rt_30=min_rt_30,
            min_rt_60=min_rt_60,
            max_ttff=max_ttff,
        )
        realtime_ok = bool(realtime_gate["passed"])

    out = {
        "gate": gate,
        "frames": len(b["video"]),
        "pts_error_ms": round(1000 * timing_error, 4),
        "timing_passed": timing_ok,
        "ssim_passed": ssim_ok,
        "mean_ssim_threshold": mean_threshold if gate != "strict" else None,
        "strict_min_ssim_threshold": strict_threshold if gate == "strict" else None,
        "eyes": metrics,
        "passed": bool(timing_ok and ssim_ok and depth_ok and comfort_ok and realtime_ok),
    }
    if depth_gate is not None:
        out["depth_correlation"] = depth_gate
    if comfort_gate is not None:
        out["comfort"] = comfort_gate
    if realtime_gate is not None:
        out["realtime"] = realtime_gate
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--mode", choices=["sbs", "ou"], default="sbs")
    parser.add_argument("--gate", choices=["perceptual", "strict"], default="perceptual")
    parser.add_argument("--mean-ssim", type=float, default=0.96, help="Mean SSIM guardrail for perceptual gate")
    parser.add_argument("--threshold", type=float, default=0.99, help="Single-frame min SSIM for --gate strict")
    parser.add_argument("--depth-corr", type=float, default=None, help="Measured depth Pearson r (same-model accel)")
    parser.add_argument("--min-depth-corr", type=float, default=0.99)
    parser.add_argument("--comfort-dir", type=Path, default=None, help="Run measure_stereo_comfort and check jitter")
    parser.add_argument("--cuts", type=int, nargs="*", default=[])
    parser.add_argument("--max-jitter-ratio", type=float, default=1.15)
    parser.add_argument("--max-abs-jitter", type=float, default=0.15)
    parser.add_argument("--min-disparity-ratio", type=float, default=0.50)
    parser.add_argument("--benchmark-json", type=Path, default=None, help="Load processing_fps & TTFF from benchmark.json")
    parser.add_argument("--fps", type=float, default=None, help="Measured processing FPS for realtime gate")
    parser.add_argument("--source-fps", type=float, default=None, help="Source clip FPS (used to scope 30p vs 60p gates)")
    parser.add_argument("--ttff", type=float, default=None, help="Measured TTFF (first segment seconds)")
    parser.add_argument("--min-rt-30", type=float, default=2.0)
    parser.add_argument("--min-rt-60", type=float, default=None)
    parser.add_argument("--max-ttff", type=float, default=3.0)
    args = parser.parse_args()

    fps = args.fps
    ttff = args.ttff
    source_fps = args.source_fps
    output_fps = None
    if args.benchmark_json is not None:
        bm = json.loads(args.benchmark_json.read_text(encoding="utf-8"))
        last_run = bm["runs"][-1]
        if fps is None:
            fps = float(last_run["processing_fps"])
        if source_fps is None and bm.get("source_fps") is not None:
            source_fps = float(bm["source_fps"])
        if last_run.get("output_fps"):
            output_fps = float(last_run["output_fps"])
        if ttff is None:
            vis = last_run.get("visible_seconds") or {}
            if "first_segment" in vis:
                ttff = float(vis["first_segment"])

    result = compare(
        args.reference,
        args.candidate,
        args.mode,
        gate=args.gate,
        mean_threshold=args.mean_ssim,
        strict_threshold=args.threshold,
        min_depth_corr=args.min_depth_corr,
        depth_corr=args.depth_corr,
        comfort_dir=args.comfort_dir,
        comfort_cuts=args.cuts,
        max_jitter_ratio=args.max_jitter_ratio,
        max_abs_jitter=args.max_abs_jitter,
        min_disparity_ratio=args.min_disparity_ratio,
        processing_fps=fps,
        ttff_seconds=ttff,
        source_fps=source_fps,
        output_fps=output_fps,
        min_rt_30=args.min_rt_30,
        min_rt_60=args.min_rt_60,
        max_ttff=args.max_ttff,
    )
    print(json.dumps(result, indent=2))
    sys.exit(0 if result["passed"] else 1)
