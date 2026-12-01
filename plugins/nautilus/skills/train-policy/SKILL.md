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

- **Path A** keeps the repo's trainer, loss, schedules and checkpoint format; a
  generated script replaces only the dataloader, at run time, and never edits the
  policy's source.
- **Path B** trains the repo's forward pass and loss with the library in `assets/`.
  If the repo lacks either, report it and stop.

Take A if these three hold, else B unless 3 says stop. Before writing a file, state
the path and, for each, the source line or command output that settles it. Data that
A cannot read or map is no reason for B: see A2 and A4.

1. The trainer module's `main()`, or `train()` if it has no `main`, runs without
   arguments and does what is asked (LoRA, freeze, DDP, FSDP2).
2. It accepts `--max-steps <n>`, or under `@hydra.main` `training.max_steps`, and
   stops there.
3. One module-level function supplies every loader's data, and its callers can take
   a `DataLoader` of dict batches (JAX: a map-style dataset of dicts) in its place.
   Under `@hydra.main`, instead: `task.dataset` instantiates every loader's dataset;
   if only that fails, report the missing seam and stop.

## Rules

- **Report what the run produced and nothing else** — no loss, step count or
  checkpoint path you did not read out of its output. A reported failure is a
  result; a described success is not.
- When a check fails, follow the failure rule in `nautilus-router`.
- Start only when `dockerize-repo` has finished with the repo, as *Routing* in
  `nautilus-router` defines it.
- Use only containers this session started; never commit an install made in one.
- **Never install the benchmark package in the policy container.** Data is
  bind-mounted `host_root` → `mount_point` and read generically, keeping the
  policy's dependencies its own.
- **Never edit a rendered script**; a re-render overwrites it. Change a spec or
  `loader.options` instead.
- Apply *The source pin* in `nautilus-router` to the benchmark that supplied the
  data, and record its outcome. Never re-clone a repo.

## Path A

**A1. Check the container.** `docker inspect -f '{{.Config.Image}}' <c>` must show
the *policy* image. If the spec names `training.policy_class`,
`docker exec <c> python3 -c "import <dotted>"` exits 0; if it names
`training.requires`, the container's versions satisfy it.

**A2. Capture the dataset spec** into `mcp/nautilus/specs/datasets/<name>.json`.
Read `references/dataset-modes.md` first: the capture call, each reader's
options, and the sources out of scope. Print `download_cmd` for the user to run;
never fetch a dataset yourself.

**A3. Capture the policy's training block** from one real batch of its loader:

```
python3 scripts/write_training_block.py --repo-root <policy repo> \
  --spec mcp/nautilus/specs/policies/<policy>.json \
  --container <c> --framework pytorch|jax
```

Exit 3: the entry script or factory is unresolved. If it prints candidates, ask
which one the trainer calls and re-run with `--factory <dotted>`. Exit 2: the
container probe failed; `error` holds its message.

**A4. Render the training script**, once each `batch_schema` matches real data
(the dataset's, one record its reader yields; the policy's, one native batch) in
every key, dtype and shape, `null` where a dim varies:

```
python3 lib/train-generator/render_train_script.py \
  --policy-spec <policy spec> --dataset-spec <dataset spec> \
  --p-repo-root <policy repo> --out <policy repo>/scripts/train_<source>.py
```

Read `references/hydra-mode.md` only if the entry script carries `@hydra.main`.
If the schemas cannot be reconciled it raises `MapperUnsolvable` and writes
nothing: give the user its message and `diff_report` verbatim and stop.
`references/mapping-rules.md` lists what it can express.

**A5. Check the data.** The container shows it at `mount_point` and, for LeRobot,
imports `lerobot` (`pip install` it there if not).

## Path B

Read `references/finetune-library.md`: steps B1–B3, the library and B's own criteria.

## The smoke contract

```
python3 lib/train-generator/run_smoke.py --container <c> --max-steps 8 \
  --framework pytorch|jax --entry-script <path inside the container> \
  --log-dir <host dir>
```

All four must hold: exit 0; inside the timeout; a line on stdout or stderr
matching `loss` then a number; a file matching `CKPT_PATTERNS` (`run_smoke.py`)
under the output dir, newer than the run's start. Otherwise it prints a stage and
exits 2. `references/smoke-stages.md` says what each asserts and what the rendered
script passes on. Before a re-run, no earlier trainer is alive in `<c>`.

A passing smoke licenses "the pipeline runs", never "the policy trains": it
checks nothing about the data, convergence, NaN, or reloading a checkpoint.

## Acceptance

Evidence comes from the accepted smoke run: its logs in `--log-dir`, or a probe given
as its `--entry-script`. A probe only records: in its own process, it runs the
unedited training script as `__main__` with the arguments it was given. It prints
nothing and writes nothing under the output dir, so the smoke judges the trainer
alone. What that run cannot show comes from another that the receipt names.

Each criterion is met, unmet, unchecked or not applicable; only met is a pass.

- **Origin.** For every loader the trainer builds, validation and later epochs
  included, capture a batch where the trainer consumes it (B: as passed to
  `loss_fn`). With conversions undone and padding aside, each sample's actions and
  states equal, up to float rounding, one record's in the files at `mount_point`, and
  its images show that record's frames. On A, the batch comes from `_MappedDataset`
  (Hydra: `NautilusAdapterDataset`).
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
- **Learning rate.** The optimizer's at step 0 is its schedule's: in the library's
  warmup, `peak_lr / (warmup_steps + 1)`, neither 0 nor the peak. A later one is above 0.
- **Updates.** Each trainable tensor gets a non-zero gradient in some step, and its
  value in the saved checkpoint differs from its initial one. If one fails, read
  *Unreached tensors* in `references/smoke-stages.md`.
- **Precision.** If reduced, loss and gradients on one fixed batch match an fp32 pass
  within a tolerance stated beforehand.

## Finish

Render `assets/train.md.template` into `<repo>/train.md`, on B without its Path A
lines. Caveats lists each criterion not met.

The user starts and watches the real run, from the receipt's detached `docker exec`
and `tail -f`. First: `docker inspect` shows its output dir under a mount, the batch
size at the step is the intended one, and the user accepts losing one checkpoint
interval. It is healthy only while loss and gradient norm stay finite and stable to
the last step. `serve-policy` then serves the checkpoint and `cross-eval` scores it.

## Verification

- [ ] Path A: the dataset spec and `training` block exist and validate; the rendered
      script parses and line 1 marks it generated.
- [ ] The smoke JSON is in the receipt unedited, pass or fail.
- [ ] Every criterion of the path has an outcome in the receipt, and evidence if met.
- [ ] `train.md` has all seven headings, in English.
- [ ] Benchmark repo and policy source are byte-identical to before.
- [ ] Every number you report appears in the run's output, and every file you cite
      holds what you cite it for.
