"""Checkpoint: safetensors (DDP/single GPU) and DCP (FSDP2).

Two formats because they have different requirements:
- safetensors: single rank0 saves a full state dict. Simple. Cannot reshard.
- DCP: every rank writes its own shard. Complex but supports world_size change.

Each save is written to <ckpt_root>/tmp_<step>/ and renamed to <ckpt_root>/<step>/:
    safetensors    model.safetensors, optimizer.pt, metadata.pt {"step": N, "ts": ...}
    DCP            .metadata and each rank's *.distcp shards
"""
import shutil
import time
from pathlib import Path

import safetensors.torch
import torch
import torch.distributed as dist

from .distributed import is_main


# ============= safetensors path (DDP / single GPU) =============

def save_ckpt_safetensors(ckpt_root: Path, step: int, model, optim,
                          extra: dict | None = None):
    """Save a full checkpoint atomically. Call only on rank 0."""
    final = ckpt_root / f"{step}"
    tmp = ckpt_root / f"tmp_{step}"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True, exist_ok=True)

    base = model.module if hasattr(model, "module") else model
    safetensors.torch.save_model(base, tmp / "model.safetensors")
    torch.save(optim.state_dict(), tmp / "optimizer.pt")
    torch.save({"step": step, "ts": time.time(), **(extra or {})}, tmp / "metadata.pt")

    if final.exists():
        shutil.rmtree(final)
    tmp.rename(final)    # POSIX rename is atomic


def load_ckpt_safetensors(ckpt_root: Path, model, optim, device) -> int:
    """Load latest checkpoint by max step. Returns the loaded step count."""
    steps = [int(d.name) for d in ckpt_root.iterdir()
             if d.is_dir() and d.name.isdigit() and not d.name.startswith("tmp_")]
    if not steps:
        raise FileNotFoundError(f"No checkpoints in {ckpt_root}")
    latest = max(steps)
    ck = ckpt_root / f"{latest}"

    base = model.module if hasattr(model, "module") else model
    safetensors.torch.load_model(base, ck / "model.safetensors", device=str(device))
    optim.load_state_dict(torch.load(ck / "optimizer.pt", map_location=device,
                                     weights_only=False))
    return torch.load(ck / "metadata.pt", weights_only=False)["step"]


# ============= DCP path (FSDP2) =============

def save_ckpt_dcp(ckpt_root: Path, step: int, model, optim):
    """DCP save: every rank writes its shard in parallel, then rank 0 renames."""
    import torch.distributed.checkpoint as dcp
    from torch.distributed.checkpoint.state_dict import get_state_dict

    final = ckpt_root / f"{step}"
    tmp = ckpt_root / f"tmp_{step}"
    if is_main() and tmp.exists():
        shutil.rmtree(tmp)
    if dist.is_initialized():
        dist.barrier()

    msd, osd = get_state_dict(model, optim)
    dcp.save({"model": msd, "optim": osd, "step": step}, checkpoint_id=str(tmp))

    if is_main():
        if final.exists():
            shutil.rmtree(final)
        tmp.rename(final)
    if dist.is_initialized():
        dist.barrier()


def load_ckpt_dcp(ckpt_root: Path, model, optim) -> int:
    """DCP load: model and optim must exist (with right shapes); DCP fills them."""
    import torch.distributed.checkpoint as dcp
    from torch.distributed.checkpoint.state_dict import get_state_dict, set_state_dict

    steps = [int(d.name) for d in ckpt_root.iterdir()
             if d.is_dir() and d.name.isdigit()]
    if not steps:
        raise FileNotFoundError(f"No checkpoints in {ckpt_root}")
    latest = max(steps)

    msd, osd = get_state_dict(model, optim)
    state = {"model": msd, "optim": osd}
    dcp.load(state, checkpoint_id=str(ckpt_root / f"{latest}"))
    # Write the loaded state back into the model/optim objects
    set_state_dict(model, optim,
                   model_state_dict=state["model"],
                   optim_state_dict=state["optim"])
    return latest
