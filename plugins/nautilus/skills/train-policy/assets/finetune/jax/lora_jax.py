"""LoRA Einsum (Flax NNX): drop-in for any jnp.einsum(eqn, x, w) call.

Auto-rewrites the einsum equation to insert a rank dimension. Works for any
matrix shape that the original einsum handles.

Math: y = einsum(eqn, x, w) + scaling * einsum(eqn, x, A @ B), w of shape (..., m, n)
where A: (..., m, rank), B: (..., rank, n); scaling is alpha/r, or alpha/sqrt(r) for rsLoRA.
"""
import dataclasses
import math
import re

import jax.numpy as jnp
from flax import nnx


@dataclasses.dataclass(frozen=True)
class LoRAConfig:
    rank: int
    alpha: float = 16.0
    rslora: bool = False

    @property
    def scaling(self) -> float:
        return self.alpha / (math.sqrt(self.rank) if self.rslora else self.rank)


class LoRAEinsum(nnx.Module):
    """NNX module replacing a free Einsum call with a LoRA-augmented one."""

    def __init__(self, shape: tuple[int, ...], lora: LoRAConfig | None,
                 *, rngs: nnx.Rngs,
                 init_fn=nnx.initializers.lecun_normal()):
        self.shape = shape
        self.w = nnx.Param(init_fn(rngs.params(), shape))
        if lora is not None:
            shape_a = list(shape); shape_a[-1] = lora.rank
            shape_b = list(shape); shape_b[-2] = lora.rank
            self.lora_a = nnx.Param(
                nnx.initializers.normal(0.01)(rngs.params(), tuple(shape_a))
            )
            self.lora_b = nnx.Param(jnp.zeros(tuple(shape_b)))    # B=0 at init
        self.lora = lora

    def __call__(self, eqn: str, x):
        out = jnp.einsum(eqn, x, self.w.value.astype(x.dtype))
        if self.lora is not None:
            res = jnp.einsum(self._make_eqn(eqn), x,
                             self.lora_a.value.astype(x.dtype),
                             self.lora_b.value.astype(x.dtype))
            out = out + res * self.lora.scaling
        return out

    @staticmethod
    def _make_eqn(eqn: str) -> str:
        """Rewrite 'lhs,rhs->out' as 'lhs,rhs_a,rhs_b->out' with rank-label 'L'."""
        m = re.match(r"(.*),(.*)->(.*)", eqn.replace(" ", ""))
        if not m:
            raise ValueError(f"Unsupported einsum: {eqn}")
        lhs, rhs, out = m.groups()
        if "L" in eqn:
            raise ValueError("Reserved label 'L' is already in equation.")
        a_lab, b_lab = rhs[-2], rhs[-1]    # last two dims = LoRA target axes
        return f"{lhs},{rhs.replace(b_lab, 'L')},{rhs.replace(a_lab, 'L')}->{out}"
