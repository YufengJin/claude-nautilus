"""Single GPU / DDP / FSDP2 setup — three modes through one API.

Key correctness:
- find_unused_parameters=True is mandatory for DDP+LoRA / DDP+freeze
- FSDP2 uses fully_shard (PyTorch 2.4+, DTensor-based) — NOT FSDP1's FullyShardedDataParallel
- main_first context lets rank0 run setup (mkdir, download) while others wait
"""
import os
from contextlib import contextmanager

import torch
import torch.distributed as dist


def setup_distributed(mode: str):
    """Init process group and pick device. Works for none/ddp/fsdp2."""
    world_size = int(os.environ.get("WORLD_SIZE", "1"))
    use_dist = (mode != "none") and (world_size > 1)
    if use_dist and not dist.is_initialized():
        backend = "nccl" if torch.cuda.is_available() else "gloo"
        dist.init_process_group(backend=backend, init_method="env://")
    local_rank = int(os.environ.get("LOCAL_RANK", "0"))
    device = torch.device(f"cuda:{local_rank}" if torch.cuda.is_available() else "cpu")
    if torch.cuda.is_available():
        torch.cuda.set_device(device)
    return use_dist, local_rank, device, world_size


def cleanup_distributed():
    if dist.is_initialized():
        dist.barrier()
        dist.destroy_process_group()


def is_main() -> bool:
    return (not dist.is_initialized()) or dist.get_rank() == 0


def unwrap(model):
    """Get underlying model from DDP/FSDP wrapper."""
    if isinstance(model, torch.nn.parallel.DistributedDataParallel):
        return model.module
    return model


def wrap_ddp(model, device, world_size):
    """DDP wrap. find_unused_parameters=True is REQUIRED for LoRA/freeze."""
    return torch.nn.parallel.DistributedDataParallel(
        model,
        device_ids=[device.index] if device.type == "cuda" else None,
        find_unused_parameters=True,    # mandatory for LoRA/freeze
        gradient_as_bucket_view=True,    # memory-friendly
        static_graph=False,              # incompatible with gradient_checkpointing
    )


def wrap_fsdp2(model, mp_dtype=torch.bfloat16):
    """FSDP2 wrap (PyTorch 2.4+). Uses fully_shard + DTensor + MixedPrecisionPolicy.

    Pattern: shard each layer in nn.ModuleList individually, then root.
    Adjust to your model's structure if it has differently-named container modules.
    """
    from torch.distributed.fsdp import fully_shard, MixedPrecisionPolicy

    mp_policy = MixedPrecisionPolicy(
        param_dtype=mp_dtype,
        reduce_dtype=torch.float32,    # gradient reduce in fp32 for numerical stability
    )
    for module in model.modules():
        if isinstance(module, torch.nn.ModuleList):
            for layer in module:
                fully_shard(layer, mp_policy=mp_policy)
    fully_shard(model, mp_policy=mp_policy)
    return model


@contextmanager
def main_first():
    """Let rank0 run setup (mkdir / download) first; others wait at barrier."""
    if dist.is_initialized() and not is_main():
        dist.barrier()
    yield
    if dist.is_initialized() and is_main():
        dist.barrier()
