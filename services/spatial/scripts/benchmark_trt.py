
"""Build static TensorRT-RTX engines and run an isolated conversion with those engines."""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from spatial_3d_server.config import ServerConfig
from spatial_3d_server.pipeline.engine import Spatial3DEngine
from spatial_3d_server.sources import LocalFileAdapter


def load_trt(runtime_dir):
    if runtime_dir:
        runtime_dir = runtime_dir.resolve()
        sys.path.insert(0, str(runtime_dir))
        lib = runtime_dir / "tensorrt_rtx_libs"
        if lib.is_dir() and os.name == "nt":
            load_trt.dlls = os.add_dll_directory(str(lib))
            os.environ["PATH"] = str(lib) + os.pathsep + os.environ["PATH"]
    import tensorrt_rtx_bindings as trt
    return trt


def split_temporal_attention(model):
    # Cap only the independent spatial batch. Every temporal token of each head
    # remains in the same attention operation, including the 32-frame overlap.
    for module in model.modules():
        if module.__class__.__name__ != "TemporalAttention":
            continue
        original = module._attention
        def sliced(q, k, v, attention_mask=None, fn=original):
            if q.shape[0] <= 16384:
                return fn(q, k, v, attention_mask)
            if attention_mask is not None:
                raise ValueError("Unexpected VDA temporal attention mask")
            return torch.cat([fn(q[i:i+16384], k[i:i+16384], v[i:i+16384], None)
                              for i in range(0, q.shape[0], 16384)])
        module._attention = sliced


def build_models(engine, trt, folder, eye_h, eye_w, depth_h, depth_w):
    models = [("mlbw", engine._stereo_model, (1, 3, eye_h, eye_w), ["delta", "weight"]),
              ("vda", engine._depth_model.model, (1, 32, 3, depth_h, depth_w), ["depth"])]
    for name, model, shape, outputs in models:
        start = time.perf_counter()
        model.eval().half()
        if name == "vda":
            split_temporal_attention(model)
            model.head.scratch.output_conv2.float()
        sample = torch.zeros(shape, device="cuda", dtype=torch.float16)
        exchange = folder / f"{name}.onnx"
        with torch.inference_mode(), torch.autocast("cuda"):
            torch.onnx.export(model, (sample,), str(exchange), dynamo=False, opset_version=18,
                              input_names=["input"], output_names=outputs)
        exported = time.perf_counter()
        compile_onnx(trt, exchange, folder / f"{name}.engine")
        print(json.dumps(dict(model=name, export_s=exported-start, build_s=time.perf_counter()-exported)))


def compile_onnx(trt, source, target):
    logger = trt.Logger(trt.Logger.WARNING)
    builder = trt.Builder(logger)
    network = builder.create_network(0)
    parser = trt.OnnxParser(network, logger)
    if not parser.parse_from_file(str(source)):
        raise ValueError("\n".join(str(parser.get_error(i)) for i in range(parser.num_errors)))
    cfg = builder.create_builder_config()
    cfg.set_memory_pool_limit(trt.MemoryPoolType.WORKSPACE, 3 * 1024**3)
    data = builder.build_serialized_network(network, cfg)
    if data is None:
        raise RuntimeError(f"Failed to build {source}")
    target.write_bytes(bytes(data))


class FixedShapeEngine:
    def __init__(self, trt, path, logger):
        self.logger = logger
        self.runtime = trt.Runtime(self.logger)
        self.engine = self.runtime.deserialize_cuda_engine(path.read_bytes())
        if self.engine is None:
            raise RuntimeError(f"Failed to load {path}")
        self.context = self.engine.create_execution_context()
        self.input_shape = tuple(self.engine.get_tensor_shape("input"))
        self.outputs = {}
        for i in range(self.engine.num_io_tensors):
            name = self.engine.get_tensor_name(i)
            if name != "input":
                dtype = {trt.float16: torch.float16, trt.float32: torch.float32}[self.engine.get_tensor_dtype(name)]
                self.outputs[name] = (tuple(self.engine.get_tensor_shape(name)), dtype)

    def run(self, x):
        if tuple(x.shape) != self.input_shape:
            raise ValueError(f"Engine expects {self.input_shape}, got {tuple(x.shape)}")
        x = x.contiguous().to(torch.float16)
        self.context.set_tensor_address("input", x.data_ptr())
        outputs = {}
        for name, (shape, dtype) in self.outputs.items():
            value = torch.empty(shape, dtype=dtype, device=x.device)
            self.context.set_tensor_address(name, value.data_ptr())
            outputs[name] = value
        if not self.context.execute_async_v3(torch.cuda.current_stream().cuda_stream):
            raise RuntimeError("TensorRT enqueue failed")
        return outputs


def convert(engine, trt, folder, clip, output, repeat):
    logger = trt.Logger(trt.Logger.WARNING)
    vda = FixedShapeEngine(trt, folder / "vda.engine", logger)
    mlbw = FixedShapeEngine(trt, folder / "mlbw.engine", logger)
    def depth_forward(x):
        return vda.run(x)["depth"]
    def stereo_forward(x):
        results = [mlbw.run(f) for f in x.split(1)]
        return tuple(torch.cat([r[name] for r in results]) for name in ("delta", "weight"))
    engine._depth_model.model.forward = depth_forward
    engine._stereo_model.forward = stereo_forward
    media = LocalFileAdapter(engine.config.ffprobe_bin).resolve(str(clip.resolve()), output)
    stream = torch.cuda.Stream()
    stream.wait_stream(torch.cuda.current_stream())
    with torch.cuda.stream(stream):
        for i in range(repeat):
            target = output if repeat == 1 else output / f"run-{i}"
            result = engine.convert_to_hls(media, target, "sbs", quality_preset="quality")
            stream.synchronize()
            print(json.dumps(asdict(result)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "convert"])
    parser.add_argument("engines", type=Path)
    parser.add_argument("--runtime-dir", type=Path)
    parser.add_argument("--eye-shape", type=int, nargs=2, default=(1080, 1920))
    parser.add_argument("--depth-shape", type=int, nargs=2, default=(518, 910))
    parser.add_argument("--clip", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args()
    trt = load_trt(args.runtime_dir)
    engine = Spatial3DEngine(ServerConfig())
    engine.ensure_loaded()
    if args.action == "build":
        args.engines.mkdir(parents=True, exist_ok=True)
        build_models(engine, trt, args.engines, *args.eye_shape, *args.depth_shape)
    else:
        if not args.clip or not args.output:
            parser.error("convert requires --clip and --output")
        if args.output.exists():
            parser.error("--output must be a new directory")
        if args.repeat < 1:
            parser.error("--repeat must be positive")
        convert(engine, trt, args.engines, args.clip, args.output, args.repeat)
