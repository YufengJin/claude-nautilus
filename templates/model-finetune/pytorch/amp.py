"""Mixed precision: bf16 (no GradScaler), fp16 (with GradScaler), or fp32 (off).

Key rule: bf16 has fp32 dynamic range -> gradients don't underflow -> NO GradScaler.
Combining bf16 + GradScaler is a common bug that causes Inf gradients.
"""
from contextlib import nullcontext

import torch


def make_amp_context(precision: str):
    """Returns (autocast_ctx, grad_scaler_or_None).

    Usage in train loop:
        autocast_ctx, scaler = make_amp_context(cfg.precision)
        with autocast_ctx:
            loss = model(batch)
        if scaler is not None:           # fp16 path
            scaler.scale(loss).backward()
            scaler.unscale_(optim)
            grad_norm = clip_grad_norm_(...)
            scaler.step(optim); scaler.update()
        else:                             # bf16 / fp32 path
            loss.backward()
            grad_norm = clip_grad_norm_(...)
            optim.step()
    """
    if precision == "bf16":
        return torch.amp.autocast("cuda", dtype=torch.bfloat16), None
    if precision == "fp16":
        return torch.amp.autocast("cuda", dtype=torch.float16), torch.amp.GradScaler("cuda")
    return nullcontext(), None
