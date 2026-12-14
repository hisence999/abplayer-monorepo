"""Offline & model-parameter audit for AB Player Wave 3 on-device 2D->3D (v2: LiteRT 2.4.1 + DAV2-S WI8).

Exercises the EXACT production native C++ LiteRT 2.4.1 depth engine (`abplayer_depth.dll` + `libLiteRt.dll`)
with the bundled dual-aspect Depth Anything V2 Small WI8 models (`dav2_s_196x336_wi8.tflite` for landscape
and `dav2_s_336x196_wi8.tflite` for portrait), then simulates the exact HLSL depth post-processing
(3x3 RGB-guided bilateral + soft foreground dilation + border convergence taper + motion-gated temporal
EMA with scene-cut reset) and 8-step visibility-ordered epipolar stereo relief warp, comparing against:
  1. Forward Z-buffered stereo ground truth (occlusion & disocclusion masks)
  2. Naive 1-tap backward warp (baseline showing foldover / foreground slicing / ghosting)

Outputs machine-readable JSON metrics and visual diagnostic contact sheets (RGB, depth,
anaglyph, |L-R|x3 difference) into --out.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import math
import os
import subprocess
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODELS_DIR = PROJECT_ROOT / "Assets/StreamingAssets/Depth"
DEFAULT_PLUGIN_DIR = PROJECT_ROOT / "Assets/Plugins/x86_64"

PINNED_MODEL_SHA256 = {
    "dav2_s_196x336_wi8.tflite": "2f3902c5b83b130588a2798e12857d03848c4b7cae77b71431e4038c0138b8bb",
    "dav2_s_336x196_wi8.tflite": "07561a470e0ab75d044e0b95c038a66ee2b93a65aa1a98b9d0b6419cd8456d9f",
}


class AbpDepthResultMeta(ctypes.Structure):
    _fields_ = [
        ("frame_seq", ctypes.c_int64),
        ("media_pts_ms", ctypes.c_int64),
        ("generation", ctypes.c_int32),
        ("width", ctypes.c_int32),
        ("height", ctypes.c_int32),
        ("scene_cut", ctypes.c_int32),
        ("inference_ms", ctypes.c_float),
        ("raw_min", ctypes.c_float),
        ("raw_max", ctypes.c_float),
        ("confidence", ctypes.c_float),
    ]


class AbpDepthEngineInfo(ctypes.Structure):
    _fields_ = [
        ("state", ctypes.c_int32),
        ("input_width", ctypes.c_int32),
        ("input_height", ctypes.c_int32),
        ("output_width", ctypes.c_int32),
        ("output_height", ctypes.c_int32),
        ("using_gpu", ctypes.c_int32),
        ("fully_gpu_accelerated", ctypes.c_int32),
        ("init_ms", ctypes.c_float),
        ("completed_frames", ctypes.c_int32),
    ]


class NativeDepthRunner:
    """Thin ctypes wrapper around production Assets/Plugins/x86_64/abplayer_depth.dll."""

    def __init__(self, plugin_dir: Path, model_path: Path):
        self._dll_dir_handle = os.add_dll_directory(str(plugin_dir.resolve())) if hasattr(os, "add_dll_directory") else None
        self.lib = ctypes.CDLL(str((plugin_dir / "abplayer_depth.dll").resolve()))
        self._bind_signatures()
        self.engine = self.lib.abp_depth_create_async(
            str(model_path).encode("utf-8"), b"", b"", b"", 0, 1, 4
        )
        if not self.engine:
            raise RuntimeError(f"abp_depth_create_async failed for {model_path}")
        self.info, self.backend = self._wait_ready()
        self._seq = 0
        self._gen = 1

    def _bind_signatures(self):
        self.lib.abp_depth_create_async.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_int32, ctypes.c_int32, ctypes.c_int32,
        ]
        self.lib.abp_depth_create_async.restype = ctypes.c_void_p
        self.lib.abp_depth_destroy.argtypes = [ctypes.c_void_p]
        self.lib.abp_depth_destroy.restype = None
        self.lib.abp_depth_get_info.argtypes = [
            ctypes.c_void_p, ctypes.POINTER(AbpDepthEngineInfo),
            ctypes.c_char_p, ctypes.c_int32, ctypes.c_char_p, ctypes.c_int32,
        ]
        self.lib.abp_depth_get_info.restype = ctypes.c_int32
        self.lib.abp_depth_submit_rgba.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32,
            ctypes.c_int64, ctypes.c_int64, ctypes.c_int32, ctypes.c_int32,
        ]
        self.lib.abp_depth_submit_rgba.restype = ctypes.c_int32
        self.lib.abp_depth_reset_temporal.argtypes = [ctypes.c_void_p, ctypes.c_int32]
        self.lib.abp_depth_reset_temporal.restype = None
        self.lib.abp_depth_try_acquire_r16.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int32, ctypes.POINTER(AbpDepthResultMeta),
        ]
        self.lib.abp_depth_try_acquire_r16.restype = ctypes.c_int32

    def _wait_ready(self, timeout_s: float = 15.0) -> tuple[AbpDepthEngineInfo, str]:
        info = AbpDepthEngineInfo()
        backend = ctypes.create_string_buffer(128)
        err = ctypes.create_string_buffer(512)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            self.lib.abp_depth_get_info(self.engine, ctypes.byref(info), backend, len(backend), err, len(err))
            if info.state == 1:
                return info, backend.value.decode("utf-8", errors="replace")
            if info.state == 2:
                raise RuntimeError(f"Native LiteRT engine init error: {err.value.decode('utf-8', errors='replace')}")
            time.sleep(0.01)
        raise TimeoutError("Timed out waiting for native LiteRT depth engine initialization")

    def reset(self):
        self._gen += 1
        self.lib.abp_depth_reset_temporal(self.engine, self._gen)

    def infer(self, rgb_hw3_float: np.ndarray) -> tuple[np.ndarray, dict]:
        w, h = int(self.info.input_width), int(self.info.input_height)
        resized = resize_np(rgb_hw3_float, w, h)
        rgba = np.empty((h, w, 4), dtype=np.uint8)
        rgba[..., :3] = np.clip(np.round(resized * 255.0), 0, 255).astype(np.uint8)
        rgba[..., 3] = 255
        rgba_contig = np.ascontiguousarray(rgba)
        self._seq += 1
        ok = self.lib.abp_depth_submit_rgba(
            self.engine, rgba_contig.ctypes.data, w, h, self._seq, self._seq * 100, self._gen, 0
        )
        if ok != 1:
            raise RuntimeError("abp_depth_submit_rgba rejected frame")

        out_w, out_h = int(self.info.output_width), int(self.info.output_height)
        r16 = np.empty((out_h, out_w), dtype=np.uint16)
        meta = AbpDepthResultMeta()
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            got = self.lib.abp_depth_try_acquire_r16(self.engine, r16.ctypes.data, r16.size, ctypes.byref(meta))
            if got == 1 and meta.frame_seq == self._seq and meta.generation == self._gen:
                norm = r16.astype(np.float32) / 65535.0
                stats = {
                    "raw_min": round(float(meta.raw_min), 4),
                    "raw_max": round(float(meta.raw_max), 4),
                    "inference_ms": round(float(meta.inference_ms), 2),
                    "confidence": round(float(meta.confidence), 3),
                    "scene_cut": bool(meta.scene_cut),
                    "norm_p05": round(float(np.percentile(norm, 5)), 4),
                    "norm_p50": round(float(np.percentile(norm, 50)), 4),
                    "norm_p95": round(float(np.percentile(norm, 95)), 4),
                    "finite": bool(np.all(np.isfinite(norm))),
                }
                return norm, stats
            time.sleep(0.002)
        raise TimeoutError(f"Timed out waiting for native depth frame_seq={self._seq}")

    def close(self):
        if getattr(self, "engine", None):
            self.lib.abp_depth_destroy(self.engine)
            self.engine = None
        if getattr(self, "_dll_dir_handle", None) is not None:
            self._dll_dir_handle.close()
            self._dll_dir_handle = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_video_dimensions(video_path: Path) -> tuple[int, int]:
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(video_path),
    ]
    out = subprocess.check_output(cmd, text=True).strip()
    parts = out.splitlines()[0].split("x")
    return int(parts[0]), int(parts[1])


def extract_video_frames(video_path: Path, timestamps_sec: list[float], width: int, height: int) -> list[np.ndarray]:
    """Decode RGB float32 [H, W, 3] frames in [0, 1] at exact timestamps using ffmpeg."""
    frames = []
    for ts in timestamps_sec:
        cmd = [
            "ffmpeg", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(video_path),
            "-frames:v", "1", "-vf", f"scale={width}:{height}:flags=bilinear",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
        ]
        raw = subprocess.check_output(cmd)
        if len(raw) != width * height * 3:
            continue
        arr = np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3).astype(np.float32) / 255.0
        frames.append(arr)
    return frames


def extract_video_sequence(video_path: Path, start_sec: float, duration_sec: float, fps: float, width: int, height: int) -> list[np.ndarray]:
    cmd = [
        "ffmpeg", "-v", "error", "-ss", f"{start_sec:.3f}", "-t", f"{duration_sec:.3f}",
        "-i", str(video_path),
        "-vf", f"fps={fps:.3f},scale={width}:{height}:flags=bilinear",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
    ]
    raw = subprocess.check_output(cmd)
    frame_bytes = width * height * 3
    n = len(raw) // frame_bytes
    return [
        np.frombuffer(raw[i * frame_bytes:(i + 1) * frame_bytes], dtype=np.uint8)
        .reshape(height, width, 3).astype(np.float32) / 255.0
        for i in range(n)
    ]


def resize_np(arr: np.ndarray, out_w: int, out_h: int) -> np.ndarray:
    if arr.ndim == 2:
        img = Image.fromarray(arr.astype(np.float32), mode="F").resize((out_w, out_h), Image.BILINEAR)
        return np.asarray(img, dtype=np.float32)
    u8 = np.clip(np.round(arr * 255.0), 0, 255).astype(np.uint8)
    img = Image.fromarray(u8, mode="RGB").resize((out_w, out_h), Image.BILINEAR)
    return np.asarray(img, dtype=np.float32) / 255.0


def postprocess_depth_gpu_equiv(
    depth_in: np.ndarray,
    rgb_in: np.ndarray,
    bilateral_radius: int = 1,
    sigma_color: float = 0.085,
    sigma_space: float = 1.2,
    fg_dilation: float = 0.40,
    border_taper_y: float = 0.055,
    border_taper_x: float = 0.04,
    convergence: float = 0.58,
) -> np.ndarray:
    """Exact NumPy equivalent of ABPlayerOnDeviceDepthPost.shader (3x3 joint bilateral + dilation + border taper)."""
    h, w = depth_in.shape
    num = np.zeros_like(depth_in)
    den = np.zeros_like(depth_in)
    pad_d = np.pad(depth_in, bilateral_radius, mode="edge")
    pad_c = np.pad(rgb_in, ((bilateral_radius, bilateral_radius), (bilateral_radius, bilateral_radius), (0, 0)), mode="edge")
    inv_2sc2 = 1.0 / max(2.0 * sigma_color * sigma_color, 1e-6)
    inv_2ss2 = 1.0 / max(2.0 * sigma_space * sigma_space, 1e-6)

    for dy in range(-bilateral_radius, bilateral_radius + 1):
        for dx in range(-bilateral_radius, bilateral_radius + 1):
            ws = math.exp(-(dx * dx + dy * dy) * inv_2ss2)
            nb_d = pad_d[bilateral_radius + dy:bilateral_radius + dy + h,
                         bilateral_radius + dx:bilateral_radius + dx + w]
            nb_c = pad_c[bilateral_radius + dy:bilateral_radius + dy + h,
                         bilateral_radius + dx:bilateral_radius + dx + w]
            diff = nb_c - rgb_in
            color_d2 = (diff[..., 0] ** 2 + diff[..., 1] ** 2 + diff[..., 2] ** 2) * 0.3333333
            wc = np.exp(-color_d2 * inv_2sc2)
            weight = ws * wc
            num += nb_d * weight
            den += weight
    refined = num / np.maximum(den, 1e-6)

    if fg_dilation > 0.0:
        pad1 = np.pad(depth_in, 1, mode="edge")
        local_max = np.maximum.reduce([
            refined,
            pad1[1:1 + h, 0:w], pad1[1:1 + h, 2:2 + w],
            pad1[0:h, 1:1 + w], pad1[2:2 + h, 1:1 + w],
        ])
        cliff = np.clip((local_max - refined - 0.03) / 0.14, 0.0, 1.0)
        refined = refined + (local_max - refined) * (fg_dilation * cliff)

    if border_taper_y > 0.0 or border_taper_x > 0.0:
        ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
        xs = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
        edge_y = np.minimum(ys, 1.0 - ys)
        edge_x = np.minimum(xs, 1.0 - xs)
        wy = np.clip((edge_y - 0.015) / max(border_taper_y, 1e-5), 0.0, 1.0) if border_taper_y > 0 else np.ones_like(ys)
        wx = np.clip((edge_x - 0.012) / max(border_taper_x, 1e-5), 0.0, 1.0) if border_taper_x > 0 else np.ones_like(xs)
        wy = wy * wy * (3.0 - 2.0 * wy)
        wx = wx * wx * (3.0 - 2.0 * wx)
        mask = wy * wx
        refined = convergence + (refined - convergence) * mask

    return np.clip(refined, 0.0, 1.0)


def sample_bilinear_1d_x(img_hwc: np.ndarray, u_hw: np.ndarray) -> np.ndarray:
    h, w = img_hwc.shape[:2]
    x = np.clip(u_hw, 0.0, 1.0) * (w - 1)
    x0 = np.floor(x).astype(np.int32)
    x1 = np.minimum(x0 + 1, w - 1)
    frac = (x - x0).astype(np.float32)
    y = np.arange(h, dtype=np.int32)[:, None]
    if img_hwc.ndim == 3:
        return img_hwc[y, x0] * (1.0 - frac[..., None]) + img_hwc[y, x1] * frac[..., None]
    return img_hwc[y, x0] * (1.0 - frac) + img_hwc[y, x1] * frac


def warp_naive_1tap(rgb: np.ndarray, depth: np.ndarray, eye: int, strength: float, convergence: float) -> tuple[np.ndarray, np.ndarray]:
    h, w = depth.shape
    u = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :].repeat(h, axis=0)
    eye_sign = -1.0 if eye == 0 else 1.0
    disp = 0.5 * strength * (depth - convergence)
    sample_u = np.clip(u + eye_sign * disp, 0.0, 1.0)
    return sample_bilinear_1d_x(rgb, sample_u), sample_u


def warp_epipolar_relief(
    rgb: np.ndarray,
    depth: np.ndarray,
    eye: int,
    strength: float,
    convergence: float,
    steps: int = 8,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Exact NumPy mirror of ABPlayerOnDevice3D.cginc (8-step epipolar relief search)."""
    h, w = depth.shape
    u_out = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :].repeat(h, axis=0)
    eye_sign = -1.0 if eye == 0 else 1.0
    half_str = 0.5 * strength
    bound_a = eye_sign * half_str * (0.0 - convergence)
    bound_b = eye_sign * half_str * (1.0 - convergence)
    off_lo = min(bound_a, bound_b)
    off_hi = max(bound_a, bound_b)

    best_u = np.copy(u_out)
    best_depth = np.full((h, w), -1.0, dtype=np.float32)
    hit_mask = np.zeros((h, w), dtype=bool)
    bg_u = np.copy(u_out)
    bg_depth = np.full((h, w), 9.0, dtype=np.float32)

    step_du = (off_hi - off_lo) / float(max(steps, 1))
    hit_tol = 0.65 * step_du

    us_list, d_list, f_list = [], [], []
    for i in range(steps + 1):
        t = i / float(steps)
        us = np.clip(u_out + off_lo + (off_hi - off_lo) * t, 0.0, 1.0)
        d = sample_bilinear_1d_x(depth, us)
        f = (us - eye_sign * half_str * (d - convergence)) - u_out
        us_list.append(us)
        d_list.append(d)
        f_list.append(f)

    for i in range(steps + 1):
        us, d, f = us_list[i], d_list[i], f_list[i]
        slope_l = np.abs(d - d_list[i - 1]) if i > 0 else np.zeros_like(d)
        slope_r = np.abs(d_list[i + 1] - d) if i < steps else np.zeros_like(d)
        min_side_slope = np.minimum(slope_l, slope_r)
        max_side_slope = np.maximum(slope_l, slope_r)

        bg_score = d + 0.35 * max_side_slope
        is_deeper = bg_score < bg_depth
        bg_depth = np.where(is_deeper, bg_score, bg_depth)
        bg_u = np.where(is_deeper, us, bg_u)

        direct_hit = (np.abs(f) <= hit_tol) & (min_side_slope < 0.08)
        take_direct = direct_hit & (d > best_depth)
        best_depth = np.where(take_direct, d, best_depth)
        best_u = np.where(take_direct, us, best_u)
        hit_mask |= direct_hit

        if i > 0:
            prev_us, prev_d, prev_f = us_list[i - 1], d_list[i - 1], f_list[i - 1]
            du = np.maximum(us - prev_us, 1e-6)
            df = f - prev_f
            stretch = df / du
            crossing = (prev_f <= 0.0) & (f >= 0.0) & (stretch < 1.75)
            alpha = np.clip(-prev_f / np.maximum(df, 1e-6), 0.0, 1.0)
            cross_u = prev_us + (us - prev_us) * alpha
            cross_d = prev_d + (d - prev_d) * alpha
            take = crossing & (cross_d > best_depth)
            best_depth = np.where(take, cross_d, best_depth)
            best_u = np.where(take, cross_u, best_u)
            hit_mask |= crossing

    final_u = np.where(hit_mask, best_u, bg_u)
    return sample_bilinear_1d_x(rgb, final_u), final_u, ~hit_mask


