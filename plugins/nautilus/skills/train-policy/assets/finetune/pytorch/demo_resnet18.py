"""End-to-end smoke test: finetune part of torchvision ResNet18 on synthetic data.

Run:
    python -m train_lib.demo_resnet18

For DDP:
    torchrun --standalone --nproc_per_node=2 -m train_lib.demo_resnet18

This trains 200 steps and saves checkpoints. Verifies that the modules wire together (no LoRA).
"""
import torch
import torch.nn as nn
from torch.utils.data import DataLoader, TensorDataset
import torch.distributed as dist
from torch.utils.data.distributed import DistributedSampler
from torchvision import models

from .config import TrainCfg
from .distributed import setup_distributed
from .train import train


def build_model() -> nn.Module:
    """ImageNet-pretrained ResNet18 with new 10-class head."""
    m = models.resnet18(weights=models.ResNet18_Weights.DEFAULT)
    m.fc = nn.Linear(m.fc.in_features, 10)   # new head — trainable in any mode
    return m


def make_loader(batch_size: int) -> DataLoader:
    """Synthetic data: 1024 random 64x64 RGB images, 10 classes."""
    x = torch.randn(1024, 3, 64, 64)
    y = torch.randint(0, 10, (1024,))
    ds = TensorDataset(x, y)
    sampler = DistributedSampler(ds) if dist.is_initialized() else None
    return DataLoader(ds, batch_size=batch_size, sampler=sampler,
                      shuffle=(sampler is None), drop_last=True)


def loss_fn(model, batch):
    img, lbl = batch
    return nn.functional.cross_entropy(model(img), lbl)


if __name__ == "__main__":
    cfg = TrainCfg(
        exp_name="resnet18_freeze_demo",
        batch_size=32,
        num_train_steps=200,
        log_interval=20,
        save_interval=100,
        finetune_mode="freeze_backbone",
        freeze_patterns=("layer1", "layer2", "layer3"),   # train conv1, bn1, layer4 + fc
        distributed="ddp",      # auto-falls back to single GPU if WORLD_SIZE=1
        precision="bf16",
        wandb_enabled=False,
    )
    setup_distributed(cfg.distributed)    # before make_loader, which shards by rank
    model = build_model()
    train(model, make_loader(cfg.batch_size), cfg, loss_fn)
