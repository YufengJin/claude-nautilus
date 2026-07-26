"""One-line switch between three finetune modes.

After running setup_finetune_mode(), build_optimizer() in optim.py will only
allocate state for parameters with requires_grad=True.
"""
import torch.nn as nn


def apply_freeze(model: nn.Module, frozen_patterns: tuple[str, ...]) -> tuple[int, int]:
    """Set requires_grad=False for any param whose name contains any pattern.

    Returns (frozen_count, trainable_count) in numel.
    """
    frozen, trainable = 0, 0
    for name, p in model.named_parameters():
        if any(pat in name for pat in frozen_patterns):
            p.requires_grad = False
            frozen += p.numel()
        else:
            p.requires_grad = True
            trainable += p.numel()
    return frozen, trainable


def setup_finetune_mode(model: nn.Module, cfg) -> tuple[int, int]:
    """Configure model based on cfg.finetune_mode.

    Modes:
    - "full": all params trainable
    - "freeze_backbone": freeze params matching cfg.freeze_patterns
    - "lora": inject LoRA, freeze everything except lora_A / lora_B

    Returns (frozen, trainable) numel.
    Call BEFORE wrapping with DDP/FSDP — the wrapper takes a snapshot.
    """
    if cfg.finetune_mode == "full":
        for p in model.parameters():
            p.requires_grad = True
        n = sum(p.numel() for p in model.parameters())
        return 0, n

    if cfg.finetune_mode == "freeze_backbone":
        return apply_freeze(model, cfg.freeze_patterns)

    if cfg.finetune_mode == "lora":
        # Local import to avoid loading torch unnecessarily
        from .lora import inject_lora
        inject_lora(model, cfg.lora_target_modules, cfg.lora_rank, cfg.lora_alpha)
        # inject_lora freezes the wrapped Linears; freeze everything else too
        for name, p in model.named_parameters():
            if "lora_" not in name:
                p.requires_grad = False
        f = sum(p.numel() for p in model.parameters() if not p.requires_grad)
        t = sum(p.numel() for p in model.parameters() if p.requires_grad)
        return f, t

    raise ValueError(f"Unknown finetune_mode: {cfg.finetune_mode}")
