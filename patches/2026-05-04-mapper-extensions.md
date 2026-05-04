# v2 mapper extensions — 2026-05-04

Worktree `/mnt/ssd2T/yjin/claude-nautilus-train-v2` branched from `feat/train-pipeline` (`0a38244`). Targets the architecture findings from the 2026-05-03 DP×libero + 2026-05-04 ACT×libero stress runs: certain wrapper-level bugs reappeared in both runs and so should be auto-emitted by the mapper.

## What landed

### P0-1 — `DimPadMismatch` (mapper)

`scripts/train-generator/render_mapper.py`:

- New `DimPadMismatch` dataclass (sibling of `DimSliceMismatch`)
- Detection rule 2b' (`p_trail[-1] > b_trail[-1]`): zero-pad B → P trailing dim
- `render_dim_pad()` codegen: emits `torch.cat([_v, _pad], dim=-1)`
- `render_full` import-detection now adds `import torch` when DimPad / ImagePreprocess present

### P0-2 — `ImagePreprocessMismatch` (mapper)

- New `ImagePreprocessMismatch` dataclass
- Detection rule 2c (image kind + uint8 HWC vs float32 CHW + matching H/W): auto-detect channels-last → channels-first conversion
- `render_image_preprocess()` codegen: emits `_t.float() / 255.0 + _t.permute(...)`

### P1 — policy spec extensions

`mcp/nautilus/specs/policies/_schema.json` `training` block adds:
- `sys_paths: [str]` — extra paths prepended to `sys.path` inside the container before policy import (eliminates wrappers that did `sys.path.insert(0, '/workspace/<repo>/<subdir>')` by hand)
- `pre_instantiate_argv: [str]` — sys.argv tokens injected before instantiating `policy_class` (for argparse-in-build trainers like ACT)
- `batch_structure: enum[flat|nested]` — declared but not yet consumed by renderer (P1.5 deferred)

`render_train_script.py` consumes `sys_paths` + `pre_instantiate_argv`; both are emitted into the rendered training script (sys_paths at top, pre_argv in `main()` after the user-arg reset to survive subsequent `sys.argv = [...]`).

`templates/train-generator/train_benchmark.py.template` + `train_script_hydra.py.template` add `{{SYS_PATHS_BLOCK}}` + `{{PRE_ARGV_BLOCK}}` substitution points.

## Tests

10 new mapper unit tests + 0 regressions:
- `test_compute_diff_dim_pad_action / chunked / qpos`
- `test_render_dim_pad_codegen`, `test_render_full_dim_pad_imports_torch`
- `test_compute_diff_image_preprocess / no_chunk`
- `test_render_image_preprocess_codegen`, `test_render_full_image_preprocess_torch`
- `test_render_full_act_libero_combined` — the ACT × libero stress scenario rendered end-to-end as a single test (2 DimPad + 2 ImagePreprocess + key-remap, syntax-valid)

`pytest tests/ -m "not container and not e2e"`: **163 passed, 0 failed, 7 deselected** (153 → 163 in v2; +10 tests from extensions).

## v1 vs v2 — render diff (DP × libero, ACT × libero)

| Spec | v1 wrapper LOC | v2 wrapper LOC | Δ |
|------|---------------|---------------|---|
| DP `diffusion_train.py` | (not refactored in v2) | (not refactored in v2) | 0 — DP-3/DP-4 still need framework-adapter (P2) |
| ACT `act_train.py` | 137 | **98** | **-39 (-28%)** |

The v2 mapper auto-emits 22 lines of boilerplate (2 DimPad + 2 ImagePreprocess + KeyRemap) directly into `scripts/train_libero_v2.py`, so the user's `act_train.py` no longer hand-writes `cam_keys for-loop + .float()/255 + permute + qpos zero-pad + actions zero-pad + sys.path.insert(detr) + sys.argv build_policy injection`.

## Real ACT × libero v2 smoke run

- Container: `act:local` (unchanged from 2026-05-04 baseline)
- Bind-mount: same libero_data + repo at `/workspace/act`
- Rendered: `scripts/train_libero_v2.py` (222 LOC; mapper block 32 LOC vs v1 baseline 10 LOC)
- Wrapper: simplified `scripts/act_train.py` (98 LOC vs v1 137 LOC)
- Smoke: **PASS** — 8 steps, loss 85.2 → 8.2, 64 MB ckpt

vs. v1 baseline run (loss 101.5 → 10.7): v2 starts at lower loss (85.2 vs 101.5) which is consistent with the auto-rendered preprocess applying the proper image normalization.

## v1 → v2 bug elimination report

From the 13 wrapper bugs catalogued across DP and ACT runs:

| Bug | Class | v2 status |
|-----|-------|-----------|
| DP-1 P_REPO_ROOT path | template | ✅ already fixed in v1 |
| DP-2 _MappedDataset passthrough | template | ✅ already fixed in v1 |
| DP-3 normalizer dict-like API | DP-specific | ❌ not in mapper scope; needs `normalizer_strategy` field (P2) |
| DP-4 flat → nested batch | DP-specific | ❌ not in mapper scope; `batch_structure` field declared but renderer not yet consuming (P1.5) |
| DP-5 image dtype/permute | general | ✅ **eliminated by ImagePreprocess** |
| DP-6 capture vs runtime shape | capture | ⚠️ partial — capture flow still needs instantiate-then-probe (P1.6) |
| ACT-1 mujoco/dm_control | env-generator | ❌ out of train-pipeline scope |
| ACT-2 numpy<2 pin | env-generator | ❌ out of train-pipeline scope |
| ACT-3 sys_paths for detr | general | ✅ **eliminated by `sys_paths` field** |
| ACT-4 argparse-in-build | general | ✅ **eliminated by `pre_instantiate_argv` field** |
| ACT-5 14-dim action pad | general | ✅ **eliminated by DimPad** |
| ACT-6 14-dim qpos pad | general | ✅ **eliminated by DimPad** |
| (image preprocess implicit on ACT) | general | ✅ **eliminated by ImagePreprocess** (bonus) |

**Summary**: 6 of 13 bugs auto-eliminated by v2 mapper extensions + spec fields; 2 already fixed in v1 templates; 2 are env-generator-territory; 3 are framework-specific deferred. Net: **8/13 of the wrapper-bug catalogue is now auto-handled by the train pipeline**, up from 2/13 in v1.

## What's next

P1.5 — `batch_structure: nested` rendering (would knock out DP-4)
P1.6 — capture instantiate-then-probe (DP-6)
P2 — `normalizer_strategy` field + auto-emit no-op normalizer when `noop` (DP-3)

Each next-round patch follows the same shape: schema field → render template hook → unit test → real run validation.
