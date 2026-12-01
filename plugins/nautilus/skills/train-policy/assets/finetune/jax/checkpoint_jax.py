"""Orbax checkpoint with async save."""
from pathlib import Path

import jax
import jax.numpy as jnp
import orbax.checkpoint as ocp


def make_checkpoint_manager(ckpt_dir: Path, max_to_keep: int = 3) -> ocp.CheckpointManager:
    options = ocp.CheckpointManagerOptions(
        max_to_keep=max_to_keep,
        save_interval_steps=1,
        enable_async_checkpointing=True,
    )
    return ocp.CheckpointManager(
        directory=str(ckpt_dir.resolve()),    # orbax takes an absolute path
        options=options,
        item_handlers={"state": ocp.PyTreeCheckpointHandler(use_ocdbt=True)},
    )


def _is_key(x) -> bool:
    return jnp.issubdtype(x.dtype, jax.dtypes.prng_key)


def _raw(state):
    """Replace typed PRNG keys (dropout streams) by their data, which orbax can write."""
    return jax.tree.map(lambda x: jax.random.key_data(x) if _is_key(x) else x, state)


def save_state(mgr: ocp.CheckpointManager, step: int, params, opt_state):
    mgr.save(
        step,
        args=ocp.args.Composite(
            state=ocp.args.PyTreeSave(_raw({"params": params, "opt_state": opt_state}))
        ),
    )


def load_latest_state(mgr: ocp.CheckpointManager, state):
    """state: the freshly initialized {"params", "opt_state"}, as save_state takes them.

    Each leaf is restored onto the sharding it has there. Returns
    (restored state, completed steps), or (None, 0) without a checkpoint.
    """
    step = mgr.latest_step()
    if step is None:
        return None, 0
    target = jax.tree.map(
        lambda x: jax.ShapeDtypeStruct(x.shape, x.dtype, sharding=x.sharding), _raw(state)
    )
    restored = mgr.restore(
        step,
        args=ocp.args.Composite(state=ocp.args.PyTreeRestore(
            target, restore_args=ocp.checkpoint_utils.construct_restore_args(target),
        )),
    )["state"]
    return jax.tree.map(
        lambda old, new: jax.random.wrap_key_data(new, impl=jax.random.key_impl(old))
        if _is_key(old) else new,
        state, restored,
    ), step
