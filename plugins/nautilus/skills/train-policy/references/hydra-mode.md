# Hydra-driven trainers

Read this only if the policy's entry script carries an `@hydra.main` decorator, or
if the render selected the Hydra template and you need to know what changed.

## Why they are different

A Hydra trainer has no dataloader factory to monkey-patch. Diffusion Policy is the
canonical shape:

```python
@hydra.main(config_path=..., config_name=...)
def main(cfg):
    workspace = hydra.utils.instantiate(cfg.workspace)
    workspace.run()          # inside: hydra.utils.instantiate(cfg.task.dataset)
```

The "factory" is whatever class `_target_:` names in the YAML, resolved at run
time. So instead of replacing a symbol, the rendered script defines a
`NautilusAdapterDataset` class and overrides `cfg.task.dataset._target_` to point
at it, by appending the override to `sys.argv` before calling the trainer's
`main()`.

`render_train_script.detect_hydra_mode()` decides this by matching
`^\s*@hydra\.main\b` against the entry script, and selects
`templates/train-generator/train_script_hydra.py.template`. Force it either way
with the `hydra_mode` argument if the detection is wrong.

## What is identical

The reader snippet and the `map_to_p_batch` mapper are inlined exactly as in the
default mode, and the bind-mount semantics do not change. Only the outer dispatch
differs, so everything in `references/mapping-rules.md` and
`references/dataset-modes.md` still applies unchanged.

## Three things that go wrong

**The adapter must be importable by its dotted path.** The render emits
`scripts.<rendered stem>.NautilusAdapterDataset` and the rendered file inserts the
policy repo root at the front of `sys.path`, so Hydra's `instantiate` can resolve
it. If the repo's own `scripts/` is not a package or is shadowed on `sys.path`,
this is where it fails, with a Hydra instantiation error naming the target.

**The config key may not be `cfg.task.dataset._target_`.** That is Diffusion
Policy's convention. A trainer that instantiates `cfg.dataset` or
`cfg.workspace.dataset` directly will ignore the override and quietly train on its
own data — a passing smoke, wrong results. Confirm by reading the trainer's
workspace class before trusting the run. There is no spec field for an alternative
key path today; say so rather than inventing one, because the policy spec schema
rejects unknown keys under `training`.

**`workspace.run()` often builds more than one loader.** The adapter's
`get_validation_dataset` returns itself, so validation reuses the training data.
That is fine for an eight-step smoke and wrong for any reported metric. Put it in
the receipt's Caveats section.

## When not to use it

If the entry script has no `@hydra.main`, use the default mode. If it has one but
never calls `instantiate` on a dataset config, neither mode applies: report that
the trainer needs a manual seam and stop, rather than rendering something that
runs and trains on the wrong data.
