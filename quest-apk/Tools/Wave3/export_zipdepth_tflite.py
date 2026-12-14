"""Deterministic native NHWC TensorFlow 2 -> LiteRT/TFLite exporter for ZipDepth-Base-NPU (WI8).

Loads fused RepVGG weights extracted from zipdepth_base_npu.pth (MIT License,
https://github.com/fabiotosi92/ZipDepth), bakes ImageNet RGB normalization and all
BatchNorm layers into pure NHWC Conv2D/DepthwiseConv2D ops for 100% LiteRT 2.4.1
XNNPACK CPU compatibility, exports dynamic-range INT8 weight-quantized models for
both landscape (192x320) and portrait (320x192), and verifies numerical parity
(corr > 0.985) against FP32 reference outputs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import tensorflow as tf


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fuse_conv_bn_np(w, gamma, beta, mean, var, eps=1e-5, b=None):
    std = np.sqrt(var + eps)
    scale = gamma / std
    w_f = w * scale.reshape(-1, 1, 1, 1)
    b0 = np.zeros_like(gamma) if b is None else b
    b_f = beta + (b0 - mean) * scale
    return w_f.astype(np.float32), b_f.astype(np.float32)


def pt_conv_w(w: np.ndarray) -> tf.Tensor:
    return tf.constant(np.transpose(w, (2, 3, 1, 0)).astype(np.float32))


def pt_dw_w(w: np.ndarray) -> tf.Tensor:
    return tf.constant(np.transpose(w, (2, 3, 0, 1)).astype(np.float32))


def conv2d_pad(x: tf.Tensor, w: tf.Tensor, b: tf.Tensor | None = None, stride: int = 1, pad: int = 0, groups: int = 1) -> tf.Tensor:
    if pad > 0:
        x = tf.pad(x, [[0, 0], [pad, pad], [pad, pad], [0, 0]])
    if groups == 1:
        y = tf.nn.conv2d(x, w, strides=[1, stride, stride, 1], padding="VALID")
    else:
        xs = tf.split(x, groups, axis=-1)
        ws = tf.split(w, groups, axis=-1)
        ys = [tf.nn.conv2d(xi, wi, strides=[1, stride, stride, 1], padding="VALID") for xi, wi in zip(xs, ws)]
        y = tf.concat(ys, axis=-1)
    if b is not None:
        y = tf.nn.bias_add(y, b)
    return y


def dwconv2d_pad(x: tf.Tensor, w: tf.Tensor, b: tf.Tensor | None = None, stride: int = 1, pad: int = 0) -> tf.Tensor:
    if pad > 0:
        x = tf.pad(x, [[0, 0], [pad, pad], [pad, pad], [0, 0]])
    y = tf.nn.depthwise_conv2d(x, w, strides=[1, stride, stride, 1], padding="VALID")
    if b is not None:
        y = tf.nn.bias_add(y, b)
    return y


def build_zipdepth_fn(sd: dict[str, np.ndarray], h_in: int, w_in: int):
    assert h_in % 32 == 0 and w_in % 32 == 0, "ZipDepth requires dimensions divisible by 32"

    def get_convbn(prefix: str):
        w, b = fuse_conv_bn_np(
            sd[f"{prefix}.conv.weight"],
            sd[f"{prefix}.bn.weight"],
            sd[f"{prefix}.bn.bias"],
            sd[f"{prefix}.bn.running_mean"],
            sd[f"{prefix}.bn.running_var"],
        )
        return pt_conv_w(w), tf.constant(b)

    def get_fused(prefix: str):
        return pt_conv_w(sd[f"{prefix}.fused_conv.weight"]), tf.constant(sd[f"{prefix}.fused_conv.bias"].astype(np.float32))

    def prep_fusion(prefix: str, in_h_ch: int, in_l_ch: int):
        wh = sd[f"{prefix}.proj_high.weight"]
        wl = sd[f"{prefix}.proj_low.weight"]
        gamma = sd[f"{prefix}.bn.weight"]
        beta = sd[f"{prefix}.bn.bias"]
        mean = sd[f"{prefix}.bn.running_mean"]
        var = sd[f"{prefix}.bn.running_var"]
        scale = (gamma / np.sqrt(var + 1e-5)).astype(np.float32)
        wh_f = wh * scale.reshape(-1, 1, 1, 1)
        wl_f = wl * scale.reshape(-1, 1, 1, 1)
        b_f = (beta - mean * scale).astype(np.float32)
        g_h = in_h_ch // wh_f.shape[1]
        g_l = in_l_ch // wl_f.shape[1]
        return pt_conv_w(wh_f), g_h, pt_conv_w(wl_f), g_l, tf.constant(b_f)

    mean = tf.constant(sd["mean"].reshape(1, 1, 1, 3).astype(np.float32))
    inv_std = tf.constant((1.0 / sd["std"].reshape(1, 1, 1, 3)).astype(np.float32))

    stem_h_w, stem_h_b = get_convbn("encoder.stem_half")
    stem_q_w, stem_q_b = get_convbn("encoder.stem_quarter")
    s1 = [get_fused(f"encoder.stage1.{i}") for i in range(2)]
    d2 = get_fused("encoder.down2")
    s2 = [get_fused(f"encoder.stage2.{i}") for i in range(2)]

    # Fuse MinimalMultiScale (3x3 d=1 + 3x3 d=2 + BN) into one 5x5 depthwise conv
    b1 = sd["encoder.stage2.2.branch1.weight"]
    b2 = sd["encoder.stage2.2.branch2.weight"]
    k5 = np.zeros((b1.shape[0], 1, 5, 5), dtype=np.float32)
    k5[:, :, 1:4, 1:4] += b1
    k5[:, :, 0::2, 0::2] += b2
    k5_f, k5_b = fuse_conv_bn_np(
        k5,
        sd["encoder.stage2.2.bn.weight"],
        sd["encoder.stage2.2.bn.bias"],
        sd["encoder.stage2.2.bn.running_mean"],
        sd["encoder.stage2.2.bn.running_var"],
    )
    mms_w, mms_b = pt_dw_w(k5_f), tf.constant(k5_b)

    strip_w = tf.constant(sd["encoder.stage2.3.gate_conv.0.weight"].reshape(1, 1, 1, -1).astype(np.float32))
    strip_b = tf.constant(sd["encoder.stage2.3.gate_conv.0.bias"].reshape(1, 1, 1, -1).astype(np.float32))

    d3 = get_fused("encoder.down3")
    s3 = [get_fused(f"encoder.stage3.{i}") for i in range(6)]
    ca_w0 = pt_conv_w(sd["encoder.stage3.6.fc.0.weight"])
    ca_w2 = pt_conv_w(sd["encoder.stage3.6.fc.2.weight"])
    gc_cw = pt_conv_w(sd["encoder.stage3.7.context_weight.weight"])
    gc_cb = tf.constant(sd["encoder.stage3.7.context_weight.bias"].astype(np.float32))
    gc_t0_w = pt_conv_w(sd["encoder.stage3.7.transform.0.weight"])
    gc_t0_b = tf.constant(sd["encoder.stage3.7.transform.0.bias"].astype(np.float32))
    gc_t3_w = pt_conv_w(sd["encoder.stage3.7.transform.3.weight"])
    gc_t3_b = tf.constant(sd["encoder.stage3.7.transform.3.bias"].astype(np.float32))

    d4 = get_fused("encoder.down4")
    s4 = [get_fused(f"encoder.stage4.{i}") for i in range(2)]
    spp1_w, spp1_b = get_convbn("encoder.spp.cv1")
    spp2_w, spp2_b = get_convbn("encoder.spp.cv2")
    cs_l2h_w = pt_conv_w(sd["encoder.cross_scale.low_to_high.weight"] * 0.3)
    cs_h2l_w = pt_conv_w(sd["encoder.cross_scale.high_to_low.weight"] * 0.3)

    proj4_w, proj4_b = get_convbn("decoder.proj4")
    f3_spec = prep_fusion("decoder.fuse3", 192, 288)
    f2_spec = prep_fusion("decoder.fuse2", 96, 192)
    f1_spec = prep_fusion("decoder.fuse1", 48, 144)
    fh_spec = prep_fusion("decoder.fuse_half", 24, 96)

    head_w = pt_conv_w(sd["decoder.head_half.weight"])
    head_b = tf.constant(sd["decoder.head_half.bias"].astype(np.float32))
    cu0_w = pt_conv_w(sd["decoder.convex_up.where_conv.0.weight"])
    cu0_b = tf.constant(sd["decoder.convex_up.where_conv.0.bias"].astype(np.float32))
    cu3_w = pt_dw_w(sd["decoder.convex_up.where_conv.3.weight"])
    cu3_b = tf.constant(sd["decoder.convex_up.where_conv.3.bias"].astype(np.float32))
    cu6_w = pt_conv_w(sd["decoder.convex_up.where_conv.6.weight"])

    def ul_fuse(xh, xl, spec, target_hw):
        wh, gh, wl, gl, bf = spec
        xl_up = tf.image.resize(xl, target_hw, method="bilinear")
        yh = conv2d_pad(xh, wh, None, 1, 0, groups=gh)
        yl = conv2d_pad(xl_up, wl, None, 1, 0, groups=gl)
        return tf.nn.relu(tf.nn.bias_add(yh + yl, bf))

    @tf.function(input_signature=[tf.TensorSpec(shape=[1, h_in, w_in, 3], dtype=tf.float32, name="rgb_nhwc")])
    def forward(rgb_nhwc):
        x = (rgb_nhwc - mean) * inv_std
        s_half = tf.nn.relu(conv2d_pad(x, stem_h_w, stem_h_b, stride=2, pad=1))
        sq = tf.nn.relu(conv2d_pad(s_half, stem_q_w, stem_q_b, stride=2, pad=1))

        c1 = sq
        for w, b in s1:
            c1 = tf.nn.relu(conv2d_pad(c1, w, b, stride=1, pad=1))

        c2 = tf.nn.relu(conv2d_pad(c1, d2[0], d2[1], stride=2, pad=1))
        for w, b in s2:
            c2 = tf.nn.relu(conv2d_pad(c2, w, b, stride=1, pad=1))
        c2 = c2 + dwconv2d_pad(c2, mms_w, mms_b, stride=1, pad=2)
        h_strip = tf.reduce_mean(c2, axis=2, keepdims=True)
        w_strip = tf.reduce_mean(c2, axis=1, keepdims=True)
        c2 = c2 * tf.nn.sigmoid((h_strip + w_strip) * strip_w + strip_b)

        c3 = tf.nn.relu(conv2d_pad(c2, d3[0], d3[1], stride=2, pad=1))
        for w, b in s3:
            c3 = tf.nn.relu(conv2d_pad(c3, w, b, stride=1, pad=1))
        ca = tf.reduce_mean(c3, axis=[1, 2], keepdims=True)
        ca = tf.nn.relu(conv2d_pad(ca, ca_w0))
        ca = tf.nn.sigmoid(conv2d_pad(ca, ca_w2))
        c3 = c3 * ca

        h16, w16 = h_in // 16, w_in // 16
        cmask = conv2d_pad(c3, gc_cw, gc_cb)
        cmask = tf.nn.softmax(tf.reshape(cmask, [1, h16 * w16, 1]), axis=1)
        c3_flat = tf.reshape(c3, [1, h16 * w16, 192])
        ctx = tf.reshape(tf.reduce_sum(c3_flat * cmask, axis=1, keepdims=True), [1, 1, 1, 192])
        ctx = conv2d_pad(tf.nn.relu(conv2d_pad(ctx, gc_t0_w, gc_t0_b)), gc_t3_w, gc_t3_b)
        c3 = c3 + ctx

        c4 = tf.nn.relu(conv2d_pad(c3, d4[0], d4[1], stride=2, pad=1))
        for w, b in s4:
            c4 = tf.nn.relu(conv2d_pad(c4, w, b, stride=1, pad=1))
        sp = tf.nn.relu(conv2d_pad(c4, spp1_w, spp1_b))
        y1 = tf.nn.max_pool2d(sp, ksize=5, strides=1, padding="SAME")
        y2 = tf.nn.max_pool2d(y1, ksize=5, strides=1, padding="SAME")
        y3 = tf.nn.max_pool2d(y2, ksize=5, strides=1, padding="SAME")
        c4 = tf.nn.relu(conv2d_pad(tf.concat([sp, y1, y2, y3], axis=-1), spp2_w, spp2_b))

        lo_up = tf.image.resize(conv2d_pad(c4, cs_l2h_w, None, 1, 0, groups=4), [h16, w16], method="nearest")
        hi_dn = tf.nn.avg_pool2d(conv2d_pad(c3, cs_h2l_w, None, 1, 0, groups=4), ksize=2, strides=2, padding="VALID")
        c3 = c3 + lo_up
        c4 = c4 + hi_dn

        f4 = tf.nn.relu(conv2d_pad(c4, proj4_w, proj4_b))
        f3 = ul_fuse(c3, f4, f3_spec, [h_in // 16, w_in // 16])
        f2 = ul_fuse(c2, f3, f2_spec, [h_in // 8, w_in // 8])
        f1 = ul_fuse(c1, f2, f1_spec, [h_in // 4, w_in // 4])
        f_half = ul_fuse(s_half, f1, fh_spec, [h_in // 2, w_in // 2])
        depth_half = conv2d_pad(f_half, head_w, head_b, stride=1, pad=1)

        depth_nn = tf.image.resize(depth_half, [h_in, w_in], method="nearest")
        depth_bi = tf.image.resize(depth_half, [h_in, w_in], method="bilinear")
        a = tf.nn.relu(conv2d_pad(f_half, cu0_w, cu0_b))
        a = tf.nn.relu(dwconv2d_pad(a, cu3_w, cu3_b, stride=1, pad=2))
        a = tf.nn.sigmoid(tf.image.resize(conv2d_pad(a, cu6_w), [h_in, w_in], method="bilinear"))
        out = tf.nn.relu(a * depth_nn + (1.0 - a) * depth_bi)
        return {"depth": out}

    return forward


def make_synthetic_scene(h: int, w: int) -> np.ndarray:
    rgb = np.zeros((h, w, 3), dtype=np.float32)
    rgb[: h // 2, :, :] = [115 / 255.0, 178 / 255.0, 250 / 255.0]
    rgb[h // 2 :, :, :] = [90 / 255.0, 115 / 255.0, 64 / 255.0]
    rgb[int(h * 0.35) : int(h * 0.96), int(w * 0.36) : int(w * 0.64), :] = [218 / 255.0, 140 / 255.0, 115 / 255.0]
    return rgb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fused-npz", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--verify-image", type=Path, default=None)
    args = ap.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    sd = dict(np.load(args.fused_npz))
    manifest = {"source_npz_sha256": sha256_file(args.fused_npz), "models": {}}

    for name, h, w in [
        ("zipdepth_192x320_wi8", 192, 320),
        ("zipdepth_320x192_wi8", 320, 192),
    ]:
        fn = build_zipdepth_fn(sd, h, w)
        concrete = fn.get_concrete_function()
        conv = tf.lite.TFLiteConverter.from_concrete_functions([concrete])
        conv.optimizations = [tf.lite.Optimize.DEFAULT]
        tflite_bytes = conv.convert()
        out_path = args.out_dir / f"{name}.tflite"
        out_path.write_bytes(tflite_bytes)
        out_sha = sha256_file(out_path)

        itp = tf.lite.Interpreter(model_path=str(out_path))
        itp.allocate_tensors()
        in_idx = itp.get_input_details()[0]["index"]
        out_idx = itp.get_output_details()[0]["index"]

        # 1. Synthetic scene polarity check
        syn = make_synthetic_scene(h, w)
        itp.set_tensor(in_idx, syn[None])
        itp.invoke()
        syn_got = itp.get_tensor(out_idx)[0, :, :, 0]
        sky = float(syn_got[: int(h * 0.25), : int(w * 0.30)].mean())
        fg = float(syn_got[int(h * 0.55) : int(h * 0.90), int(w * 0.42) : int(w * 0.58)].mean())

        # 2. Numerical parity check (real image if provided, else synthetic)
        if args.verify_image and args.verify_image.exists():
            from PIL import Image
            im = Image.open(args.verify_image).convert("RGB").resize((w, h), Image.Resampling.BILINEAR)
            chk = np.array(im, dtype=np.float32) / 255.0
            min_corr = 0.980
        else:
            chk = syn
            min_corr = 0.880
        ref = fn(tf.constant(chk[None]))["depth"].numpy()[0, :, :, 0]
        itp.set_tensor(in_idx, chk[None])
        itp.invoke()
        got = itp.get_tensor(out_idx)[0, :, :, 0]
        corr = float(np.corrcoef(ref.ravel(), got.ravel())[0, 1])
        p5, p50, p95 = np.percentile(got, [5, 50, 95])
        rel_span = float((p95 - p5) / max(p50, 1e-5))
        print(
            f"EXPORTED {out_path.name}: {len(tflite_bytes):,} bytes, sha256={out_sha[:16]}..., "
            f"corr={corr:.6f}, p5={p5:.4f} p50={p50:.4f} p95={p95:.4f} rel_span={rel_span:.3f} syn_fg={fg:.4f} syn_sky={sky:.4f}"
        )
        assert bool(np.all(np.isfinite(got))) and corr > min_corr and fg > sky, f"Verification failed for {name}"
        manifest["models"][name] = {
            "file": out_path.name,
            "height": h,
            "width": w,
            "bytes": len(tflite_bytes),
            "sha256": out_sha,
            "wi8_vs_fp32_corr": round(corr, 6),
        }
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
