"""FSDP via jax.Mesh: shard arrays > min_size_mb along the largest divisible axis.

Concept:
- mesh has 2 axes: BATCH (data parallel), FSDP (parameter sharding)
- batches are sharded along DATA_AXIS = (BATCH, FSDP)
- params bigger than 4MB are sharded along the largest divisible axis
- small params (bias, scale, embeddings) are replicated
"""
import jax
import numpy as np
from jax.sharding import Mesh, NamedSharding, PartitionSpec as P

BATCH_AXIS, FSDP_AXIS = "batch", "fsdp"
DATA_AXIS = (BATCH_AXIS, FSDP_AXIS)


def make_mesh(num_fsdp_devices: int) -> Mesh:
    """num_fsdp_devices=1 -> pure data parallel.
    num_fsdp_devices=N -> shard params across N devices, replicate over remaining."""
    n = jax.device_count()
    if n % num_fsdp_devices != 0:
        raise ValueError(f"{n} devices not divisible by {num_fsdp_devices}")
    return Mesh(np.asarray(jax.devices()).reshape(n // num_fsdp_devices, num_fsdp_devices),
                (BATCH_AXIS, FSDP_AXIS))


def fsdp_sharding(pytree, mesh: Mesh, min_size_mb: int = 4):
    """Apply FSDP-style sharding to a pytree of ShapeDtypeStruct."""
    min_bytes = min_size_mb * 2**20

    def _shard(kp, arr):
        # No FSDP requested -> replicate all
        if mesh.shape[FSDP_AXIS] == 1:
            return NamedSharding(mesh, P())
        # Scalars and small arrays -> replicate
        if not hasattr(arr, "shape") or len(arr.shape) < 2:
            return NamedSharding(mesh, P())
        sz = np.prod(arr.shape) * np.dtype(arr.dtype).itemsize
        if sz < min_bytes:
            return NamedSharding(mesh, P())
        # Find largest axis divisible by FSDP dim
        for i in np.argsort(arr.shape)[::-1]:
            if arr.shape[i] % mesh.shape[FSDP_AXIS] == 0:
                spec = [None] * len(arr.shape)
                spec[i] = FSDP_AXIS
                return NamedSharding(mesh, P(*spec))
        return NamedSharding(mesh, P())

    return jax.tree_util.tree_map_with_path(_shard, pytree)


def data_sharding(mesh: Mesh) -> NamedSharding:
    """Sharding for input batches."""
    return NamedSharding(mesh, P(DATA_AXIS))
