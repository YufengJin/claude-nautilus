"""TrainCfg: one frozen dataclass to rule all hyperparameters.

All other modules in this trainer read from a TrainCfg instance — no globals.
"""
import dataclasses
from pathlib import Path
from typing import Literal


@dataclasses.dataclass(frozen=True)
class AdamWCfg:
    lr: float = 1e-4
    b1: float = 0.9
    b2: float = 0.95
    eps: float = 1e-8
    weight_decay: float = 1e-4
    clip_grad_norm: float = 1.0
    fused: bool = True   # PyTorch 2.0+, big speedup on A100/H100/4090


@dataclasses.dataclass(frozen=True)
class LRCfg:
    warmup_steps: int = 500
    peak_lr: float = 1e-4
    decay_steps: int = 20_000
    end_lr: float = 1e-6


@dataclasses.dataclass(frozen=True)
class TrainCfg:
    exp_name: str
    project: str = "my_project"
    out_dir: Path = Path("checkpoints")

    # Training core
    batch_size: int = 32
    num_train_steps: int = 20_000
    seed: int = 42
    log_interval: int = 50
    save_interval: int = 2_000

    # Finetune mode — one of three
    pretrained_path: str | None = None
    finetune_mode: Literal["full", "freeze_backbone", "lora"] = "full"
    freeze_patterns: tuple[str, ...] = ()
    lora_target_modules: tuple[str, ...] = ("q_proj", "v_proj")
    lora_rank: int = 8
    lora_alpha: float = 16.0

    # Distributed + memory
    distributed: Literal["none", "ddp", "fsdp2"] = "ddp"
    precision: Literal["fp32", "bf16", "fp16"] = "bf16"
    gradient_checkpointing: bool = True

    # Sub-configs
    optimizer: AdamWCfg = dataclasses.field(default_factory=AdamWCfg)
    lr_schedule: LRCfg = dataclasses.field(default_factory=LRCfg)

    # Misc
    wandb_enabled: bool = True
    resume: bool = False
    overwrite: bool = False

    @property
    def ckpt_dir(self) -> Path:
        return self.out_dir / self.exp_name