def forward_zbuffer_gt(rgb: np.ndarray, depth: np.ndarray, eye: int, strength: float, convergence: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    h, w = depth.shape
    eye_sign = -1.0 if eye == 0 else 1.0
    half_str = 0.5 * strength
    gt_rgb = np.zeros_like(rgb)
    gt_d = np.full((h, w), -1.0, dtype=np.float32)
    gt_u = np.full((h, w), -1.0, dtype=np.float32)

    w2 = w * 2
    u_s = np.linspace(0.0, 1.0, w2, dtype=np.float32)[None, :].repeat(h, axis=0)
    d_s = sample_bilinear_1d_x(depth, u_s)
    c_s = sample_bilinear_1d_x(rgb, u_s)
    u_proj = u_s - eye_sign * half_str * (d_s - convergence)
    x_dst = np.round(u_proj * (w - 1)).astype(np.int32)
    valid = (x_dst >= 0) & (x_dst < w)

    order = np.argsort(d_s, axis=1)
    rows = np.arange(h, dtype=np.int32)[:, None]
    xd_ord = x_dst[rows, order]
    v_ord = valid[rows, order]
    ds_ord = d_s[rows, order]
    cs_ord = c_s[rows, order]
    us_ord = u_s[rows, order]
    for k in range(w2):
        r = np.nonzero(v_ord[:, k])[0]
        x = xd_ord[r, k]
        gt_d[r, x] = ds_ord[r, k]
        gt_rgb[r, x] = cs_ord[r, k]
        gt_u[r, x] = us_ord[r, k]
    return gt_rgb, gt_d, gt_u


def evaluate_stereo_pair(rgb: np.ndarray, depth: np.ndarray, strength: float, convergence: float, relief_steps: int = 8) -> dict:
    h, w = depth.shape
    gx = np.abs(np.diff(depth, axis=1, prepend=depth[:, :1]))
    cliff_mask = gx > 0.035
    pad_px = max(4, int(math.ceil(0.5 * strength * w)) + 2)
    csum = np.cumsum(np.pad(cliff_mask.astype(np.int32), ((0, 0), (pad_px, pad_px))), axis=1)
    edge_band = (csum[:, 2 * pad_px:] - csum[:, :-2 * pad_px]) > 0

    results = {}
    for name in ("naive", "relief"):
        occ_rgb_errs, occ_fg_slice_rates, disocc_fg_bleed_rates, overall_psnrs = [], [], [], []
        eye_outputs, eye_disocc_masks, eye_u_maps = [], [], []
        for eye in (0, 1):
            gt_rgb, gt_d, _ = forward_zbuffer_gt(rgb, depth, eye, strength, convergence)
            valid_gt = gt_d >= 0.0
            disocc_gt = ~valid_gt

            if name == "naive":
                pred_rgb, pred_u = warp_naive_1tap(rgb, depth, eye, strength, convergence)
            else:
                pred_rgb, pred_u, _ = warp_epipolar_relief(rgb, depth, eye, strength, convergence, steps=relief_steps)

            eye_outputs.append(pred_rgb)
            eye_disocc_masks.append(disocc_gt)
            eye_u_maps.append(pred_u)

            diff_vis = np.abs(pred_rgb - gt_rgb)[valid_gt]
            mse = float(np.mean(diff_vis ** 2)) if diff_vis.size else 0.0
            overall_psnrs.append(10.0 * math.log10(1.0 / max(mse, 1e-8)))

            cliff_vis = valid_gt & edge_band
            if np.any(cliff_vis):
                pred_d_at_u = sample_bilinear_1d_x(depth, pred_u)
                occ_fg_slice_rates.append(float(np.mean((gt_d[cliff_vis] - pred_d_at_u[cliff_vis]) > 0.12)))
                occ_rgb_errs.append(float(np.mean(np.abs(pred_rgb[cliff_vis] - gt_rgb[cliff_vis]))))
            else:
                occ_fg_slice_rates.append(0.0)
                occ_rgb_errs.append(0.0)

            if np.any(disocc_gt):
                pred_d_hole = sample_bilinear_1d_x(depth, pred_u)[disocc_gt]
                shifts = np.linspace(-pad_px, pad_px, 7).astype(np.int32)
                local_bg_d = np.minimum.reduce([np.roll(depth, int(s), axis=1) for s in shifts])
                disocc_fg_bleed_rates.append(float(np.mean((pred_d_hole - local_bg_d[disocc_gt]) > 0.12)))
            else:
                disocc_fg_bleed_rates.append(0.0)

        disp_lr = eye_u_maps[1] - eye_u_maps[0]
        border_y = max(2, int(round(0.03 * h)))
        border_x = max(2, int(round(0.025 * w)))
        border_mask = np.zeros((h, w), dtype=bool)
        border_mask[:border_y, :] = True
        border_mask[-border_y:, :] = True
        border_mask[:, :border_x] = True
        border_mask[:, -border_x:] = True

        results[name] = {
            "visible_psnr_db": round(float(np.mean(overall_psnrs)), 2),
            "cliff_mae": round(float(np.mean(occ_rgb_errs)), 4),
            "fg_slice_rate": round(float(np.mean(occ_fg_slice_rates)), 4),
            "disocc_fg_bleed_rate": round(float(np.mean(disocc_fg_bleed_rates)), 4),
            "max_disparity_pct": round(float(np.max(np.abs(disp_lr)) * 100.0), 3),
            "p99_disparity_pct": round(float(np.percentile(np.abs(disp_lr), 99) * 100.0), 3),
            "border_p95_disparity_pct": round(float(np.percentile(np.abs(disp_lr[border_mask]), 95) * 100.0), 3),
            "vertical_disparity_px": 0.0,
            "_left": eye_outputs[0],
            "_right": eye_outputs[1],
        }
    return results


def colorize_inferno(d: np.ndarray) -> np.ndarray:
    d = np.clip(d, 0.0, 1.0)
    stops = np.array([0.0, 0.25, 0.5, 0.75, 1.0], dtype=np.float32)
    colors = np.array([
        [0.00, 0.00, 0.02],
        [0.34, 0.06, 0.43],
        [0.73, 0.21, 0.33],
        [0.98, 0.55, 0.04],
        [0.99, 1.00, 0.64],
    ], dtype=np.float32)
    out = np.zeros((*d.shape, 3), dtype=np.float32)
    for c in range(3):
        out[..., c] = np.interp(d, stops, colors[:, c])
    return np.clip(np.round(out * 255.0), 0, 255).astype(np.uint8)


def make_anaglyph(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    ana = np.stack([left[..., 0], right[..., 1], right[..., 2]], axis=-1)
    return np.clip(np.round(ana * 255.0), 0, 255).astype(np.uint8)


def save_contact_sheet(out_path: Path, rgb: np.ndarray, depth: np.ndarray, res: dict, title: str) -> None:
    h, w = depth.shape
    tw, th = (360, 640) if h > w else (640, 360)

    def to_pil(arr_u8: np.ndarray) -> Image.Image:
        return Image.fromarray(arr_u8, mode="RGB").resize((tw, th), Image.BILINEAR)

    rgb_u8 = np.clip(np.round(rgb * 255.0), 0, 255).astype(np.uint8)
    depth_u8 = colorize_inferno(depth)
    ana_relief = make_anaglyph(res["relief"]["_left"], res["relief"]["_right"])
    ana_naive = make_anaglyph(res["naive"]["_left"], res["naive"]["_right"])
    diff_relief = np.clip(np.abs(res["relief"]["_left"] - res["relief"]["_right"]) * 3.0, 0.0, 1.0)
    diff_naive = np.clip(np.abs(res["naive"]["_left"] - res["naive"]["_right"]) * 3.0, 0.0, 1.0)

    sheet = Image.new("RGB", (tw * 2, th * 3 + 48), (18, 20, 26))
    draw = ImageDraw.Draw(sheet)
    draw.text((14, 12), title, fill=(235, 240, 250))

    tiles = [
        (to_pil(rgb_u8), 0, 48, "Original 2D RGB"),
        (to_pil(depth_u8), tw, 48, "DAV2-S WI8 Refined Depth (Bright=Near)"),
        (to_pil(ana_naive), 0, 48 + th, f"Naive 1-Tap (slice={res['naive']['fg_slice_rate']:.1%}, bleed={res['naive']['disocc_fg_bleed_rate']:.1%})"),
        (to_pil(ana_relief), tw, 48 + th, f"Relief 8-Step (slice={res['relief']['fg_slice_rate']:.1%}, bleed={res['relief']['disocc_fg_bleed_rate']:.1%})"),
        (to_pil((diff_naive * 255).astype(np.uint8)), 0, 48 + 2 * th, f"Naive |L-R|x3 (PSNR={res['naive']['visible_psnr_db']:.1f}dB)"),
        (to_pil((diff_relief * 255).astype(np.uint8)), tw, 48 + 2 * th, f"Relief |L-R|x3 (PSNR={res['relief']['visible_psnr_db']:.1f}dB, border={res['relief']['border_p95_disparity_pct']:.2f}%)"),
    ]
    for img, x, y, label in tiles:
        sheet.paste(img, (x, y))
        draw.rectangle((x + 6, y + 6, min(x + tw - 6, x + 540), y + 26), fill=(10, 12, 16))
        draw.text((x + 12, y + 10), label, fill=(255, 255, 255))
    sheet.save(out_path)


def test_synthetic_depth_sign_and_occlusion(strength: float, convergence: float, steps: int) -> dict:
    h, w = 256, 448
    xs = np.linspace(0, 1, w, dtype=np.float32)[None, :].repeat(h, axis=0)
    ys = np.linspace(0, 1, h, dtype=np.float32)[:, None].repeat(w, axis=1)
    bg = np.stack([
        0.10 + 0.05 * np.sin(xs * 40.0),
        0.25 + 0.15 * np.sin(xs * 60.0 + ys * 20.0),
        0.65 + 0.15 * np.cos(ys * 35.0),
    ], axis=-1).astype(np.float32)
    depth = np.full((h, w), 0.15, dtype=np.float32)
    rgb = bg.copy()
    fg_mask = (xs >= 0.35) & (xs <= 0.65) & (ys >= 0.22) & (ys <= 0.78)
    rgb[fg_mask] = np.array([0.92, 0.14, 0.12], dtype=np.float32)
    depth[fg_mask] = 0.95

    res = evaluate_stereo_pair(rgb, depth, strength, convergence, relief_steps=steps)
    left_r = res["relief"]["_left"][h // 2, :, 0]
    right_r = res["relief"]["_right"][h // 2, :, 0]
    left_cx = float(np.mean(np.nonzero(left_r > 0.7)[0]))
    right_cx = float(np.mean(np.nonzero(right_r > 0.7)[0]))
    return {
        "sign_correct_fg_crossed": bool(left_cx > right_cx),
        "fg_left_center_px": round(left_cx, 2),
        "fg_right_center_px": round(right_cx, 2),
        "fg_disparity_px": round(left_cx - right_cx, 2),
        "naive": {k: v for k, v in res["naive"].items() if not k.startswith("_")},
        "relief": {k: v for k, v in res["relief"].items() if not k.startswith("_")},
    }


def test_temporal_ema_and_scene_cuts(runner: NativeDepthRunner, video_path: Path, start_sec: float, duration_sec: float) -> dict:
    w, h = int(runner.info.input_width), int(runner.info.input_height)
    frames = extract_video_sequence(video_path, start_sec, duration_sec, fps=10.0, width=w, height=h)
    if len(frames) < 4:
        return {"skipped": True, "frames": len(frames)}

    runner.reset()
    prev_luma = None
    ema_depth = None
    raw_diffs, ema_diffs = [], []
    cuts_detected = 0
    cut_prev_shot_diffs = []
    prev_raw = None

    for rgb in frames:
        d_raw, _ = runner.infer(rgb)
        d_post = postprocess_depth_gpu_equiv(d_raw, rgb)
        luma = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]

        if prev_luma is None:
            ema_depth = d_post.copy()
            prev_luma = luma
            prev_raw = d_post.copy()
            continue

        luma_diff = np.abs(luma - prev_luma)
        mad = float(np.mean(luma_diff))
        if mad > 0.18:
            cuts_detected += 1
            cut_prev_shot_diffs.append(float(np.mean(np.abs(d_post - ema_depth))))
            ema_depth = d_post.copy()
        else:
            motion = np.clip((luma_diff - 0.025) / 0.10, 0.0, 1.0)
            depth_jump = np.clip((np.abs(d_post - ema_depth) - 0.08) / 0.18, 0.0, 1.0)
            alpha = 0.28 + 0.62 * np.maximum(motion, depth_jump)
            new_ema = ema_depth * (1.0 - alpha) + d_post * alpha
            if mad < 0.03:
                raw_diffs.append(float(np.sqrt(np.mean((d_post - prev_raw) ** 2))))
                ema_diffs.append(float(np.sqrt(np.mean((new_ema - ema_depth) ** 2))))
            ema_depth = new_ema

        prev_luma = luma
        prev_raw = d_post

    return {
        "frames": len(frames),
        "cuts_detected": cuts_detected,
        "cut_mean_depth_jump": round(float(np.mean(cut_prev_shot_diffs)), 5) if cut_prev_shot_diffs else 0.0,
        "static_frames": len(raw_diffs),
        "raw_temporal_rms": round(float(np.mean(raw_diffs)), 5) if raw_diffs else 0.0,
        "ema_temporal_rms": round(float(np.mean(ema_diffs)), 5) if ema_diffs else 0.0,
        "jitter_reduction_pct": round((1.0 - float(np.mean(ema_diffs)) / max(float(np.mean(raw_diffs)), 1e-6)) * 100.0, 1) if raw_diffs else 0.0,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit Wave 3 LiteRT DAV2-S WI8 depth & 8-step stereo relief quality")
    ap.add_argument("--models-dir", type=Path, default=DEFAULT_MODELS_DIR, help="Directory with dav2_s_*_wi8.tflite models")
    ap.add_argument("--plugin-dir", type=Path, default=DEFAULT_PLUGIN_DIR, help="Directory with abplayer_depth.dll + libLiteRt.dll")
    ap.add_argument("--videos", nargs="+", type=Path, required=True, help="Real test MP4 videos (landscape and/or portrait)")
    ap.add_argument("--out", required=True, type=Path, help="Output directory for JSON report and diagnostic PNGs")
    ap.add_argument("--strength", type=float, default=0.024, help="Total L-R stereo disparity strength")
    ap.add_argument("--convergence", type=float, default=0.58, help="Zero-parallax convergence depth in [0,1]")
    ap.add_argument("--steps", type=int, default=8, help="Epipolar relief search steps (matches ABPLAYER_RELIEF_STEPS=8)")
    args = ap.parse_args()

    args.out.mkdir(parents=True, exist_ok=True)
    model_checks = {}
    for fname, expected_sha in PINNED_MODEL_SHA256.items():
        mp = args.models_dir / fname
        digest = sha256_file(mp)
        model_checks[fname] = {"sha256": digest, "matches_pinned": digest == expected_sha, "bytes": mp.stat().st_size}

    report = {
        "models": model_checks,
        "params": {"strength": args.strength, "convergence": args.convergence, "relief_steps": args.steps, "bilateral": "3x3"},
        "synthetic_geometry": test_synthetic_depth_sign_and_occlusion(args.strength, args.convergence, args.steps),
        "video_frames": [],
        "temporal_sequences": [],
    }

    with (
        NativeDepthRunner(args.plugin_dir, args.models_dir / "dav2_s_196x336_wi8.tflite") as land_runner,
        NativeDepthRunner(args.plugin_dir, args.models_dir / "dav2_s_336x196_wi8.tflite") as port_runner,
    ):
        report["backend"] = land_runner.backend
        for vpath in args.videos:
            if not vpath.exists():
                continue
            vw, vh = probe_video_dimensions(vpath)
            is_portrait = vh > vw
            runner = port_runner if is_portrait else land_runner
            eval_w, eval_h = (360, 640) if is_portrait else (640, 360)
            in_w, in_h = int(runner.info.input_width), int(runner.info.input_height)
            ts_list = [2.0, 7.0, 14.0, 22.0]
            frames = extract_video_frames(vpath, ts_list, eval_w, eval_h)
            runner.reset()
            for idx, rgb in enumerate(frames):
                d_raw, d_stats = runner.infer(rgb)
                rgb_in = resize_np(rgb, in_w, in_h)
                d_post = postprocess_depth_gpu_equiv(d_raw, rgb_in, convergence=args.convergence)
                d_full = resize_np(d_post, eval_w, eval_h)

                res = evaluate_stereo_pair(rgb, d_full, args.strength, args.convergence, relief_steps=args.steps)
                sheet_name = f"{vpath.stem}_{'port' if is_portrait else 'land'}_t{int(ts_list[idx]):02d}s.png"
                save_contact_sheet(
                    args.out / sheet_name, rgb, d_full, res,
                    f"{vpath.name} ({vw}x{vh}, model {in_w}x{in_h}) @ {ts_list[idx]:.0f}s | str={args.strength:.3f} conv={args.convergence:.2f} steps={args.steps}",
                )
                report["video_frames"].append({
                    "video": vpath.name,
                    "orientation": "portrait" if is_portrait else "landscape",
                    "model_input": f"{in_w}x{in_h}",
                    "timestamp_s": ts_list[idx],
                    "depth_stats": d_stats,
                    "naive": {k: v for k, v in res["naive"].items() if not k.startswith("_")},
                    "relief": {k: v for k, v in res["relief"].items() if not k.startswith("_")},
                    "contact_sheet": sheet_name,
                })

            if len(report["temporal_sequences"]) < 2:
                seq = test_temporal_ema_and_scene_cuts(runner, vpath, 0.5, 8.0)
                seq["video"] = vpath.name
                seq["orientation"] = "portrait" if is_portrait else "landscape"
                report["temporal_sequences"].append(seq)

    n_slice = float(np.mean([f["naive"]["fg_slice_rate"] for f in report["video_frames"]])) if report["video_frames"] else 0.0
    r_slice = float(np.mean([f["relief"]["fg_slice_rate"] for f in report["video_frames"]])) if report["video_frames"] else 0.0
    n_bleed = float(np.mean([f["naive"]["disocc_fg_bleed_rate"] for f in report["video_frames"]])) if report["video_frames"] else 0.0
    r_bleed = float(np.mean([f["relief"]["disocc_fg_bleed_rate"] for f in report["video_frames"]])) if report["video_frames"] else 0.0
    n_psnr = float(np.mean([f["naive"]["visible_psnr_db"] for f in report["video_frames"]])) if report["video_frames"] else 0.0
    r_psnr = float(np.mean([f["relief"]["visible_psnr_db"] for f in report["video_frames"]])) if report["video_frames"] else 0.0
    max_border = float(max((f["relief"]["border_p95_disparity_pct"] for f in report["video_frames"]), default=0.0))
    max_disp = float(max((f["relief"]["max_disparity_pct"] for f in report["video_frames"]), default=0.0))

    passed = (
        all(m["matches_pinned"] for m in model_checks.values())
        and report["synthetic_geometry"]["sign_correct_fg_crossed"]
        and r_slice <= 0.03
        and r_bleed <= 0.05
        and r_psnr > n_psnr
        and max_border <= 0.45
        and max_disp <= 3.2
    )
    report["summary"] = {
        "passed": passed,
        "models_pinned_ok": all(m["matches_pinned"] for m in model_checks.values()),
        "naive_avg_psnr_db": round(n_psnr, 2),
        "relief_avg_psnr_db": round(r_psnr, 2),
        "naive_avg_fg_slice_rate": round(n_slice, 4),
        "relief_avg_fg_slice_rate": round(r_slice, 4),
        "naive_avg_disocc_bleed_rate": round(n_bleed, 4),
        "relief_avg_disocc_bleed_rate": round(r_bleed, 4),
        "max_border_p95_disparity_pct": round(max_border, 3),
        "max_disparity_pct": round(max_disp, 3),
    }

    (args.out / "audit_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"models": model_checks, "synthetic": report["synthetic_geometry"], "summary": report["summary"], "temporal": report["temporal_sequences"]}, indent=2, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
