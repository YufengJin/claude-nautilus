# JAX / Flax NNX Finetune Templates

Drop these 8 files into your project's `train_lib_jax/` directory. They form a
complete trainer using Flax NNX (recommended for new code in 2026; Linen still works).

## Files (in import order)

| File | What it provides |
|------|------------------|
| `config_jax.py` | `JaxTrainCfg` dataclass — frozen hyperparameters |
| `sharding_jax.py` | `make_mesh()`, `fsdp_sharding()`, `data_sharding()` |
| `optim_jax.py` | `build_optimizer()` — optax AdamW + warmup_cosine_decay |
| `lora_jax.py` | `LoRAEinsum` NNX module, drop-in for any `jnp.einsum(eqn, x, w)` |
| `freeze_jax.py` | NNX filter that excludes lora params from freeze pattern |
| `train_step_jax.py` | `make_train_step()` — jit-compiled, supports DiffState |
| `checkpoint_jax.py` | Orbax AsyncCheckpointer wrapper |
| `train_jax.py` | Main `train(model_factory, data_iter, cfg, loss_fn)` |

## Minimum dependencies

```
jax[cuda12]>=0.4.30
flax>=0.10
optax>=0.2
orbax-checkpoint>=0.6
wandb           # optional
```

## Launch

Single host, multi-GPU is automatic — JAX picks up all visible GPUs.

```bash
python script.py
```

For multi-host:
```python
import jax
jax.distributed.initialize()    # at top of script.py
```

## Wiring your code

```python
import flax.nnx as nnx
import jax.numpy as jnp
from train_lib_jax.config_jax import JaxTrainCfg
from train_lib_jax.train_jax import train

# 1. Model factory: takes rngs, returns nnx.Module
def build_model(rngs):
    return MyModel(rngs=rngs)

# 2. Data iter: yields dict[str, jnp.ndarray]
def data_iter():
    while True:
        yield {"x": ..., "y": ...}

# 3. Loss fn: (model, rng, batch) -> scalar
def loss_fn(model, rng, batch):
    pred = model(batch["x"])
    return jnp.mean((pred - batch["y"]) ** 2)

cfg = JaxTrainCfg(exp_name="run1", num_train_steps=10_000, fsdp_devices=4, ...)
train(build_model, data_iter(), cfg, loss_fn)
```
