# mismatch-rules — what `diff_policy_benchmark.py` flags

`diff_policy_benchmark.py` reads three JSONs and emits a markdown table of
findings sorted by severity. **All findings are warnings; none abort.**
The user has explicitly chosen this policy — this skill never blocks the run.

Inputs:
- `recon.json` (from `recon_policy.py`, see `recon-spec.md`)
- `~/.claude/skills/benchmark-env-generator/registry/<bench>.json` (the captured benchmark spec)
- `~/.claude/skills/policy-env-generator/registry/<model>.json` if present (else degraded mode — only repo/README signals are diffed)

## Severity tiers

### 🔴 RED — repo-vs-benchmark contract mismatch (handshake will likely fail)

| rule | source comparison | example |
|------|-------------------|---------|
| action_dim mismatch | `policy.action_output.shape` vs `benchmark.action_spec.shape` | policy `[10]` vs benchmark `[7]` — postprocess can't reshape |
| benchmark not in trained_on | `recon.trained_on_benchmarks` ∋ `<bench>`? | repo only ships LIBERO docs but user picks ALOHA |
| no released checkpoints for this benchmark | `recon.released_checkpoints` filtered by benchmark | training-only repo, or wrong benchmark |

### 🟡 YELLOW — adapter-handleable disagreement (verify policy-env-generator output)

| rule | comparison | what should happen |
|------|------------|-------------------|
| image-key set / shape diff | `kind=image_*` keys in both | policy-env-generator's obs adapter renames + resizes |
| proprio total dim diff | `sum(shape) of proprio_*` | adapter concatenates / projects (e.g. eef_pos+quat→8) |
| gripper convention reversed | `policy.gripper_convention.{open,close}` ≠ benchmark's | adapter injects remap into postprocess_action_for_env() |
| is_chunk + execute horizon misalignment | `policy.is_chunk` true | adapter wraps in ActionChunkBroker(execute_steps_default) |
| upside-down image notes | `benchmark.obs_spec[k].notes` mentions flip | adapter must flipud+fliplr |
| benchmark source URL drift | `recon.claimed_benchmark_source[bench]` ≠ registry's `github` | fork vs origin — handshake will tell |

### 🔵 BLUE — informational; mostly env/runtime-side

| rule | source | typical fix |
|------|--------|-------------|
| python version pin | `recon.py_version` declared | confirm `docker/.python-version` matches |
| torch version pin | `recon.torch_version` | confirm container's `torch.__version__` |
| custom git pip ref | `recon.custom_pip` items with `git+` / `.git` | env-generator should bake into Dockerfile RUN layer |
| local GPU shortfall | `recon.gpu_mem_required_gb` vs `--gpu-mem-local-gb` | smaller checkpoint or quantize |
| benchmark spec missing | no `benchmark-env-generator/registry/<bench>.json` | run `capture_spec.py` for the benchmark first |
| canonical-cmd special flags | tokens like `--center_crop`, `--temporal_ensembling`, `--horizon` | A9 must auto-pipe; do NOT silently drop |

## What it deliberately does NOT flag

- Numerical performance ranges (success rate). Out of scope; mini eval is 1 episode.
- License/terms-of-use of weights. Out of scope; user's responsibility.
- HuggingFace gating with auth (best-effort hint via `gated` field in recon, but no enforcement).
- Multi-task suite cross-effects (e.g., spatial checkpoint on object suite).

## Adding a new rule

1. Add a `_diff_<rule>` helper in `diff_policy_benchmark.py` returning `(severity, message)` or `None`.
2. Append it to the `for fn in (...)` loop in `diff()`.
3. Document the rule in this file under the appropriate tier.
4. If the rule depends on a new field in `recon.json`, update `recon_policy.py` + `recon-spec.md` first.
