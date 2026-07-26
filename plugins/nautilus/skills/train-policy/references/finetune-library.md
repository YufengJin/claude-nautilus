# The finetune library

Read this before writing an entry script on Path B. It carries the sizing table,
the module inventory, the exact import names, and the memory levers.

The library under `templates/model-finetune/` is a working trainer, not a sketch:
optimiser, LR schedule, mixed precision, LoRA injection, freezing, distributed
wrapping and checkpointing. Copy it and wire into it. Writing a `for step in
range(...)` loop, a `TrainConfig` of your own, or a `torch.save(state_dict)` is
the signal that something went wrong upstream in this file.

## Sizing

Pick from the trainable parameter count and the amount of downstream data, and
tell the user which cells you landed in and why.

| Trainable params | Strategy |
|---|---|
| < 1 B | DDP; in JAX, a replicated mesh |
| 1–7 B | DDP with gradient checkpointing, or FSDP2 |
| > 7 B | FSDP2, or a JAX mesh with `fsdp_sharding` — DDP replicates everything and will OOM |

| Downstream samples | Mode |
|---|---|
| < 10 k | LoRA — avoids overfitting and shrinks optimiser state |
| 10 k – 100 k | freeze the backbone, train head and adapters |
| > 100 k | full finetune, if memory allows |

Two overrides on the first table. **With LoRA, prefer DDP at any size**: FSDP2
shards the tiny `lora_A`/`lora_B` tensors badly and errors on DTensor
incompatibility. And a backbone that is already good for the domain (CLIP,
PaliGemma, Llama on ordinary text) argues for freeze or LoRA regardless of data
volume; a real domain shift — medical, robotics — argues for full finetune or a
larger LoRA rank.

## Modules

Eight modules per framework, copied verbatim. The `README.md` and `demo_*.py`
beside them are documentation; a demo is worth reading once and is not copied.

| PyTorch → `<repo>/train_lib/` | JAX/Flax NNX → `<repo>/train_lib_jax/` |
|---|---|
| `config.py` — `TrainCfg`, `AdamWCfg`, `LRCfg` | `config_jax.py` — `JaxTrainCfg`, `JaxAdamWCfg`, `JaxLRCfg` |
| `distributed.py` — `setup_distributed`, `is_main`, `wrap_ddp`, `wrap_fsdp2` | `sharding_jax.py` — `make_mesh`, `fsdp_sharding`, `data_sharding` |
| `amp.py` — `make_amp_context` | (dtypes are set on the arrays) |
| `optim.py` — `build_optimizer`, `make_lr_fn` | `optim_jax.py` — `build_optimizer`, `build_lr_schedule` |
| `lora.py` — `LoRALinear`, `inject_lora` | `lora_jax.py` — `LoRAEinsum`, `LoRAConfig` |
| `freeze.py` — `setup_finetune_mode`, `apply_freeze` | `freeze_jax.py` — `make_freeze_filter` |
| `checkpoint.py` — `save_ckpt_safetensors`, `load_ckpt_safetensors`, `save_ckpt_dcp`, `load_ckpt_dcp` | `checkpoint_jax.py` — `make_checkpoint_manager`, `save_state`, `load_latest_state` |
| `train.py` — `train` | `train_step_jax.py` — `make_train_step`; `train_jax.py` — `train` |

Import them by those names. `OptimizerCfg`, `LRScheduleCfg` and `LossCfg` do not
exist anywhere in the library and are the most common thing to invent.

## Wiring

The two frameworks have different entry-point shapes. PyTorch:

```python
from train_lib.config import TrainCfg
from train_lib.train  import train

def loss_fn(model, batch):        # -> scalar tensor
    ...
train(model, loader, cfg, loss_fn)
```

JAX/Flax NNX takes a *model factory* and an iterator, and the loss takes an rng:

```python
from train_lib_jax.config_jax import JaxTrainCfg
from train_lib_jax.train_jax  import train

def build_model(rngs): ...        # -> nnx.Module
def data_iter():      ...         # yields dict[str, jnp.ndarray]
def loss_fn(model, rng, batch):   # -> scalar
    ...
train(build_model, data_iter(), cfg, loss_fn)
```

Order is mandatory on the PyTorch side: `model.to(device)` → load pretrained
weights → `setup_finetune_mode(model, cfg)` → `wrap_ddp` / `wrap_fsdp2`. DDP wraps
a snapshot, so anything done after the wrap reaches rank 0 only.

Set `finetune_mode` to `"full"`, `"freeze_backbone"` or `"lora"`, with
`freeze_patterns` or `lora_target_modules` / `lora_rank` alongside it. Launch under
`torchrun --standalone --nproc_per_node=N script.py`; JAX picks up visible GPUs by
itself and needs `jax.distributed.initialize()` only across hosts.

## Memory, in order of payoff

| Lever | How | Saves | Cost |
|---|---|---|---|
| bf16 weights | `model.to(torch.bfloat16)`, or bf16 arrays | ~50 % of weight memory | needs Ampere or newer |
| freeze the backbone | `setup_finetune_mode` | ~90 % of optimiser state | backbone stops adapting |
| LoRA | `inject_lora` | ~99 % of optimiser state | too small a rank underfits |
| gradient checkpointing | `gradient_checkpointing=True` | ~70 % of activations | ~30 % slower |
| optimiser over trainable only | pass the filtered parameter list | the largest silent win | none |
| `zero_grad(set_to_none=True)` | on the optimiser | ~50 % of gradient buffers | none |
| `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` | env var | fragmentation OOMs | none |

Concrete scale, from π₀ on a 24 GB card: full finetune needs ~27 GB of optimiser
state and does not fit; freezing PaliGemma brings it to ~4.6 GB; adding LoRA takes
it under 1 GB.

## PyTorch ↔ JAX

| Job | PyTorch | JAX / Flax NNX |
|---|---|---|
| module base | `torch.nn.Module` | `flax.nnx.Module` |
| replicated data parallel | `DistributedDataParallel` | mesh with replicated weights |
| sharded weights | `fully_shard` (FSDP2, DTensor) | `NamedSharding` + `jit(in_shardings=...)` |
| mixed precision | `autocast(dtype=bfloat16)`, no GradScaler | bf16 arrays directly |
| optimiser | `AdamW(fused=True)` | `optax.adamw` |
| gradient clipping | `clip_grad_norm_` | `optax.clip_by_global_norm` |
| LR schedule | `LambdaLR` or hand-written | `optax.warmup_cosine_decay_schedule` |
| checkpoint, replicated | `safetensors.torch.save_model` | `orbax` `PyTreeCheckpointer` |
| checkpoint, sharded | `torch.distributed.checkpoint` (DCP) | `orbax` `AsyncCheckpointer` |
| barrier | `torch.distributed.barrier()` | `sync_global_devices` |

Why those and not the alternatives: bf16 carries fp32's exponent range, so
`GradScaler` is dead weight and actively harmful; safetensors loads zero-copy with
no pickle execution; DCP reshards at load time, so the world size may change
between runs; FSDP2's per-parameter DTensor design is what makes freezing work
without special cases.

The library is distilled from openpi (π₀ / π₀.₅). When a choice here looks
arbitrary, that repo is where the original lives —
`src/openpi/training/optimizer.py` for the schedule and the AdamW settings,
`src/openpi/models/lora.py` for the einsum LoRA, `scripts/train_pytorch.py` for
the DDP setup and the checkpoint triple.
