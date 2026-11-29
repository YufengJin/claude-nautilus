"""Optimizer (AdamW) + LR schedule (cosine warmup).

Key correctness:
- Pass ONLY trainable params to AdamW: optimizer state for frozen params wastes memory.
- Cosine warmup formula matches optax.warmup_cosine_decay_schedule numerically.
"""
import math

import torch


def build_optimizer(model: torch.nn.Module, cfg) -> torch.optim.Optimizer:
    """Filter to requires_grad=True before passing to AdamW."""
    params = [p for p in model.parameters() if p.requires_grad]
    return torch.optim.AdamW(
        params,
        lr=cfg.peak_lr,
        betas=(cfg.b1, cfg.b2),
        eps=cfg.eps,
        weight_decay=cfg.weight_decay,
        fused=cfg.fused,
    )


def make_lr_fn(cfg):
    """Returns step -> lr.

    - Warmup: linear from peak_lr/(warmup_steps+1) to peak_lr over warmup_steps
    - Decay:  cosine from peak_lr to end_lr over (decay_steps - warmup_steps)
    - After decay_steps: stays at end_lr

    Numerically aligned with optax.warmup_cosine_decay_schedule.
    """
    def lr_at(step: int) -> float:
        if step < cfg.warmup_steps:
            init = cfg.peak_lr / (cfg.warmup_steps + 1)
            return init + (cfg.peak_lr - init) * step / cfg.warmup_steps
        progress = min(1.0, (step - cfg.warmup_steps) / max(1, cfg.decay_steps - cfg.warmup_steps))
        cos = 0.5 * (1 + math.cos(math.pi * progress))
        return cfg.end_lr + (cfg.peak_lr - cfg.end_lr) * cos
    return lr_at


def set_lr(optim: torch.optim.Optimizer, lr: float) -> None:
    for pg in optim.param_groups:
        pg["lr"] = lr
