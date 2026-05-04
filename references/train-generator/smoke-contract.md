# Smoke contract — what passes, what fails

`/nautilus:train` runs the rendered training script for ~8 steps as a smoke test. The smoke proves that the dataloader → forward → backward → save chain works end-to-end. Real training (thousands of steps) is the user's job, run as `docker exec -d ...`.

## Pass conditions (all must hold)

1. The rendered script's process exits with code 0.
2. The smoke completes within `--timeout-s` (default 1800s = 30 min).
3. Stdout or stderr contains at least one line matching the regex `\bloss[\s=:]+([+-]?\d+\.?\d*(?:[eE][+-]?\d+)?)\b`. The first such number is recorded as `first_loss`.
4. After the process exits, `find <output-dir> -maxdepth 3 -type f \( -name "*.pt" -o -name "*.ckpt" -o -name "*.safetensors" -o -name "*.npz" -o -name "*.bin" \)` returns at least one file.

If any of (1)–(4) fails, `SmokeFailure(stage=<stage>)` is raised and the receipt records the stage.

## Failure stages

| Stage | Trigger | Common root causes |
|-------|---------|-------------------|
| `forward` | exit code != 0, stderr contains "Traceback" | mapper produced wrong dtype; chunk-dim mismatch; missing optional kwarg the trainer expects |
| `exit` | exit code != 0, no traceback recognized | trainer's CLI rejected our flags; OOM with no Python traceback |
| `loss_parse` | exit 0, ckpt found, but no loss line | trainer logs to wandb/tensorboard only, not stdout. Workaround: pipe `--no-wandb` or set env `WANDB_MODE=disabled` and add a stdout log |
| `ckpt_save` | exit 0, loss seen, but no ckpt file | trainer's save logic gated on `step >= save_every` and we ran fewer steps. Bump `--max-steps` or pass `--save-every 1` |
| `timeout` | wall-clock exceeded | first epoch takes longer than 30 min — increase `timeout_s` or use a smaller dataset slice |

## Why ~8 steps?

Empirically:

- 1 step is enough for forward + backward + step. But many trainers gate `save_checkpoint()` on `step % save_every == 0`, so 1 step often skips the save.
- 8 steps gives some loss-decrease signal (we don't assert monotonic decrease, but the user can eyeball the receipt).
- 8 steps stays under 30 min on consumer GPUs (3090/4090) for the policies we currently track (openpi, ACT, DiffusionPolicy).

If a particular policy's first 8 steps are pathologically slow (e.g. JAX compile-then-evaluate without cache), the receipt notes the duration and the user can retry with a warm cache.

## What smoke does NOT check

- Loss convergence — too noisy at 8 steps.
- Checkpoint loadability — we verify file existence, not that it loads back correctly.
- Validation metrics — explicitly out of scope; the trainer's validation step (if any) typically only fires after a full epoch.
- Mode-collapse / NaN — we don't parse loss values for sanity; only that **a number** appears. Catching divergence is the user's job during full training.
