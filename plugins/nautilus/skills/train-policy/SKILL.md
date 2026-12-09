---
name: train-policy
description: >-
  Trains or finetunes a robot-learning policy on data it has no loader for: a
  benchmark's demonstrations, a LeRobot dataset on HuggingFace, or local HDF5. Use
  when a policy must be fitted to new data, when a repo has a working forward pass
  and loss but no training loop, when a finetune needs LoRA, a frozen backbone,
  DDP or FSDP2, or when the user says "train X on Y", "finetune this", "add a
  training script", or asks why training OOMs or goes NaN.
---

# Train a policy on a dataset

`scripts/` and `assets/` are this skill's; `lib/` and `mcp/` are the plugin's, two
levels up. Shell variables do not persist across steps.

## Choose the path

- **Path A** keeps the repo's own trainer: its arguments, loop, loss, schedules and
  checkpoint format. If it cannot read the dataset, a generated script replaces only
  the dataloader, at run time, and never edits the policy's source.
- **Path B** trains the repo's forward pass and loss with the library in `assets/`.
  If the repo lacks either, report it and stop.

Take A if these three hold, else B unless 3 says stop. Before any other file, write
the path and, for each fact, the source line or command output that settles it to
`<repo>/.nautilus/train-path.md`. Data that A cannot read or map is no reason for B:
see A2 and A4 in `references/path-a.md`.

1. The repo's trainer, run with arguments you name, does what is asked (LoRA,
   freeze, DDP, FSDP2): a script, or its trainer module's `main()` or `train()`.
2. An option of its own stops it after n steps (under `@hydra.main`,
   `training.max_steps`).
3. It reads this dataset itself. Or one module-level function supplies every loader's
   data, and its callers can take a `DataLoader` of dict batches (JAX: a map-style
   dataset of dicts) in its place.
   Under `@hydra.main`, instead: `task.dataset` instantiates every loader's dataset;
   if only that fails, report the missing seam and stop.

## Rules

- **Report what the run produced and nothing else** — no loss, step count or
  checkpoint path you did not read out of its output. A reported failure is a
  result; a described success is not.
- When a check fails, follow the failure rule in `nautilus-router`.
- Start only when `dockerize-repo` has finished with the repo, as *Routing* in
  `nautilus-router` defines it.
- Use only containers this session started; never commit an install made in one,
  and the receipt names each.
- **Never install the benchmark package in the policy container, and never fetch a
  dataset yourself**: print its download command for the user. On every route you
  bind-mount the data from the host into each container you start; *the mount* is
  where the container sees it: the dataset spec's `mount_point`, or else the path
  the trainer's arguments give it.
- **Never edit a rendered script**; a re-render overwrites it. Change a spec or
  `loader.options` instead.
- Apply *The source pin* in `nautilus-router` to the benchmark that supplied the
  data, and record its outcome. Never re-clone a repo.

## Path A

If the trainer reads this dataset itself, check A1's image only and give it the mount in
its arguments; the smoke's entry script is the trainer. Otherwise read
`references/path-a.md`: steps A1–A5.

## Path B

Read `references/finetune-library.md`: steps B1–B3, the library and B's own criteria.

## The smoke contract

```
python3 lib/train-generator/run_smoke.py --container <c> --max-steps 8 \
  --framework pytorch|jax --entry-script <path inside the container> \
  --log-dir <host dir> [--step-flag=<option>] [--output-flag=<option>] \
  [--probe <path inside the container>] [-- <arguments>]
```

On A, the flags name the trainer's own step-limit and output options, a flag ending in
`=` taking its value in the same word (`--step-flag=training.max_steps=`), and its
arguments follow `--`; the entry script is the trainer or the rendered script, which
passes them on.

All four must hold: exit 0; inside the timeout; a line on stdout or stderr
matching `loss` then a number; a file matching `CKPT_PATTERNS` (`run_smoke.py`)
under the output dir, newer than the run's start. Otherwise it prints a stage and
exits 2. `references/smoke-stages.md` says what each asserts and what the rendered
script passes on. Before a re-run, no earlier trainer is alive in `<c>`.

A passing smoke licenses "the pipeline runs", never "the policy trains": it
checks nothing about the data, convergence, NaN, or reloading a checkpoint.

## Acceptance

Evidence comes from the accepted smoke run: its logs in `--log-dir`, or a probe given
as its `--probe`. A probe only records: in its own process, it runs the entry script
it is passed, unedited, as `__main__` with the arguments that follow. It prints
nothing and writes nothing under the output dir, so the smoke judges the trainer
alone. What that run cannot show comes from another that the receipt names.

Each criterion is met, unmet, unchecked or not applicable; only met is a pass.

- **Origin.** For every loader the trainer builds, validation and later epochs
  included, capture a batch where the trainer consumes it (B: as passed to
  `loss_fn`). With conversions undone and padding aside, each sample's actions and
  states equal, up to float rounding, one record's in the files at the mount, and
  its images show that record's frames. On A with a replaced loader, the batch comes
  from `_MappedDataset` (Hydra: `NautilusAdapterDataset`).
- **Content.** That batch and one from the policy's native pipeline share
  keys, dtypes, value ranges and channel order. Each image, viewed, is the
  intended camera in the native orientation. Each state and action column is the
  native quantity; sliced or zero-padded columns are ones the policy ignores.
- **Gripper**, if the actions have one. A raw open and a raw closed frame leave the
  data pipeline as the policy's values. On A, both specs declare numeric `open` and
  `close` at the same column index.
- **Rotation.** A converted rotation equals an independent conversion of the raw
  record in the dataset's documented layout.
- **Losses.** The first five and their gradient norms are finite; the losses vary.
- **Learning rate.** Per parameter group, the rate at step 0 is the value at step 0 of
  the repo's own training recipe, or, where the repo has none, of the configured
  schedule. A later one is above 0.
- **Updates.** Each trainable tensor gets a non-zero gradient in some step, and its
  value in the saved checkpoint differs from its initial one. If one fails, read
  *Unreached tensors* in `references/smoke-stages.md`.
- **Precision.** If reduced, loss and gradients on one fixed batch match an fp32 pass
  within a tolerance stated beforehand.

## Finish

Render `assets/train.md.template` into `<repo>/train.md`, without the lines marked
for a route not taken. Caveats lists each criterion not met.

The user starts and watches the real run, from the receipt's detached `docker exec`
and `tail -f`. First: `docker inspect` shows its output dir under a mount, the batch
size at the step is the intended one, and the user accepts losing one checkpoint
interval. It is healthy only while loss and gradient norm stay finite and stable to
the last step. `serve-policy` then serves the checkpoint and `cross-eval` scores it.

## Verification

- [ ] Path A with a replaced loader: the dataset spec and `training` block validate; the rendered
      script parses and line 1 marks it generated.
- [ ] The smoke JSON is in the receipt unedited, pass or fail.
- [ ] Every criterion of the path has an outcome in the receipt, and evidence if met.
- [ ] `train.md` has all seven headings, in English.
- [ ] Benchmark repo and policy source are byte-identical to before.
- [ ] Every number you report appears in the run's output, and every file you cite
      holds what you cite it for.
