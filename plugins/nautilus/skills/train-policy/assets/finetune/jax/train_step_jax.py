"""jit-compiled train step using nnx.value_and_grad with DiffState.

DiffState lets us compute gradients only for trainable params, while keeping
frozen params intact in the model.
"""
import functools

import jax
import optax
from flax import nnx


def make_train_step(loss_fn, freeze_filter):
    """Build the jit-compiled step function.

    loss_fn signature: (model, rng, batch) -> scalar
    """

    @functools.partial(jax.jit, static_argnames="tx")
    def train_step(rng, model_def, params, opt_state, tx, batch):
        model = nnx.merge(model_def, params)
        # Train/eval mode is not set here; loss_fn sets it.

        diff_state = nnx.DiffState(
            0, nnx.All(nnx.Param, nnx.Not(freeze_filter))
        )
        loss, grads = nnx.value_and_grad(loss_fn, argnums=diff_state)(
            model, rng, batch
        )

        trainable = params.filter(nnx.All(nnx.Param, nnx.Not(freeze_filter)))
        updates, new_opt_state = tx.update(grads, opt_state, trainable)
        new_trainable = optax.apply_updates(trainable, updates)

        nnx.update(model, new_trainable)
        new_params = nnx.state(model)
        return new_params, new_opt_state, {
            "loss": loss,
            "grad_norm": optax.global_norm(grads),
        }

    return train_step
