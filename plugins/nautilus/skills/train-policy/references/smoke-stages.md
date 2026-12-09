# Smoke stages and the rendered script's arguments

Read this when `lib/train-generator/run_smoke.py` exits 2, when a tensor fails
*Updates*, or before changing what a trainer is launched with.

## What each stage asserts

It prints `{"ok": false, "stage": ..., "detail": ..., "log_dir": ...}`. On every
outcome, pass included, `log_dir` holds what `docker exec` relayed of the trainer's
two streams, as `stdout.log` and `stderr.log`. A re-run into it replaces both, so
each run gets its own. The checks run in the order below and the first one to fail
is the stage, so later conditions are unknown. Put the JSON in the receipt exactly
as printed, and never relax a check: the loss line and the fresh checkpoint are its
only evidence that the trainer computed and saved anything.

| `stage` | Asserts | `detail` |
|---|---|---|
| `timeout` | still running after `--timeout-s` (default 1800) | the command and the limit |
| `forward` | non-zero exit with `Traceback` on stderr, whatever raised it | last 2000 characters of stderr |
| `exit` | non-zero exit with no `Traceback` on stderr | last 2000 characters of stderr, or of stdout when stderr is empty |
| `ckpt_save` | exit 0, but no file matching `CKPT_PATTERNS`, newer than the run's start, within `CKPT_MAX_DEPTH` levels of the output directory | a fixed message |
| `loss_parse` | exit 0 and a checkpoint, but no line on either stream with `loss` followed by a number | a fixed message |

A failure report also carries the command, and for `timeout` whether the trainer
is still alive in the container, with its stack if one can be taken. A timeout
ends the host's `docker exec`, not necessarily the process inside.

`--max-steps` defaults to 8. It is not a convergence signal and the smoke
deliberately does not assert one.

## What the rendered script passes on

It parses `--max-steps` and `--output-dir` when given, exports them as
`NAUTILUS_MAX_STEPS` and `NAUTILUS_OUTPUT_DIR`, and passes every other argument through
to the trainer, its own step-limit and output options included. `--output-dir` reaches
the trainer only as that variable.

- **Default mode** appends `--max-steps <n>` to the trainer's argv, then
  `training.pre_instantiate_argv`: argv the trainer needs before it builds the
  model. The replacement factory ignores the arguments the trainer calls it with.
  For PyTorch it returns a shuffled `DataLoader` sized by `NAUTILUS_BATCH_SIZE`
  (default 4) and `NAUTILUS_NUM_WORKERS` (default 0); for JAX, the mapped dataset,
  unbatched.
- **Hydra mode** appends `++training.max_steps=<n>` after the dataset override.
  `training.pre_instantiate_argv` joins the script's own argv before it is parsed.

## Unreached tensors

A trainable tensor that fails *Updates* is unmet, unless it got no non-zero
gradient in any step and the policy's own loss does not depend on it. It is then
*unreached*, and the receipt splits *Updates* into two rows: the other tensors, and
the unreached ones, by name, as not applicable. Test all the failing tensors that
got no non-zero gradient together:

1. Build the model and loss with the repo's unmodified code and its own training
   config, using nothing from the entry script, the library or the rendered script.
   Load the smoke's checkpoint, in fp32 and train mode.
2. Make a batch of every input that its training code passes, with random valid
   values and nothing masked, padded or zeroed. Add normal noise of standard
   deviation 0.1 to every parameter, frozen ones included. Compute the loss under
   three seeds, each set just before the forward pass.
3. Give all the tested tensors new values at once, first normal ones of standard
   deviation 1, then NaN, and recompute under the same seeds each time. Every loss
   is finite and bit-identical to its seed's in step 2.
4. Restore them, give one tensor that passed *Updates* new normal values, and
   recompute. Every loss differs from its seed's in step 2.

Run steps 2-4 at least ten times, each from the loaded weights with a new batch,
noise and values. Over the runs, each input that selects a branch (a task, an
embodiment, an expert) takes every valid value. With any other result, or a step
that cannot be done, every tested tensor is unmet.
