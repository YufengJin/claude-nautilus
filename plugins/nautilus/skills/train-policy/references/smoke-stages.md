# Smoke failure stages

Read this when `lib/train-generator/run_smoke.py` exits 2. It prints
`{"ok": false, "stage": ..., "detail": ...}`; `stage` says which of the four pass
conditions broke, and `detail` carries the last 2 KB of the container's own
output. Put both in the receipt exactly as printed.

## `forward`

Non-zero exit with `Traceback` in stderr. The trainer started and the batch
reached the model.

Almost always the mapper: a dtype the model does not accept, a shape one axis off,
or a key that arrived with the right name and the wrong contents. Read the
traceback first — it names the tensor. Then compare that tensor's entry in the two
`batch_schema` blocks. The fix is in a spec or in `loader.options`
(`references/mapping-rules.md` says which); re-render afterwards.

The one case that is not the mapper: a keyword argument the trainer expects and
did not get, because the policy's own config was doing more than build a loader.
`training.pre_instantiate_argv` in the policy spec exists for exactly that — argv
the trainer needs before it constructs the model.

## `exit`

Non-zero exit, no traceback recognised. Two usual causes:

- The trainer's argument parser rejected `--max-steps` or `--output-dir`. Read its
  parser and map the flags in the rendered script's `main()`, or, on Path B, in
  the entry script you wrote.
- The OOM killer. There is no Python trace because the process was killed.
  `dmesg | tail` or `docker inspect --format '{{.State.OOMKilled}}' <c>` confirms
  it. Reduce batch size before anything else — see the memory table in
  `references/finetune-library.md`.

## `loss_parse`

Exit 0, a checkpoint was written, but no line matched `loss` followed by a number
on either stream. The trainer is logging to Weights & Biases or TensorBoard only.

Set `WANDB_MODE=disabled` (this also stops the smoke from creating a run) and add
one stdout line per logging interval. Do not relax the check: a smoke that cannot
see a loss cannot tell a working backward pass from a silent no-op.

## `ckpt_save`

Exit 0, loss lines seen, no file matching `CKPT_PATTERNS` (`run_smoke.py`) newer than the
run's start anywhere under the output directory within `CKPT_MAX_DEPTH` levels. If the
trainer did save, its format is missing from that list: add it there. The usual
cause is the other one: saving is gated on `step % save_every == 0` and eight steps did
not reach it.

Raise `--max-steps` to just past the trainer's save interval, or pass whatever
flag sets that interval to 1. Prefer the second: it keeps the smoke short.

## `timeout`

The wall clock ran out — 1800 s unless `--timeout-s` says otherwise. Legitimate
causes: JAX tracing and compiling the first step on a cold cache; a dataset whose
first `__getitem__` reads and decodes an entire episode; a model that simply does
not fit the GPU and is thrashing.

Raise `--timeout-s` once to find out which. If the second run is fast, it was
compilation and the number is not interesting. If it times out again at the same
point, take the stack: `docker exec <c> py-spy dump --pid <pid>` if py-spy is
present, otherwise a `SIGQUIT`.

## Why eight steps

One step exercises forward, backward and the optimiser step, but lands before most
checkpoint intervals, so it cannot prove the save path. Eight is the smallest
count that reliably clears a save interval of 1–5 while still finishing inside
half an hour on a consumer GPU for the policies tracked here. It is not a
convergence signal and the smoke deliberately does not assert one.
