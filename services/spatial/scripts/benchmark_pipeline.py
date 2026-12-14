"""Benchmark a real service conversion across GPU tiers, presets, and model overrides."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from spatial_3d_server.config import ServerConfig
from spatial_3d_server.pipeline.engine import Spatial3DEngine
from spatial_3d_server.pipeline.frame_io import FrameDecoder, FrameSink
from spatial_3d_server.sources import LocalFileAdapter


class StageTimes:
    def __init__(self):
        self.events = defaultdict(list)
        self.wall = defaultdict(float)

    def install(self, stack, owner, name, label, gpu=False):
        original = getattr(owner, name)

        def measured(*args, **kwargs):
            start = time.perf_counter()
            if gpu:
                first, last = (torch.cuda.Event(enable_timing=True) for _ in range(2))
                first.record()
            out = original(*args, **kwargs)
            if gpu:
                last.record()
                self.events[label].append((first, last))
            else:
                self.wall[label] += time.perf_counter() - start
            return out

        stack.enter_context(patch.object(owner, name, measured))

    def attach(self, stack, engine):
        self.install(stack, engine, "_infer_depth_chunk", "depth_aa_ema", True)
        for name in ("flush", "minmax_normalize", "flush_minmax_normalize"):
            self.install(stack, engine._depth_model, name, "depth_aa_ema", True)
        self.install(stack, engine, "_synthesize_batch", "stereo", True)
        self.install(stack, engine, "_normalize", "normalize", True)
        if engine._yuv_packer:
            self.install(stack, type(engine._yuv_packer), "__call__", "yuv420", True)
        self.install(stack, FrameDecoder, "_read", "decode_worker")
        self.install(stack, FrameSink, "_write", "encode_worker")
        self.install(stack, engine, "_save_preview_bundle", "preview_worker")

    def per_frame(self, count):
        torch.cuda.synchronize()
        return (
            {k: round(sum(a.elapsed_time(b) for a, b in spans) / count, 3) for k, spans in self.events.items()}
            | {k: round(sec * 1000 / count, 3) for k, sec in self.wall.items()}
        )


def run(
    clip: Path,
    output: Path,
    repeat: int,
    profile_last: bool = False,
    comfort: bool = False,
    eye_height: int | None = None,
    batch: int | None = None,
    gpu_profile: str = "auto",
    preset: str = "quality",
    depth_model: str | None = None,
    depth_res: int | None = None,
    stereo_method: str | None = None,
    nvenc_preset: str | None = None,
    cudnn_benchmark: bool | None = None,
    warmup: bool = False,
):
    if output.exists():
        raise ValueError(f"Output already exists: {output}")
    output.mkdir(parents=True)
    cfg = ServerConfig(
        gpu_profile=gpu_profile,
        depth_model=depth_model,
        fast_depth_model=depth_model,
        depth_resolution=depth_res,
        fast_depth_resolution=depth_res,
        stereo_method=stereo_method,
        fast_stereo_method=stereo_method,
        max_eye_height=eye_height,
        fast_max_eye_height=eye_height,
        stereo_batch_size=batch,
        nvenc_preset=nvenc_preset,
        cudnn_benchmark=cudnn_benchmark,
    )
    engine = Spatial3DEngine(cfg)
    start = time.perf_counter()
    if warmup:
        engine.warmup()
    else:
        engine.ensure_loaded()
    load_time = time.perf_counter() - start
    media = LocalFileAdapter(cfg.ffprobe_bin).resolve(str(clip.resolve()), output)
    result = {
        "gpu": engine.gpu_name,
        "gpu_profile": engine.gpu_profile_label,
        "gpu_tier": engine.gpu_tier,
        "pipeline": engine.pipeline_description,
        "preset": preset,
        "torch": str(torch.__version__),
        "cudnn_benchmark": bool(torch.backends.cudnn.benchmark),
        "load_seconds": round(load_time, 3),
        "source_fps": media.fps,
        "cuda_window_attention": engine._window_attention is not None,
        "gpu_yuv420p": engine._yuv_packer is not None,
        "runs": [],
    }
    for i in range(repeat):
        times = StageTimes()
        profiled = profile_last and i == repeat - 1
        seen = {}

        def sample(snap):
            for name, target in (
                ("first_segment", cfg.segment_seconds),
                ("prebuffer", cfg.target_prebuffer_seconds(media.duration_seconds)),
            ):
                if name not in seen and snap.hls.buffered_seconds >= target:
                    seen[name] = snap.elapsed_seconds

        with ExitStack() as stack:
            if profiled:
                times.attach(stack, engine)
            torch.cuda.reset_peak_memory_stats()
            final = engine.convert_to_hls(
                media,
                output / f"run-{i}",
                "sbs",
                quality_preset=preset,  # type: ignore[arg-type]
                on_progress=sample,
                auto_convergence=comfort,
            )
        row = dict(
            **asdict(final),
            rt_1080p30=round(final.processing_fps / 30.0, 3),
            rt_1080p60=round(final.processing_fps / 60.0, 3),
            visible_seconds=seen,
            peak_gpu_gib=round(torch.cuda.max_memory_allocated() / 2**30, 3),
        )
        if profiled:
            row["overlapping_ms_per_frame"] = times.per_frame(final.frames_processed)
        result["runs"].append(row)
        print(json.dumps(row), flush=True)
    (output / "benchmark.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("clip", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--profile-last", action="store_true")
    parser.add_argument("--auto-convergence", action="store_true")
    parser.add_argument("--eye-height", type=int, default=None)
    parser.add_argument("--batch", type=int, default=None)
    parser.add_argument("--gpu-profile", choices=["auto", "ultra", "balanced", "lite"], default="auto")
    parser.add_argument("--preset", choices=["fast", "quality"], default="quality")
    parser.add_argument("--depth-model", type=str, default=None)
    parser.add_argument("--depth-res", type=int, default=None)
    parser.add_argument("--stereo-method", type=str, default=None)
    parser.add_argument("--nvenc-preset", type=str, default=None)
    parser.add_argument("--cudnn-benchmark", dest="cudnn_benchmark", action="store_true", default=None)
    parser.add_argument("--no-cudnn-benchmark", dest="cudnn_benchmark", action="store_false")
    parser.add_argument("--warmup", action="store_true")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be at least one")
    run(
        args.clip,
        args.output,
        args.repeat,
        args.profile_last,
        args.auto_convergence,
        args.eye_height,
        args.batch,
        args.gpu_profile,
        args.preset,
        args.depth_model,
        args.depth_res,
        args.stereo_method,
        args.nvenc_preset,
        args.cudnn_benchmark,
        args.warmup,
    )
