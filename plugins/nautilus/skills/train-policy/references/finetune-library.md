# The finetune library

Read this before starting Path B: its steps, the sizing table, the modules and
import names, what `train()` does with the config, and the criteria only B has.

## Steps

**B1. Decide, then say so.** Ask in one round: framework (PyTorch or JAX/Flax
NNX), mode (full / freeze-backbone / LoRA), dataset size, trainable parameter
count. If the user does not know, use the sizing table. State the choice and
why before writing a file.

**B2. Copy the library.** All eight modules from
`assets/finetune/pytorch/` into `<repo>/train_lib/`, or from
`assets/finetune/jax/` into `<repo>/train_lib_jax/`; `diff` each against its source.

**B3. Write one thin entry script**, `<repo>/scripts/finetune.py`, that only wires
model, data, `loss_fn` and config into `train()`: no loop, config class or
checkpoint writer of its own. Map `--max-steps` and `--output-dir` onto the
config, so the smoke runner works unchanged.

Then smoke the script with `--framework` matching B1.

## Sizing

Pick from the trainable parameter count and the amount of downstream data, and
tell the user which cells you landed in and why.

| Trainable params | Strategy |
|---|---|
| < 1 B | DDP; in JAX, a replicated mesh |
| 1–7 B | DDP with gradient checkpointing, or FSDP2 |
| > 7 B | FSDP2, or a JAX mesh with `fsdp_sharding` |

| Downstream samples | Mode |
|---|---|
| < 10 k | LoRA |
| 10 k – 100 k | freeze the backbone, train head and adapters |
| > 100 k | full finetune, if memory allows |

Two overrides. **With LoRA, use DDP at any size.** And a backbone already good for
the domain argues for freeze or LoRA regardless of data volume; a real domain
shift argues for full finetune or a larger LoRA rank.

## Modules

Eight modules per framework, copied verbatim. The `demo_*.py` beside them is a
runnable example, worth reading once and not copied. Floors: `torch>=2.4`,
`safetensors>=0.4`; or `jax[cuda12]>=0.4.30`, `flax>=0.10`, `optax>=0.2`,
`orbax-checkpoint>=0.6`; `wandb` optional (`wandb_enabled`, on by default).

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

## Wiring

Both frameworks take a *model factory*, called after seeding, so `seed` fixes the
initial weights. PyTorch:

```python
from train_lib.config import TrainCfg
from train_lib.train  import train

def build_model(): ...            # -> nn.Module
def loss_fn(model, batch):        # -> scalar tensor
    ...
train(build_model, loader, cfg, loss_fn)
```

JAX/Flax NNX's factory takes `rngs`, its data is an iterator that never ends, and
the loss takes an rng:

```python
from train_lib_jax.config_jax import JaxTrainCfg
from train_lib_jax.train_jax  import train

def build_model(rngs): ...        # -> nnx.Module
def data_iter():      ...         # yields dict[str, jnp.ndarray]
def loss_fn(model, rng, batch):   # -> scalar
    ...
train(build_model, data_iter(), cfg, loss_fn)
```

Checkpoints go to `<out_dir>/<exp_name>/<step>/`, where `<step>` counts completed
steps; `num_train_steps` sets the step count. `batch_size` is not applied: the loader or iterator decides it.

**PyTorch.** The factory returns a model that is neither wrapped nor frozen. `train()` runs the
mandatory order itself: `to(device)`, load `<pretrained_path>/model.safetensors`
if set, `setup_finetune_mode`, then the DDP or FSDP2 wrap when `WORLD_SIZE` > 1.
`finetune_mode` is `"full"`, `"freeze_backbone"` with `freeze_patterns`
(substrings of parameter names), or `"lora"` with `lora_target_modules` (exact
attribute names of `nn.Linear` children) and `lora_rank` / `lora_alpha`.
`gradient_checkpointing` applies only if the model has
`gradient_checkpointing_enable()`. It saves every `save_interval` steps and at the
last one: safetensors for DDP or one GPU, DCP for `distributed="fsdp2"`, both
written to `tmp_<step>/` then renamed. Neither format loads as the other.
`train()` does not shard the loader: in a distributed run, call
`setup_distributed(cfg.distributed)` before building one with a `DistributedSampler`.
Launch with `torchrun --standalone --nproc_per_node=N script.py`; across nodes, use
`--nnodes`, `--node_rank`, `--master_addr` and `--master_port` instead of
`--standalone`.

**JAX.** `finetune_mode` is `"full"` or `"lora"`, and `freeze_regex` matches
parameter paths. Under `"lora"` the LoRA parameters always train, and an empty
`freeze_regex` freezes all others; otherwise only what it matches. The model
factory builds the `LoRAEinsum` layers and loads any pretrained weights: `train()`
reads none of `lora_rank`, `lora_alpha` and `pretrained_path`. It saves every
`save_interval` steps and at the last one. `fsdp_devices > 1` shards parameters of
at least two dims and 4 MB that have an axis divisible by it. It uses the visible
GPUs by itself and needs `jax.distributed.initialize()` only across hosts.

## Acceptance on Path B only

These add to *Acceptance* in `SKILL.md`. For a distributed run, check every rank of a
distributed launch.

- **Start.** Before step 0 the base weights equal the pretrained checkpoint's.
- **Trainable set.** Names as intended, count as sized in B1, optimizer state for
  exactly these, *unreached* ones aside. Frozen tensors are unchanged after the smoke.
- **Content**, if the repo has no data pipeline. The reference is what its own
  inference code feeds the model and reads from it; what that does not show is
  unchecked.
- **Ranks** get different samples.
- **Mode.** Layers that differ between train and eval are in train mode.
- **Sharding.** Under FSDP2 or `fsdp_devices > 1`, the placement of each parameter
  the strategy shards is one shard per device, not a full copy.
- **Checkpoints.** Each is an `<exp_name>/<step>/` directory holding model and
  optimizer state; kill a run mid-save and no partial one passes for complete.
