"""NNX freeze filter: returns a callable that decides if a (path, value) is frozen.

Usage:
    freeze_filter = make_freeze_filter([r".*backbone.*"], lora_active=True)
    trainable_filter = nnx.All(nnx.Param, nnx.Not(freeze_filter))
    diff_state = nnx.DiffState(0, trainable_filter)
    loss, grads = nnx.value_and_grad(loss_fn, argnums=diff_state)(...)
"""
import re

import flax.nnx as nnx


class _PathRegex:
    """nnx.Filter implementation: True if path string matches regex."""

    def __init__(self, pattern: str):
        self.r = re.compile(pattern)

    def __call__(self, path, value) -> bool:
        return bool(self.r.search("/".join(map(str, path))))


def make_freeze_filter(regex_patterns: list[str], lora_active: bool = False):
    """Return an nnx.Filter that's True for params we want to freeze.

    - If neither patterns nor lora -> nothing frozen (returns nnx.Nothing)
    - lora_active=True excludes lora_a/lora_b/etc params from freeze (so they train)
    """
    if not regex_patterns and not lora_active:
        return nnx.Nothing

    filters = [_PathRegex(p) for p in regex_patterns]
    if lora_active:
        # "frozen = matches pattern AND is not a lora param"
        filters.append(nnx.Not(_PathRegex(r".*lora.*")))

    return nnx.All(*filters) if len(filters) > 1 else filters[0]
