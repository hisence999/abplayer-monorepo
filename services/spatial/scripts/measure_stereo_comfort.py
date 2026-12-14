
"""Measure visible horizontal disparity and motion-compensated jitter in delivered SBS HLS."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.compare_stereo import probe
from spatial_3d_server.config import ServerConfig


@contextmanager
def frames(path, ffmpeg, width, height, mode="sbs"):
    out_w, out_h = (width * 2, height) if mode == "sbs" else (width, height * 2)
    frame_bytes = out_w * out_h
    p = subprocess.Popen([ffmpeg, "-v", "error", "-threads", "4", "-i", str(path), "-an", "-vf",
                          f"scale={out_w}:{out_h}:flags=area", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    def read():
        while data := p.stdout.read(frame_bytes):
            if len(data) != frame_bytes:
                raise RuntimeError(f"Incomplete frame in {path}")
            yield np.frombuffer(data, np.uint8).reshape(out_h, out_w)
        if p.wait():
            raise RuntimeError(f"Decode failed for {path}")
    try:
        yield read()
    finally:
        if p.poll() is None:
            p.terminate()
        p.wait()
        p.stdout.close()


def disparities(image, matcher, xx, yy, mode="sbs"):
    left, right = np.hsplit(image, 2) if mode == "sbs" else np.vsplit(image, 2)
    d = matcher.compute(left, right).astype(np.float32) / 16
    back = matcher.compute(right, left).astype(np.float32) / 16
    xr = np.rint(xx-d).astype("int32")
    valid = (xr >= 0) & (xr < d.shape[1]) & (d > -16)
    reverse = back[yy, xr.clip(0, d.shape[1]-1)]
    valid &= (reverse > -16) & (np.abs(d + reverse) <= 0.75)
    texture = cv2.boxFilter(np.abs(cv2.Sobel(left, cv2.CV_32F, 1, 0)), -1, (5, 5))
    return left, d, valid & (texture > 12)


def heatmap(path, gray, diff, valid, frame):
    limit = 6.0
    strength = (np.abs(diff)/limit).clip(0, 1)
    neutral = np.repeat(gray[..., None], 3, axis=2).astype(np.float32)
    color = np.where((diff >= 0)[..., None], (30, 65, 255), (250, 170, 35))
    heat = np.where(valid[..., None], neutral*(1-strength[..., None])+color*strength[..., None], neutral*0.32)
    canvas = cv2.vconcat([np.hstack([neutral, heat]).astype(np.uint8),
                          np.full((46, gray.shape[1]*2, 3), 30, dtype=np.uint8)])
    cv2.putText(canvas, f"Left eye | signed disparity change (frame {frame})", (12, canvas.shape[0]-27),
                cv2.FONT_HERSHEY_SIMPLEX, 0.48, (245,245,245), 1, cv2.LINE_AA)
    cv2.putText(canvas, "Blue -6 px    Gray 0    Red +6 px    Dark: low confidence", (12, canvas.shape[0]-8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.43, (220,220,220), 1, cv2.LINE_AA)
    if not cv2.imwrite(str(path), canvas):
        raise OSError(path)


def measure(reference, candidate, output, cuts, sample_width=480, mode="sbs"):
    cfg = ServerConfig()
    stream, timestamps = probe(reference, cfg)
    stream2, timestamps2 = probe(candidate, cfg)
    if (stream["width"], stream["height"]) != (stream2["width"], stream2["height"]) or timestamps != timestamps2:
        raise ValueError("A/V timestamps or frame geometry differ")
    eye_w = stream["width"] / 2 if mode == "sbs" else stream["width"]
    eye_h = stream["height"] if mode == "sbs" else stream["height"] / 2
    scale = eye_w / sample_width
    h = round(eye_h / scale)
    yy, xx = np.indices((h, sample_width))
    matcher = cv2.StereoSGBM_create(minDisparity=-16, numDisparities=32, blockSize=5, P1=40, P2=200,
                                    uniquenessRatio=10, speckleWindowSize=32, speckleRange=2)
    rows = []
    peak = -1.0
    previous = None
    with ExitStack() as io:
        a, b = [io.enter_context(frames(p, cfg.ffmpeg_bin, sample_width, h, mode=mode)) for p in (reference, candidate)]
        for i, (raw, changed) in enumerate(zip(a, b, strict=True)):
            gray, d0, v0 = disparities(raw, matcher, xx, yy, mode=mode)
            _, d1, v1 = disparities(changed, matcher, xx, yy, mode=mode)
            valid = v0 & v1
            delta = (d1-d0)*scale
            row = {"frame": i, "coverage": float(valid.mean())}
            if valid.sum() > 100:
                row["p95_before"] = float(np.percentile(np.abs(d0[valid])*scale,95))
                row["p95_after"] = float(np.percentile(np.abs(d1[valid])*scale,95))
                score = float(np.abs(delta[valid]).mean())
                if score > peak:
                    peak, winner = score, (gray.copy(), delta.copy(), valid.copy(), i)
            if previous is not None and i not in cuts:
                last_gray, last0, last1, last_valid = previous
                flow = cv2.calcOpticalFlowFarneback(gray,last_gray,None,0.5,3,15,3,5,1.2,0)
                mx, my = (xx+flow[...,0]).astype("float32"), (yy+flow[...,1]).astype("float32")
                joint = valid & (cv2.remap(last_valid.astype("uint8"),mx,my,cv2.INTER_NEAREST)>0)
                if joint.sum() > 100:
                    for key, disp, old in [("jitter_before", d0, last0), ("jitter_after", d1, last1)]:
                        warped = cv2.remap(old,mx,my,cv2.INTER_LINEAR)
                        row[key] = float(np.mean(np.abs(warped[joint]-disp[joint]))*scale)
            rows.append(row)
            previous = gray, d0, d1, valid
    if not rows or peak < 0:
        raise ValueError("Insufficient matched texture")
    output.mkdir(parents=True, exist_ok=True)
    heatmap(output/"disparity-difference.png", *winner)
    def summarize(group):
        return {key: round(float(np.mean(values)), 4) if values else None
                for key in ("coverage","p95_before","p95_after","jitter_before","jitter_after")
                for values in [[r[key] for r in group if key in r]]}
    split = [0]+[i for i in sorted(set(cuts)) if 0<i<len(rows)]+[len(rows)]
    report = {"frames":len(rows), "heatmap_frame":winner[-1], "pixels_per_matcher_pixel":scale,
              "units":"source-eye pixels; mean of per-frame statistics on consistent textured matches",
              "all":summarize(rows), "shots":[dict(start=a,end=b-1,**summarize(rows[a:b])) for a,b in zip(split,split[1:])]}
    (output/"comfort-metrics.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cuts", type=int, nargs="*", default=[])
    parser.add_argument("--mode", choices=["sbs", "ou"], default="sbs")
    args = parser.parse_args()
    print(json.dumps(measure(args.reference, args.candidate, args.output, args.cuts, mode=args.mode),indent=2))
