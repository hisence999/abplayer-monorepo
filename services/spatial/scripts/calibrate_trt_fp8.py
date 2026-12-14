
"""Calibrate static FP8 Q/DQ on the two models' learned linear projections."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

import numpy as np
import torch

from benchmark_trt import LocalFileAdapter, ServerConfig, Spatial3DEngine, compile_onnx, load_trt


def fingerprint(array):
    return hashlib.sha256(np.ascontiguousarray(array, dtype=np.float16).tobytes()).digest()


def calibrate(engine, clip, output, seconds):
    maxima, handles = {}, []
    for model in (engine._depth_model.model, engine._stereo_model):
        for module in model.modules():
            if not isinstance(module, torch.nn.Linear):
                continue
            def collect(m, inputs):
                value = inputs[0].detach().abs().amax()
                if m not in maxima:
                    maxima[m] = value
                else:
                    maxima[m] = torch.maximum(maxima[m], value)
            handles.append(module.register_forward_pre_hook(collect))
    media = LocalFileAdapter(engine.config.ffprobe_bin).resolve(str(clip.resolve()), output)
    try:
        engine.convert_to_hls(media, output, "sbs", quality_preset="quality", max_seconds=seconds)
    finally:
        for hook in handles:
            hook.remove()
    result = {}
    for module, value in maxima.items():
        key = fingerprint(module.weight.detach().half().cpu().numpy().T)
        result[key] = max(result.get(key, 0), float(value))
    return result


def quantize(source, destination, maxima):
    import onnx
    from onnx import helper, numpy_helper, TensorProto

    model = onnx.load(source)
    for opset in model.opset_import:
        if not opset.domain:
            opset.version = max(opset.version, 19)
    weights = {w.name: w for w in model.graph.initializer}
    nodes, count = [], 0
    zero = helper.make_tensor("spatial_fp8_zero", TensorProto.FLOAT8E4M3FN, [], [0])
    model.graph.initializer.append(zero)
    for node in model.graph.node:
        if node.op_type == "MatMul" and node.input[1] in weights:
            array = numpy_helper.to_array(weights[node.input[1]])
            amax = maxima.get(fingerprint(array))
            if amax is not None and amax > 0 and array.dtype == np.float16:
                for i, maximum in enumerate((amax, float(np.abs(array).max()))):
                    key = f"spatial_fp8_{count}_{i}"
                    scale = np.float16(max(maximum / 448.0, np.finfo(np.float16).tiny))
                    model.graph.initializer.append(numpy_helper.from_array(np.array(scale), name=key+"_scale"))
                    nodes.append(helper.make_node("QuantizeLinear", [node.input[i], key+"_scale", zero.name],
                                                  [key+"_q"], name=key+"_quantize"))
                    nodes.append(helper.make_node("DequantizeLinear", [key+"_q", key+"_scale", zero.name],
                                                  [key+"_dq"], name=key+"_dequantize"))
                    node.input[i] = key+"_dq"
                count += 1
        nodes.append(node)
    if not count:
        raise RuntimeError(f"No calibrated linear weights matched {source}")
    del model.graph.node[:]
    model.graph.node.extend(nodes)
    onnx.checker.check_model(model)
    onnx.save(model, destination)
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fp16_onnx", type=Path, help="Directory containing the two exported FP16 ONNX graphs")
    parser.add_argument("engines", type=Path)
    parser.add_argument("--runtime-dir", type=Path)
    parser.add_argument("--clip", required=True, type=Path)
    parser.add_argument("--calibration-output", required=True, type=Path)
    parser.add_argument("--seconds", type=float, default=4)
    args = parser.parse_args()
    if args.calibration_output.exists() or args.seconds <= 0:
        parser.error("Use a new calibration output directory and a positive duration")
    trt = load_trt(args.runtime_dir)
    engine = Spatial3DEngine(ServerConfig())
    engine.ensure_loaded()
    maxima = calibrate(engine, args.clip, args.calibration_output, args.seconds)
    args.engines.mkdir(parents=True, exist_ok=True)
    for name in ("mlbw", "vda"):
        target = args.engines / f"{name}.onnx"
        count = quantize(args.fp16_onnx / f"{name}.onnx", target, maxima)
        print(f"{name} calibrated {count} linear projections", flush=True)
        compile_onnx(trt, target, args.engines / f"{name}.engine")
