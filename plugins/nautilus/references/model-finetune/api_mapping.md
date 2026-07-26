# API Mapping: PyTorch ↔ JAX/Flax (2026)

Use this table to find the equivalent module across frameworks.

| Job | PyTorch (2.4+) | JAX / Flax NNX |
|-----|---------------|----------------|
| Module base | `torch.nn.Module` | `flax.nnx.Module` (Linen still supported) |
| DDP (replicated weights) | `torch.nn.parallel.DistributedDataParallel` | `jax.Mesh` with weight replication |
| FSDP (sharded weights) | `torch.distributed.fsdp.fully_shard` (FSDP2 + DTensor) | `jax.Mesh` + `NamedSharding` + `jax.jit(in_shardings=...)` |
| Mixed precision | `torch.amp.autocast(dtype=torch.bfloat16)` (no GradScaler for bf16) | Set arrays to `jnp.bfloat16` directly |
| Optimizer | `torch.optim.AdamW(fused=True)` | `optax.adamw` |
| Gradient clipping | `torch.nn.utils.clip_grad_norm_` | `optax.clip_by_global_norm` |
| LR schedule | `torch.optim.lr_scheduler.LambdaLR` or hand-written | `optax.warmup_cosine_decay_schedule` |
| LoRA / PEFT | `huggingface peft` (recommended) or hand-written `LoRALinear` | Hand-written `LoRAEinsum` (no standard library) |
| Checkpoint (DDP / single GPU) | `safetensors.torch.save_model` | `orbax.checkpoint.PyTreeCheckpointer` |
| Checkpoint (FSDP / sharded) | `torch.distributed.checkpoint` (DCP) | `orbax.checkpoint.AsyncCheckpointer` |
| Dataloader + sharding | `torch.utils.data.DataLoader` + `DistributedSampler` | `grain` or custom + `jax.device_put(batch, sharding)` |
| Process launch | `torchrun --nproc_per_node=N script.py` | `jax.distributed.initialize()` for multi-host |
| Logging | `wandb` / `tensorboard` | `wandb` / `tensorboard` |
| Process barriers | `torch.distributed.barrier()` | `jax.experimental.multihost_utils.sync_global_devices` |

## Why these specific choices (2026)

- **DDP for `trainable < 1B`** — communication overhead < shard maintenance cost.
- **FSDP2 (not FSDP1)** — DTensor design lets per-parameter freezing work out of the box (LoRA-friendly).
- **bf16 + autocast (not fp16 + GradScaler)** — bf16 has fp32 dynamic range; GradScaler is dead code.
- **safetensors (not torch.save)** — zero-copy load, no pickle exec risk, framework-agnostic.
- **DCP (not torch.save with `state_dict()`)** — saves shards in parallel, supports reshard at load time (different world size).
- **Flax NNX (not Linen for new code)** — eager state ownership matches PyTorch mental model; Linen still works, won't be deprecated soon.
- **Orbax AsyncCheckpointer** — kicks save into background thread; ~40-97% speedup for 300M-340B models.

## Sources

- [PyTorch FSDP2 tutorial](https://docs.pytorch.org/tutorials/intermediate/FSDP_tutorial.html)
- [Distributed Checkpoint (DCP) recipe](https://docs.pytorch.org/tutorials/recipes/distributed_checkpoint_recipe.html)
- [torch.amp docs](https://docs.pytorch.org/docs/stable/amp.html)
- [Why Flax NNX](https://flax.readthedocs.io/en/latest/why.html)
- [Orbax Async Checkpointing](https://orbax.readthedocs.io/en/latest/guides/checkpoint/async_checkpointing.html)
- [HuggingFace peft](https://github.com/huggingface/peft)
