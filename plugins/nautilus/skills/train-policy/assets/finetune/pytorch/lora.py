"""LoRA: drop-in replacement for nn.Linear that freezes original weight and trains
two small matrices A (rank x in) and B (out x rank). y = W*x + (alpha/r) * B*A*x

Why init B=0: at step 0, the LoRA residual is exactly 0, so the model behaves
identically to the pretrained model. Training only nudges it from there.

For production, prefer huggingface peft. This is the "from scratch" reference
so you can debug and understand what peft does internally.
"""
import math

import torch
import torch.nn as nn


class LoRALinear(nn.Module):
    """Wraps nn.Linear. Freezes base weight; trains lora_A, lora_B."""

    def __init__(self, base: nn.Linear, rank: int = 8, alpha: float = 16.0,
                 rslora: bool = False, dropout: float = 0.0):
        super().__init__()
        self.base = base
        for p in self.base.parameters():
            p.requires_grad = False     # Freeze original weight + bias

        self.rank = rank
        self.alpha = alpha
        # rsLoRA: scaling = alpha/sqrt(r) for numerical stability with large r
        self.scaling = alpha / (math.sqrt(rank) if rslora else rank)

        device = base.weight.device
        self.lora_A = nn.Parameter(torch.empty(rank, base.in_features, device=device))
        self.lora_B = nn.Parameter(torch.zeros(base.out_features, rank, device=device))   # B=0 at init
        nn.init.kaiming_uniform_(self.lora_A, a=math.sqrt(5))

        self.dropout = nn.Dropout(dropout) if dropout > 0 else nn.Identity()

    def forward(self, x):
        return self.base(x) + (self.dropout(x) @ self.lora_A.T @ self.lora_B.T) * self.scaling

    @torch.no_grad()
    def merge(self):
        """Merge LoRA into base weight. Use before inference for zero overhead."""
        self.base.weight.add_(self.lora_B @ self.lora_A * self.scaling)
        self.lora_A.zero_(); self.lora_B.zero_()


def inject_lora(
    model: nn.Module,
    target_modules: tuple[str, ...],
    rank: int = 8,
    alpha: float = 16.0,
) -> nn.Module:
    """Replace all nn.Linear children with LoRALinear if their attribute name matches.

    Example: target_modules=("q_proj", "v_proj") will replace every attention's
    q/v projection but leave the rest alone.
    """
    for parent in list(model.modules()):
        for child_name, child in list(parent.named_children()):
            if child_name in target_modules and isinstance(child, nn.Linear):
                setattr(parent, child_name, LoRALinear(child, rank=rank, alpha=alpha))
    return model
