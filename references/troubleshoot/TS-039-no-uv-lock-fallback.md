---
ts_id: TS-039
slug: no-uv-lock-fallback
title: Repos without uv.lock fail at build — template always activates Option A
applies_to_tasks: [T04-build]
symptom_signatures:
  - regex: '"/uv.lock": not found'
  - regex: 'COPY pyproject.toml uv.lock ./'
  - regex: 'failed to calculate checksum.*uv.lock'
severity: hard-fail
---

# TS-039: Dockerfile template always activates Option A (uv.lock) even when no lock exists

## Symptom
Build fails immediately at the COPY step:

```
#11 [ 6/10] COPY pyproject.toml uv.lock ./
#11 ERROR: failed to calculate checksum of ref ...: "/uv.lock": not found
```

## Root cause
The `Dockerfile.template` always ships with Option A (uv.lock + uv sync) active.
`render_base.py`'s `render_file()` did not conditionally switch to Option C when
`has_uv_lock=False`. Repos that ship only `setup.py` or `pyproject.toml` without
a lockfile (e.g. ManiSkill3, older robotics projects) hit this immediately.

## Fix
`render_base.py` now contains `_select_install_strategy()` which:
1. When `has_uv_lock=True` — leaves Option A active (no change).
2. When `has_uv_lock=False` — comments out Option A, activates Option C:
   - If `has_setup_py=True`: `COPY pyproject.toml setup.py ./` + `uv pip install .`
   - Else: `COPY pyproject.toml ./` + `uv pip install .`

This function is called at the end of `render_file()` and applied to the Dockerfile.

## Manual workaround (pre-fix)
Comment out the Option A block and uncomment Option C:
```dockerfile
# --- Option C: pyproject.toml / setup.py (no lockfile) ---
WORKDIR /build
COPY pyproject.toml setup.py ./
RUN uv pip install . --index-strategy unsafe-best-match
```

## Cross-references
- First seen: regression rerun 2026-04-30, case 1a (ManiSkill3)
- Harness fix: `scripts/env-generator/render_base.py` — added `_select_install_strategy()`
- Related: TS-008 (setuptools pin often needed alongside this fix for sapien-based repos)
