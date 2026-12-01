"""Main JAX/NNX train loop. Wires config + sharding + optim + train_step + checkpoint.

User provides 3 hooks:
- model_factory: (rngs: nnx.Rngs) -> nnx.Module
- data_iter: generator yielding dict[str, jnp.ndarray]
- loss_fn: (model, rng, batch) -> scalar
"""
import dataclasses
from pathlib import Path

import jax
import jax.numpy as jnp
import flax.nnx as nnx

from .checkpoint_jax import (
    load_latest_state, make_checkpoint_manager, save_state,
)
from .config_jax import JaxTrainCfg
from .freeze_jax import make_freeze_filter
from .optim_jax import build_optimizer
from .sharding_jax import data_sharding, fsdp_sharding, make_mesh
from .train_step_jax import make_train_step


def train(model_factory, data_iter, cfg: JaxTrainCfg, loss_fn):
    """Run JAX/NNX training. data_iter is a generator (must yield indefinitely)."""
    Path(cfg.out_dir, cfg.exp_name).mkdir(parents=True, exist_ok=True)

    rng = jax.random.key(cfg.seed)
    rng, init_rng = jax.random.split(rng)

    mesh = make_mesh(cfg.fsdp_devices)
    d_sharding = data_sharding(mesh)

    # === Init model under jit with state_sharding ===
    def init_fn(r):
        return model_factory(rngs=nnx.Rngs(r))

    abstract_model = nnx.eval_shape(init_fn, init_rng)
    graphdef, abstract_params = nnx.split(abstract_model)
    state_sharding = fsdp_sharding(abstract_params, mesh)

    init_jit = jax.jit(lambda r: nnx.state(init_fn(r)), out_shardings=state_sharding)
    params = init_jit(init_rng)

    # === Optimizer + freeze filter ===
    freeze_filter = make_freeze_filter(
        [cfg.freeze_regex] if cfg.freeze_regex else [],
        lora_active=(cfg.finetune_mode == "lora"),
    )
    tx = build_optimizer(cfg.optimizer, cfg.lr_schedule)
    trainable = params.filter(nnx.All(nnx.Param, nnx.Not(freeze_filter)))
    opt_sharding = fsdp_sharding(jax.eval_shape(tx.init, trainable), mesh)
    opt_state = jax.jit(tx.init, out_shardings=opt_sharding)(trainable)

    # === Resume ===
    ckpt_mgr = make_checkpoint_manager(Path(cfg.out_dir) / cfg.exp_name)
    start_step = 0
    if cfg.resume:
        restored, start_step = load_latest_state(
            ckpt_mgr, {"params": params, "opt_state": opt_state}
        )
        if restored is not None:
            params, opt_state = restored["params"], restored["opt_state"]

    train_step = make_train_step(loss_fn, freeze_filter)

    if cfg.wandb_enabled:
        import wandb
        wandb.init(project=cfg.project, name=cfg.exp_name,
                   config=dataclasses.asdict(cfg))

    rng, train_rng = jax.random.split(rng)
    for step in range(start_step, cfg.num_train_steps):
        batch = next(data_iter)
        batch = jax.device_put(batch, d_sharding)
        step_rng = jax.random.fold_in(train_rng, step)    # a resumed run continues the stream

        params, opt_state, info = train_step(
            step_rng, graphdef, params, opt_state, tx, batch
        )

        if step % cfg.log_interval == 0:
            info_h = jax.device_get(info)
            print(f"step={step} loss={info_h['loss']:.4f} grad_norm={info_h['grad_norm']:.2f}")
            if cfg.wandb_enabled:
                import wandb
                wandb.log(info_h, step=step)

        done = step + 1
        if done % cfg.save_interval == 0 or done == cfg.num_train_steps:
            save_state(ckpt_mgr, done, params, opt_state)

    ckpt_mgr.wait_until_finished()
