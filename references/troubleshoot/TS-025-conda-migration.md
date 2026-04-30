---
ts_id: TS-025
slug: conda-migration
title: conda_env.yaml-only repos need semi-automated migration to uv/pip
applies_to_tasks: [T01-probe]
symptom_signatures:
  - regex: 'conda-only'
  - regex: 'conda_env\.yaml.*only'
  - regex: 'pytorch-cuda='
  - regex: 'py-opencv='
severity: warn
---

# TS-025: conda_env.yaml-only repo migration

## Symptom
Probe discovers no `pyproject.toml`, no `requirements.txt`, no `setup.py` — only `conda_env.yaml`. The current env-generator skill marks the repo as out-of-scope ("When NOT to Use: conda — migrate first") and gives no migration path.

## Root cause
Research codebases (act, many academic IL repos) ship only conda environments. The Dependency Install Tree in env-generator never matches, leaving the agent / user to translate by hand.

## Fix
A `scripts/env-generator/conda_migrate.py` helper that:

1. Parses `conda_env.yaml` and emits a side-by-side table.
2. Tags conda-only / ROS-only / GUI-only entries in red.
3. Maps known conda↔PyPI names:
   - `pytorch-cuda=11.8` → drop, replaced by `torch+cu118` from wheel index.
   - `pytorch=2.0.0` → `torch==2.0.0+cu1XX --extra-index-url ...`.
   - `py-opencv=4.7.0` → `opencv-python==4.7.*`.
   - `rospkg=1.5.0` → drop unless ROS is actually used in the docker target.
   - `ipython=8.12.0` → drop (dev dep, not container-required).
4. Emits a `requirements.txt` skeleton for human review.

env-generator detects `conda_env.yaml` at probe time and runs the helper, then asks the user to confirm the rewrite.

## Implementation
Recipe documented; the migration script is on the to-do list. Initial mapping table lives in this TS until the script is written.

## Cross-references
- Bug log: `bug-logs/02-act.md` Bug-L1-1
- skill-improvements.md: P4-3
- Karpathy guideline: define verifiable success criteria — emit a reviewable skeleton, don't ask the agent to translate from scratch
