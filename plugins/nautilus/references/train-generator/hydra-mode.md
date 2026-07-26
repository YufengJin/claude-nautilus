# Hydra mode — Hydra-driven trainers

Some policy repos (notably **diffusion_policy**) use Hydra config + workspace pattern:

```python
# diffusion_policy/train.py
@hydra.main(config_path=..., config_name=...)
def main(cfg: OmegaConf):
    workspace = hydra.utils.instantiate(cfg.workspace)
    workspace.run()
```

Inside `BaseWorkspace.run()`:

```python
dataset = hydra.utils.instantiate(cfg.task.dataset)
```

There is **no single Python function** for `/nautilus:train` to monkey-patch. The "factory" is whatever class `_target_:` in the YAML names.

## How `/nautilus:train` detects + handles Hydra

`agents/train-generator.md` Phase 1.0 inspects `policy.training.entry_script`:

```bash
docker exec <container> grep -E '^@hydra\.main' /workspace/<repo>/<entry_script>
```

If the decorator is present → switch to **Hydra mode**:

- Use `templates/train-generator/train_script_hydra.py.template` instead of `train_benchmark.py.template`
- Render an adapter `NautilusAdapterDataset` class (lives in the rendered script)
- Set `policy.training.adapter_target` field: dotted path of the adapter class so it can be loaded via `hydra.utils.instantiate`
- The rendered `main()` invokes the trainer's `@hydra.main` entry with `task.dataset._target_=<adapter_target>` appended to sys.argv

## What stays the same

- The **reader snippet** (`robomimic_hdf5` / `lerobot_hf` / `custom_hdf5`) is inlined identically — Hydra mode only changes the outer dispatch, not how the dataset is read
- The **mapper** (`map_to_p_batch`) is inlined identically
- bind-mount semantics unchanged: `host_root` → `mount_point`

## What's different from default mode

| Aspect | Default mode | Hydra mode |
|--------|--------------|-----------|
| Outer template | `train_benchmark.py.template` | `train_script_hydra.py.template` |
| Dataloader injection | Monkey-patch `policy.training.dataloader_factory` symbol on the trainer module | Override `cfg.task.dataset._target_` to point at adapter class |
| Adapter wrapper | `make_dataloader` wrapper function | `NautilusAdapterDataset` class with `get_normalizer` + `get_validation_dataset` shim |
| Trainer invocation | Direct `trainer_mod.main()` | `trainer_mod.main()` after appending Hydra overrides to sys.argv |

## Caveats specific to Hydra mode

- **The adapter class name must be importable** via `hydra.utils.instantiate(_target_=...)`. The render writes a unique top-level class (`NautilusAdapterDataset`) inside the rendered file; the `_target_` is then `scripts.<rendered_filename_stem>.NautilusAdapterDataset`. Make sure `<policy_repo_root>/scripts/` is on `sys.path` before Hydra resolves the target — the rendered script does this with `sys.path.insert(0, str(P_REPO_ROOT))` at top, and Hydra's instantiate will find it via the `scripts.<stem>.NautilusAdapterDataset` dotted path.
- **The trainer's config schema may name a different key for the dataset target**. We assume `cfg.task.dataset._target_` (DP convention). If the trainer uses something else (e.g. `cfg.dataset._target_` directly, or `cfg.workspace.dataset._target_`), the user must override `policy.training.hydra_dataset_target_path` in the policy spec — currently a known limitation.
- **Workspace.run() may construct extra dataloaders** (validation, test). The adapter's `get_validation_dataset` returns `self` so the validation loop reuses the same data; this is acceptable for a smoke run but will fool real evaluation metrics. Document this in the receipt.

## When NOT to use Hydra mode

- Trainer entry has no `@hydra.main` decorator → use default mode
- Hydra entry exists but trainer doesn't call `instantiate(cfg.task.dataset)` → manual review needed; cannot auto-render

## Detection regex

```python
import re
HYDRA_PATTERN = re.compile(r"^\s*@hydra\.main\b", re.MULTILINE)
```

A grep-style check against the entry script's contents (read via `docker exec ... cat`). Phase 1.0 uses this to decide which template to render.
