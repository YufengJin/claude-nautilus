"""End-to-end smoke test: LoRA-finetune a small MLP on synthetic data.

Run:
    python -m train_lib_jax.demo_mlp_lora

Trains 200 steps. Verifies: NNX init under jit, LoRAEinsum, freeze filter for
non-lora params, train_step, orbax async save.
"""
import flax.nnx as nnx
import jax.numpy as jnp
import numpy as np

from .config_jax import JaxTrainCfg
from .lora_jax import LoRAConfig, LoRAEinsum
from .train_jax import train


class MLP(nnx.Module):
    """Two-layer MLP with LoRA on both layers."""

    def __init__(self, *, rngs: nnx.Rngs):
        lora = LoRAConfig(rank=4, alpha=8.0)
        self.fc1 = LoRAEinsum((128, 256), lora=lora, rngs=rngs)
        self.fc2 = LoRAEinsum((256, 10), lora=lora, rngs=rngs)

    def __call__(self, x):
        h = nnx.relu(self.fc1("BD,DH->BH", x))
        return self.fc2("BH,HC->BC", h)


def loss_fn(model, rng, batch):
    logits = model(batch["x"])
    return jnp.mean((logits - batch["y"]) ** 2)


def data_iter():
    while True:
        yield {
            "x": jnp.asarray(np.random.randn(32, 128).astype("float32")),
            "y": jnp.asarray(np.random.randn(32, 10).astype("float32")),
        }


if __name__ == "__main__":
    cfg = JaxTrainCfg(
        exp_name="mlp_lora_demo",
        batch_size=32,
        num_train_steps=200,
        log_interval=20,
        save_interval=100,
        finetune_mode="lora",
        fsdp_devices=1,
        wandb_enabled=False,
    )
    train(lambda rngs: MLP(rngs=rngs), data_iter(), cfg, loss_fn)
