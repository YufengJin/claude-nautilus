"""JaxTrainCfg: frozen dataclass mirroring PyTorch TrainCfg."""
import dataclasses
from typing import Literal


@dataclasses.dataclass(frozen=True)
class JaxAdamWCfg:
    b1: float = 0.9
    b2: float = 0.95
    eps: float = 1e-8
    # CRITICAL: optax.adamw with weight_decay=0 can OOM. Use a tiny non-zero value.
    weight_decay: float = 1e-10
    clip_grad_norm: float = 1.0


@dataclasses.dataclass(frozen=True)
class JaxLRCfg:
    warmup_steps: int = 500
    peak_lr: float = 1e-4
    decay_steps: int = 20_000
    end_lr: float = 1e-6


@dataclasses.dataclass(frozen=True)
class JaxTrainCfg:
    exp_name: str
    out_dir: str = "checkpoints"
    project: str = "my_project"

    # Training core
    batch_size: int = 32
    num_train_steps: int = 20_000
    seed: int = 42
    log_interval: int = 50
    save_interval: int = 2_000

    # Finetune
    pretrained_path: str | None = None
    finetune_mode: Literal["full", "lora"] = "full"
    lora_rank: int = 8
    lora_alpha: float = 16.0
    freeze_regex: str = ""    # empty = train all (besides any lora-frozen base)

    # Sharding
    fsdp_devices: int = 1     # =1 -> pure data parallel; >1 -> FSDP across that many

    # Sub-configs
    optimizer: JaxAdamWCfg = dataclasses.field(default_factory=JaxAdamWCfg)
    lr_schedule: JaxLRCfg = dataclasses.field(default_factory=JaxLRCfg)

    # Misc
    wandb_enabled: bool = True
    resume: bool = False
