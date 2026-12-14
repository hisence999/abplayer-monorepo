
"""Shot-local, optional disparity control for normalized inverse depth."""
from __future__ import annotations

import torch
import torch.nn.functional as F


class ShotConvergence:
    def __init__(self, convergence: float, fps: float):
        self.convergence = convergence
        self.dt = 1.0 / max(1.0, fps)
        self.reset()

    def reset(self) -> None:
        self.gain = self.plane = self.luma = self.depth = None

    def apply(self, rgb: torch.Tensor, depth: torch.Tensor) -> torch.Tensor:
        # Each input is already paired with its delayed, normalized VDA depth.
        small = F.adaptive_avg_pool2d(depth.float(), (24, 40))
        center = small[:, :, 5:19, 9:31].flatten(1).sort(dim=1).values
        median = center[:, center.shape[1] // 2]
        occupancy = ((center - 0.55) / 0.30).clamp(0, 1).mean(1)
        luma = F.adaptive_avg_pool2d(rgb, (24, 40)).mean(1, keepdim=True)
        outputs = []
        for i in range(len(depth)):
            current = depth[i:i+1]
            tone = luma[i:i+1]
            motion = torch.zeros_like(tone) if self.luma is None else (tone - self.luma).abs()
            # Strong motion and a near subject both reduce the disparity budget.
            movement = (motion.mean() / 0.075).clamp(0, 1)
            gain = (1.12 - 0.46 * occupancy[i] - 0.32 * movement).clamp(0.52, 1.12)
            plane = (self.convergence + 0.34 * (median[i] - self.convergence)).clamp(0, 1)
            if self.gain is not None:
                gain = self.gain + (gain - self.gain).clamp(-0.70*self.dt, 0.40*self.dt)
                plane = self.plane + (plane - self.plane).clamp(-0.22*self.dt, 0.22*self.dt)
                # Bound the correction at fine depth edges. Motion or an occlusion
                # suppresses the previous sample before it can trail a moving edge.
                edge = F.pad((current[..., 1:] - current[..., :-1]).abs(), (1, 0))
                edge = torch.maximum(edge, F.pad((current[..., 1:, :] - current[..., :-1, :]).abs(), (0, 0, 1, 0)))
                still = F.interpolate((1 - motion / 0.045).clamp(0, 1), size=current.shape[-2:],
                                      mode="bilinear", align_corners=False)
                delta = self.depth - current
                confidence = (1 - delta.abs() / 0.10).clamp(0, 1)
                current = current + delta * (edge / 0.08).clamp(0, 1) * still * confidence * 0.26
            outputs.append((self.convergence + gain * (current - plane)).clamp(0, 1))
            self.gain, self.plane, self.luma, self.depth = gain, plane, tone, current
        return torch.cat(outputs)
