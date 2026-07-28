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

Two jobs, one skill: they share a smoke contract and a set of traps. Pick the
path first.

- **A — the repo trains, on data it has never seen.** Keep its trainer, replace
  only the dataloader. A generated script monkey-patches the dataloader factory at
  run time and never edits the policy's source. Take A whenever it fits — that
  trainer already encodes the loss, the schedules and the checkpoint format.
- **B — the repo has no usable training loop.** A forward pass and a loss exist,
  or the loop that exists cannot do LoRA / freeze / DDP / FSDP2. Wire the repo
  into a pre-validated `train()` rather than writing a loop.

Paths below are relative to this skill's directory: `scripts/` is its own, while
`lib/`, `templates/` and `mcp/` are the plugin's, two levels up. Recompute them at
each step; no shell variable survives between commands.

**Report what the run produced and nothing else** — no loss, step count or
checkpoint path you did not read out of its output. A reported failure is a
result; a described success is not. Use only containers this session started.

## Path A — a dataset into the policy's own trainer

**A1. Check the container.** `docker inspect -f '{{.Config.Image}}' <c>` must show
the *policy* image; a benchmark container holds none of its training code. If the
spec names `training.policy_class` or `training.requires`, verify each with
`docker exec <c> python3 -c "import <dotted>"` — seconds now, against a 30-minute
timeout later.

**A2. Capture the dataset spec** into `mcp/nautilus/specs/datasets/<name>.json`
with `lib/train-generator/capture_dataset_spec.py`. Read
`references/dataset-modes.md` first: it has the argument list, what each reader
consumes, and which sources are out of scope. HDF5 probes on the host;
`lerobot_hf` probes in the container and needs `--container`. Print
`download_cmd` for the user to run; never fetch a dataset yourself.

**A3. Capture the policy's training block:**

```
python3 scripts/write_training_block.py --repo-root <policy repo> \
  --spec mcp/nautilus/specs/policies/<policy>.json \
  --container <c> --framework pytorch|jax
```

It finds the entry script and dataloader factory, probes one real batch from it
in the container, and merges the result into the spec. Exit 3: no single obvious
factory — it prints the candidates, so ask which one the trainer calls and re-run
with `--factory <dotted>`. Exit 2: a container-side failure, with the
interpreter's own message.

**A4. Render the training script:**

```
python3 lib/train-generator/render_train_script.py \
  --policy-spec <policy spec> --dataset-spec <dataset spec> \
  --p-repo-root <policy repo> --out <policy repo>/scripts/train_<source>.py
```

Read `references/hydra-mode.md` only if the entry script carries `@hydra.main` —
those trainers have no factory to patch. If the batch schemas cannot be
reconciled the render raises `MapperUnsolvable`, writes nothing, and prints a
diff report: give it to the user verbatim and stop. `references/mapping-rules.md`
says which mismatches are expressible; the fix is in a spec or the loader
options, never the rendered file.

**A5. Smoke it** (contract below), once the data is visible at `mount_point`
inside the container. For LeRobot, `docker exec <c> pip install lerobot` if it is
not importable; do not commit that into an image.

**A6. Write the receipt.** Render `templates/train-generator/train.md.template`
into `<repo>/train.md`, keeping all seven headings — Mode, Dataset, Policy, Smoke
result, Checkpoint, How to run full training, Caveats — with the smoke JSON pasted
in unedited, pass or fail. Render `templates/train-generator/install.md.template`
into `<repo>/install.md` only if it does not exist.

**A7. Hand off the real run** — the user starts and watches it. The receipt's
"How to run full training" section renders the detached `docker exec` and its
`tail -f`; check its output dir is a mounted volume, since `/tmp/nautilus-smoke`
dies with the container. Given a checkpoint, `serve-policy` serves it and
`cross-eval` runs it on a benchmark.

## Path B — no usable training loop

**B1. Decide, then say so.** Ask in one round: framework (PyTorch or JAX/Flax
NNX), mode (full / freeze-backbone / LoRA), dataset size, trainable parameter
count. Where the user does not know, size it from the table in
`references/finetune-library.md` and state the choice and its reason before
writing a file. Two of its results are worth having up front: DDP OOMs above 7 B
trainable, and with LoRA DDP wins at any size.

**B2. Copy the library, do not write one.** All eight modules, unedited, from
`templates/model-finetune/pytorch/` into `<repo>/train_lib/`, or from
`templates/model-finetune/jax/` into `<repo>/train_lib_jax/`.

**B3. Write one thin entry script**, `<repo>/scripts/finetune.py`, doing five
things: build the model, build the dataloader, define
`loss_fn(model, batch) -> scalar`, build the config, call `train(...)`. Give it
`--max-steps` and `--output-dir`, mapped onto the config's step count and output
directory, so the smoke runner works on it unchanged. Read
`references/finetune-library.md` first — wrong import names are the commonest
failure here.

**B4. Smoke it** with `--framework` matching B1.

## The smoke contract

```
python3 lib/train-generator/run_smoke.py --container <c> --max-steps 8 \
  --framework pytorch|jax --entry-script <path inside the container>
```

All four must hold: exit 0; inside the timeout; a line on stdout or stderr
matching `loss` then a number; a `.pt`/`.ckpt`/`.safetensors`/`.npz`/`.bin` file
under the output dir. Otherwise it prints a stage — `forward`, `exit`,
`loss_parse`, `ckpt_save`, `timeout` — and exits 2. `references/smoke-stages.md`
has what each means and its usual cause.

A passing smoke licenses "the pipeline runs", never "the policy trains": it
checks nothing about convergence, NaN, or reloading a checkpoint. On a backward
failure, an OOM or a NaN, match the symptom in `references/pitfalls.md` before
changing anything.

## Gotchas

- **Generated, not authored.** A re-render overwrites the training script and
  every hand edit in it. Fix the specs or the loader options instead.
- **Monkey-patching catches only later lookups.** A factory bound at import time,
  in a closure or a default argument, keeps the original loader: the smoke passes
  while the long run quietly trains on the policy's own data. Grep the trainer for
  the factory name before starting one.
- **The benchmark package is absent from the policy container by design.** Data is
  bind-mounted `host_root` → `mount_point` and read generically. Installing that
  package to fix a loader import rebuilds the dependency collision the bind-mount
  avoids.
- **LeRobot needs Python ≥ 3.12** in the container. Rebuild on a newer base, or
  use a benchmark-native dataset. Pinning an older lerobot is not a fix.
- **Both sides must declare the gripper convention**, at the same column index,
  for the mapper to flip it. Undeclared is read as identical — that is how a
  policy learns to open when it should close.
- **Source pin**: `../package-benchmark/scripts/check_source_pin.py --repo <repo>`.
  A missing `.git` is a third outcome, not a failure. Never re-clone a repo.

## Verification

- [ ] Dataset spec and `training` block exist and validate.
- [ ] The rendered script parses; line 1 marks it generated.
- [ ] The smoke JSON is in the receipt as printed, failures included.
- [ ] `train.md` has all seven headings, in English.
- [ ] Benchmark repo and policy source are byte-identical to before.
- [ ] Every number you report appears in the run's output.
