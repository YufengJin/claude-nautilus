"""Main train loop. Wires together config + distributed + amp + optim + freeze + checkpoint.

User provides 3 hooks:
- build_model: () -> nn.Module, called after seeding, so the seed fixes the initial weights
- train_loader: iterable yielding batches
- loss_fn: (model, batch) -> scalar tensor

Everything else is automatic. Checkpoint format chosen automatically (safetensors
for ddp/none, DCP for fsdp2).
"""
import dataclasses
import time

import torch
import torch.distributed as dist

from .amp import make_amp_context
from .checkpoint import (
    load_ckpt_dcp, load_ckpt_safetensors, save_ckpt_dcp, save_ckpt_safetensors,
)
from .config import TrainCfg
from .distributed import (
    cleanup_distributed, is_main, main_first, setup_distributed, wrap_ddp, wrap_fsdp2,
)
from .freeze import setup_finetune_mode
from .optim import build_optimizer, make_lr_fn, set_lr


def _to_device(batch, device):
    """Recursively move batch to device. Handles tensor / dict / list / tuple."""
    if isinstance(batch, torch.Tensor):
        return batch.to(device, non_blocking=True)
    if isinstance(batch, dict):
        return {k: _to_device(v, device) for k, v in batch.items()}
    if isinstance(batch, (list, tuple)):
        return type(batch)(_to_device(x, device) for x in batch)
    return batch


def train(build_model, train_loader, cfg: TrainCfg, loss_fn):
    """Run training. Blocks until done. Cleans up DDP automatically."""
    use_dist, local_rank, device, world_size = setup_distributed(cfg.distributed)
    torch.manual_seed(cfg.seed)  # the same initial weights on every rank and every run
    model = build_model()
    torch.manual_seed(cfg.seed + local_rank)

    with main_first():
        cfg.ckpt_dir.mkdir(parents=True, exist_ok=True)

    # === Model setup: do all of this BEFORE DDP/FSDP wrap ===
    model = model.to(device)
    if cfg.pretrained_path:
        import safetensors.torch
        safetensors.torch.load_model(model, f"{cfg.pretrained_path}/model.safetensors")

    frozen, trainable = setup_finetune_mode(model, cfg)
    if is_main():
        print(f"[finetune={cfg.finetune_mode}] frozen={frozen/1e6:.1f}M, trainable={trainable/1e6:.1f}M")

    if cfg.gradient_checkpointing and hasattr(model, "gradient_checkpointing_enable"):
        model.gradient_checkpointing_enable()

    # === Distributed wrap (after all model modifications) ===
    use_fsdp2 = cfg.distributed == "fsdp2" and use_dist
    if cfg.distributed == "ddp" and use_dist:
        model = wrap_ddp(model, device, world_size)
    elif use_fsdp2:
        model = wrap_fsdp2(
            model, mp_dtype=torch.float32 if cfg.precision == "fp32" else torch.bfloat16
        )

    # === Optim + LR + AMP ===
    # When FSDP2 is on, MixedPrecisionPolicy handles dtype. Disable autocast.
    optim = build_optimizer(model, dataclasses.replace(cfg.optimizer, lr=cfg.lr_schedule.peak_lr))
    lr_at = make_lr_fn(cfg.lr_schedule)
    autocast_ctx, scaler = make_amp_context(
        "fp32" if use_fsdp2 else cfg.precision
    )

    # === Resume ===
    step = 0
    if cfg.resume:
        if cfg.distributed == "fsdp2":
            step = load_ckpt_dcp(cfg.ckpt_dir, model, optim)
        else:
            step = load_ckpt_safetensors(cfg.ckpt_dir, model, optim, device)
        if is_main():
            print(f"[resume] continuing from step {step}")

    # === Wandb (rank 0 only) ===
    if is_main() and cfg.wandb_enabled:
        import wandb
        wandb.init(
            project=cfg.project, name=cfg.exp_name,
            config=dataclasses.asdict(cfg),
            resume="allow" if cfg.resume else None,
        )

    model.train()
    window = []
    t0 = time.time()

    while step < cfg.num_train_steps:
        for batch in train_loader:
            if step >= cfg.num_train_steps:
                break
            batch = _to_device(batch, device)
            set_lr(optim, lr_at(step))

            with autocast_ctx:
                loss = loss_fn(model, batch)

            if scaler is not None:    # fp16 path
                scaler.scale(loss).backward()
                scaler.unscale_(optim)
                gn = torch.nn.utils.clip_grad_norm_(
                    model.parameters(), cfg.optimizer.clip_grad_norm
                )
                scaler.step(optim)
                scaler.update()
            else:                       # bf16 / fp32 / FSDP2 path
                loss.backward()
                gn = torch.nn.utils.clip_grad_norm_(
                    model.parameters(), cfg.optimizer.clip_grad_norm
                )
                optim.step()
            if use_fsdp2:
                gn = gn.full_tensor()    # collective, so on every rank

            optim.zero_grad(set_to_none=True)

            # === Logging ===
            if is_main():
                window.append({
                    "loss": loss.item(),
                    "lr": optim.param_groups[0]["lr"],
                    "grad_norm": float(gn),
                })
                if step % cfg.log_interval == 0 and window:
                    avg = {k: sum(w[k] for w in window)/len(window) for k in window[0]}
                    print(f"step={step} " + " ".join(f"{k}={v:.4g}" for k, v in avg.items()))
                    if cfg.wandb_enabled:
                        import wandb
                        wandb.log(avg, step=step)
                    window = []

            step += 1
            if step % cfg.save_interval == 0 or step == cfg.num_train_steps:
                if is_main() or cfg.distributed == "fsdp2":
                    save_fn = save_ckpt_dcp if cfg.distributed == "fsdp2" else save_ckpt_safetensors
                    save_fn(cfg.ckpt_dir, step, model, optim)

    cleanup_distributed()
