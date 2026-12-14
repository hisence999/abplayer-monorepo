
"""Lower-memory evaluation of mlbw_l2's 16-token, two-head FP32 math attention."""
from __future__ import annotations

from functools import partial
from pathlib import Path

import torch


class WindowAttention:
    def __init__(self, model):
        from nunif.modules.attention import MHA

        layers = [module for module in model.modules() if isinstance(module, MHA)]
        if not layers or any(m.num_heads != 2 or m.num_kv_heads != 2 or m.qkv_dim != 32 or m.gate is not None
                             for m in layers):
            raise ValueError("Unsupported mlbw attention layout")
        source = Path(__file__).with_suffix(".cu").read_text(encoding="utf-8")
        self.kernel = torch.cuda._compile_kernel(source, "window_attention")
        self.check_math_backend()
        self.logical_batch = 0
        for layer in layers:
            layer.forward = partial(self.forward, layer, layer.forward)

    def attend(self, qkv, bias):
        windows = len(qkv)
        out = torch.empty((windows, 16, 64), dtype=torch.float16, device=qkv.device)
        self.kernel(grid=(windows * 2, 1, 1), block=(512, 1, 1), args=[qkv, bias.contiguous(), out])
        return out

    def check_math_backend(self):
        from torch.nn.attention import SDPBackend, sdpa_kernel
        from torch.nn.functional import scaled_dot_product_attention

        gen = torch.Generator(device="cuda:0").manual_seed(97)
        qkv = torch.randn((1024, 16, 192), device="cuda:0", dtype=torch.float16, generator=gen)
        bias = torch.randn((16, 16), device=qkv.device, dtype=qkv.dtype, generator=gen)
        q, k, v = (t.unflatten(-1, (2, 32)).transpose(1, 2) for t in qkv.chunk(3, dim=-1))
        with sdpa_kernel([SDPBackend.MATH]):
            expected = scaled_dot_product_attention(q, k, v, attn_mask=bias)
        if not torch.equal(self.attend(qkv, bias), expected.transpose(1, 2).flatten(-2)):
            raise ValueError("The installed PyTorch math backend uses a different reduction order")

    def forward(self, layer, original, x, attn_mask=None, **kwargs):
        if self.logical_batch * len(x) <= 65535:
            return original(x, attn_mask=attn_mask, **kwargs)
        return layer.head_proj(self.attend(layer.qkv_proj(x), attn_mask))
