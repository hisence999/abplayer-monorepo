
"""Pack a composed float RGB tensor into the raw planar format used by NVENC."""
from __future__ import annotations

from pathlib import Path
import logging
import subprocess

import torch


class Yuv420Packer:
    @classmethod
    def matching_ffmpeg(cls, ffmpeg: str) -> Yuv420Packer | None:
        """Use the installed scaler's rounding and chroma siting as the reference."""
        try:
            packer = cls()
            w, h = 126, 96
            gen = torch.Generator(device="cpu").manual_seed(1907)
            sample = torch.randint(256, (h, w, 3), dtype=torch.uint8, generator=gen)
            reference = subprocess.run(
                [ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
                 "-i", "pipe:0", "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"],
                input=sample.numpy().tobytes(), capture_output=True, timeout=15, check=True,
            ).stdout
            rgb = sample.to("cuda:0").permute(2, 0, 1).unsqueeze(0).float().div_(255)
            if packer(rgb).cpu().numpy().tobytes() != reference:
                raise ValueError("Installed FFmpeg uses a different chroma filter")
            return packer
        except (AttributeError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            logging.getLogger(__name__).warning("Using FFmpeg RGB conversion: %s", exc)
            return None

    def __init__(self):
        source = Path(__file__).with_suffix(".cu").read_text(encoding="utf-8")
        self.convert = torch.cuda._compile_kernel(source, "convert_rows")
        self.subsample = torch.cuda._compile_kernel(source, "subsample_rows")

    def __call__(self, rgb: torch.Tensor) -> torch.Tensor:
        b, channels, h, w = rgb.shape
        if channels != 3 or (h | w) & 1 or rgb.dtype != torch.float32 or not rgb.is_cuda:
            raise ValueError("Expected CUDA float32 BCHW RGB with even dimensions")
        chroma = torch.empty((b, h, w // 2, 2), device=rgb.device, dtype=torch.int16)
        out = torch.empty((b, h * w * 3 // 2), device=rgb.device, dtype=torch.uint8)
        blocks = (w // 2 + 127) // 128
        self.convert(grid=(blocks, h, b), block=(128, 1, 1),
                     args=[rgb, out, chroma, w, h, *rgb.stride()])
        self.subsample(grid=(blocks, h // 2, b), block=(128, 1, 1),
                       args=[chroma, out, w, h])
        return out
