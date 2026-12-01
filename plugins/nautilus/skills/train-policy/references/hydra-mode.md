# Hydra-driven trainers

Read this only if the policy's entry script carries an `@hydra.main` decorator, or
if the render selected the Hydra template and you need to know what changed.

## What is different

A Hydra trainer builds its dataset by resolving a `_target_:` class from the
config at run time, so there is no factory to replace:

```python
@hydra.main(config_path=..., config_name=...)
def main(cfg):
    workspace = hydra.utils.instantiate(cfg.workspace)
    workspace.run()          # inside: hydra.utils.instantiate(cfg.task.dataset)
```

The rendered script defines a `NautilusAdapterDataset` class and appends
`task.dataset._target_=<its dotted path>` to `sys.argv` before calling the
trainer's `main()`.

`render_train_script.detect_hydra_mode()` decides this by matching
`^\s*@hydra\.main\b` against the entry script, and selects
`assets/train_script_hydra.py.template`. Only the Python `render()` function takes
`hydra_mode` to force a mode; the command line has no flag for it.

The reader snippet, the mapper and the bind mount are the same as in the default
mode, so `references/mapping-rules.md` and `references/dataset-modes.md` apply
unchanged.

## The adapter's contract

- **Import path.** The target is `scripts.<stem of --out>.NautilusAdapterDataset`,
  so the stem holds no dot. The rendered script puts the policy repo root on
  `sys.path`.
- **Config key.** Only `task.dataset._target_` is overridden. No spec field names
  another key, and the policy spec schema rejects unknown keys under `training`.
- **Validation.** `get_validation_dataset` returns the adapter itself, so
  validation reads the training data. The receipt's Caveats say so, and no metric
  from it is reported as held-out.
