# Architecture revision: bind-mount datasets — 2026-05-04

Triggered by user direction after DP×libero real run exposed that pip-installing benchmark code into the policy container creates compounding torch / numpy / pytorch3d / diffusers / robomimic dependency conflicts. Revised architecture isolates the two stacks: the benchmark's Python package is no longer installed in the policy container; only the dataset *files* are bind-mounted in.

## Schema bump: v1 → v2

`mcp/nautilus/specs/datasets/_schema.json` — schema_version 1 specs are explicitly rejected (validate fails). New required fields:

- `format`: enum `robomimic_hdf5` / `lerobot_hf` / `custom_hdf5` — selects which reader template to inline
- `host_root`: dataset directory path on host (accepts absolute, `~/`, or `$VAR`)
- `mount_point`: container path where host_root is bind-mounted

Removed:
- `loader.import_path` — no longer importing benchmark loader class
- `loader.init_kwargs_template` — replaced by `loader.options` (free-form per-format)
- `root_in_container` — superseded by `mount_point`

`download_cmd` semantics changed: now runs on **host**, not inside container.

## Code changes

| File | Before | After |
|------|--------|-------|
| `scripts/train-generator/capture_dataset_spec.py` | `instantiate_loader_in_container` runs benchmark loader inside container | `probe_hdf5_schema` runs on host with h5py for robomimic_hdf5 / custom_hdf5; `instantiate_lerobot_in_container` retained for lerobot_hf only |
| | required `--container` always | `--container` only required when `format=lerobot_hf` |
| `scripts/train-generator/render_train_script.py` | `select_template(source)` chose mode-A vs mode-B template | `select_reader_snippet(format)` inlines the format-specific reader; single outer template |
| `templates/train-generator/train_lerobot.py.template` | separate template | **deleted** (unified) |
| `templates/train-generator/train_benchmark.py.template` | imports `<benchmark>.<DatasetClass>` | uses `{{READER_BLOCK}}` placeholder; receives inlined reader via `reader_subs` |
| `templates/train-generator/readers/{robomimic_hdf5,lerobot_hf,custom_hdf5}.py.snippet` | — | **new** 3 reader snippets |
| `tests/fixtures/dataset_*.json` | v1 schema | v2 schema (host_root, mount_point, format) |
| `tests/test_schemas.py` | 12 tests | 15 tests (new: bad_mount_pattern, host_root_patterns, bad_format, v1_rejected) |
| `tests/test_capture_dataset_spec.py` | 23 tests around instantiate_loader_in_container | 27 tests around probe_hdf5_schema + lerobot helpers (separate code paths) |
| `tests/test_render_train_script.py` | 14 tests assuming loader.import_path | 15 tests assuming format-based dispatch + reader inlining |
| `agents/train-generator.md` | Phase 0.2 asks for loader.import_path | Phase 0.2 asks for format / host_root / mount_point / format-specific options |
| `references/train-generator/dataset-modes.md` | — | + bind-mount preamble |
| `commands/train.md` | "Mode B pip install lerobot inside container" | "Datasets bind-mounted from host; benchmark pkg NOT installed in policy container" |

## Test counts

| | before | after |
|---|--------|-------|
| schema | 12 | 15 |
| capture_dataset_spec | 23 | 27 |
| render_train_script | 14 | 15 |
| Total unit | 114 | **122** |

`pytest tests/ -m "not container and not e2e"` → **122 passed, 0 failed, 7 deselected**.

## DP×libero run impact

13 workarounds from the 2026-05-03 real run, in v2:

| # | Workaround | v2 fate |
|---|------------|---------|
| 2 | diffusers torch.xpu pin | **eliminated** (no diffusers needed) |
| 4 | imagecodecs/threadpoolctl/robomimic install | **eliminated** |
| 5 | libero stdin `input()` block | **eliminated** (no `import libero`) |
| 6 | libero dataset HF download | now runs on host, not container path |
| 8 | RobomimicReplayImageDataset signature | **eliminated** (using h5py directly) |
| 11 | DP get_normalizer suffix bug | **eliminated** (not on this code path) |
| 1, 3, 7, 9, 10, 12, 13 | DP / torch / torchvision / ParameterDict / normalizer | **unchanged** — these are policy-side, addressed by P1-1 (torch version guard) + Phase 0.5 import-policy-class probe (next work) |

Remaining workarounds attributable to policy stack: 6 (down from 13). All require P1-1/2/3 patches + clean diffusion_policy container (env-generator on DP repo).

## Next steps (Plan Step B / C / D / E)

- **Step B** — P1-1 (torch version guard) + P1-2 (import-policy-class probe). 0.5 day.
- **Step C** — P1-3 Hydra-aware render branch (DP needed it). 1 day.
- **Step D** — env-generator on diffusion_policy → `<docker_user>/diffusion_policy:local` (torch≥1.13). 1-2 hour.
- **Step E** — re-run real DP×libero. Expected SUCCESS.
