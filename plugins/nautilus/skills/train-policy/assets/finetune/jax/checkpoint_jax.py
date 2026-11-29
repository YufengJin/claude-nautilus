"""Orbax checkpoint with async save (40-97% speedup for large models)."""
from pathlib import Path

import orbax.checkpoint as ocp


def make_checkpoint_manager(ckpt_dir: Path, max_to_keep: int = 3) -> ocp.CheckpointManager:
    options = ocp.CheckpointManagerOptions(
        max_to_keep=max_to_keep,
        save_interval_steps=1,
        enable_async_checkpointing=True,
    )
    return ocp.CheckpointManager(
        directory=str(ckpt_dir),
        options=options,
        item_handlers={"state": ocp.PyTreeCheckpointHandler(use_ocdbt=True)},
    )


def save_state(mgr: ocp.CheckpointManager, step: int, params, opt_state):
    mgr.save(
        step,
        args=ocp.args.Composite(
            state=ocp.args.PyTreeSave({"params": params, "opt_state": opt_state})
        ),
    )


def load_latest_state(mgr: ocp.CheckpointManager, abstract_state):
    """abstract_state: ShapeDtypeStruct pytree describing expected structure.

    Build it via:
        abstract_state = jax.eval_shape(init_fn, init_rng)
    """
    if mgr.latest_step() is None:
        return None, 0
    restored = mgr.restore(
        mgr.latest_step(),
        args=ocp.args.Composite(state=ocp.args.PyTreeRestore(abstract_state)),
    )
    return restored["state"], mgr.latest_step()
