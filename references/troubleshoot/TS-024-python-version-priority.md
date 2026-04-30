---
ts_id: TS-024
slug: python-version-priority
title: python_requires lower-bound is unreliable; check pyproject/.python-version/CI first
applies_to_tasks: [T01-probe]
symptom_signatures:
  - regex: 'python_requires.*>=3\.6'
  - regex: 'python 3\.6 not available'
  - regex: 'apt-get.*python3\.6'
  - regex: 'python_version: "3\.6"'
severity: warn
---

# TS-024: python_requires lower-bound is unreliable

## Symptom
Probe selects Python 3.6 for a repo whose `setup.py` says `python_requires='>=3.6'`. Builds fail because Ubuntu 22.04 has no python3.6 apt package; venv creation fails. Real upstream tested version is 3.8.

## Root cause
`python_requires` is the *historical lowest* version the maintainer once tested — not the current target. For old projects (especially RL with IsaacGym Preview 4) the lower bound is years out of date.

## Fix
Probe in priority order:

1. `pyproject.toml [tool.uv].python-version` — newest, explicit.
2. `.python-version` file (pyenv convention).
3. `python-version:` in `.github/workflows/*.yml` matrix.
4. **Special-case** signals: `isaacgym` → force 3.8, sapien>=3 → force 3.10, etc.
5. Fall back to `python_requires` lower-bound (current bad behaviour).

Record which source was chosen in `probe.json` as `python_source`.

## Implementation
On the to-do list for the next env-generator pass. The `probe.json` schema already reserves `python_source: "torch-pin | uv-toml | python-version-file | ci-matrix | requires-lower | default"` (see SCHEMA.md section C).

## Cross-references
- Bug log: `bug-logs/04-dexteroushands.md` Bug-L1-2
- skill-improvements.md: P4-2
- Karpathy guideline: surface assumptions — version metadata isn't ground truth
