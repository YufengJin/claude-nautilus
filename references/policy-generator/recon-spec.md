# recon.json schema (A2 output)

`scripts/recon_policy.py` writes a JSON file with this shape. The downstream
diff (`scripts/diff_policy_benchmark.py`) and brief (Phase A4) read it.

## Schema

| field | type | notes |
|-------|------|-------|
| `schema_version` | int | currently `1` |
| `captured_at` | ISO 8601 string | UTC |
| `policy_repo` | string \| null | git URL if known (cloned from URL), else origin remote |
| `repo_path` | string | absolute path on host |
| `commit` | string | full HEAD SHA, or `<unknown>` |
| `model_class` | string | best-effort name (defaults to repo dir name) |
| `trained_on_benchmarks` | string[] | sorted, lowercase. Sourced from anchor docs (`LIBERO.md`, `ALOHA.md`, ...) and HF URL infix |
| `released_checkpoints` | object[] | one per detected checkpoint URL (see below) |
| `inference_entry` | object | `{module, callable, init_callables[], file}` — best guess |
| `candidate_scripts` | string[] | files that matched the inference globs |
| `canonical_eval_cmd` | string \| null | first fenced bash block under any heading containing "evaluation"/"inference"/"running"/"eval"/"rollout" |
| `special_flags` | string[] | every `--flag value` parsed from `canonical_eval_cmd` |
| `py_version` | string \| null | from README/SETUP/INSTALL or pyproject `requires-python` |
| `torch_version` | string \| null | from README pin `torch==X.Y.Z` |
| `custom_pip` | string[] | any `pip install <ref>` where ref ends `.git`, contains `git+`, or has `==` |
| `gpu_mem_required_gb` | int \| null | regex on `(\d+)\s*GB? VRAM` |
| `claimed_benchmark_source` | object | `{benchmark: clone_url}` — what URL the repo's per-benchmark anchor doc tells you to `git clone` |

## `released_checkpoints[]` shape

```json
{
  "id": "moojink/openvla-7b-oft-finetuned-libero-spatial",
  "name": "openvla-7b-oft-finetuned-libero-spatial",
  "task_suite": "libero_spatial",
  "host": "huggingface" | "gcs" | "http",
  "gated": false,
  "size_estimate_gb": null,
  "benchmark": "libero" | null
}
```

`task_suite` is inferred from:
1. `--task_suite_name <X>` paired with `--pretrained_checkpoint <id>` in canonical bash blocks
2. fallback: substring match on the URL tail (`libero_spatial`, `libero_object`, `libero_goal`, `libero_10`, `libero_spatial_object_goal_10`)

`gated` is set true if the doc text within ±200 chars of the checkpoint name mentions
"gated" / "approval" / "access token" / "requires access".

## Why the heuristics

We deliberately do **not** import the user's repo. Recon is a fast, safe parse —
it needs to run in seconds before any docker pull. The caller (Phase A4
briefing) is expected to surface `<UNKNOWN>` / `null` fields explicitly so the
user knows which corners are guesses.

## Validation contract for openvla-oft × LIBERO

When invoked as
`recon_policy.py https://github.com/moojink/openvla-oft.git`, the resulting
JSON should satisfy:

- `len(released_checkpoints) >= 5` (spatial / object / goal / 10 / combined)
- every checkpoint has `host == "huggingface"`, `gated == false`, `benchmark == "libero"`
- `canonical_eval_cmd` contains `run_libero_eval.py`
- `special_flags` contains `--center_crop True`
- `py_version == "3.10.14"` (or `"3.10"`)
- `torch_version == "2.2.0"`
- `custom_pip` includes a string containing `transformers-openvla-oft.git` and one containing `flash-attn==2.5.5`
- `gpu_mem_required_gb` in {16, 18}
- `claimed_benchmark_source["libero"]` ends with `Lifelong-Robot-Learning/LIBERO`
- `inference_entry.file` ends with `run_libero_eval.py` (or contains `vla-scripts/deploy.py` if extract_inference picks that)

If any of these fail, recon's regexes need to be tightened; do not fix downstream.
