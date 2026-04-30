---
ts_id: TS-030
slug: dual-signal-classification
title: 'imports mujoco' alone is not a benchmark signal; require dual signals
applies_to_tasks: [T06-classify]
symptom_signatures:
  - regex: 'classification:\s*benchmark'
  - regex: 'misclassif(y|ied)'
  - regex: 'imports mujoco.*benchmark'
severity: warn
---

# TS-030: dual-signal classification

## Symptom
The `act` repository (a research IL policy with embedded mujoco/dm_control sim for evaluation) is classified as `benchmark`. The classifier's table says "imports mujoco → benchmark", and that single signal fires.

Same misclassification expected for: lerobot, diffusion_policy, openpi, and any "policy with embedded sim" research project.

## Root cause
The classifier uses single-signal rules. Bare `mujoco` / `dm_control` import only proves a sim is present, not that the project's purpose is to expose a benchmark. Many IL research projects use a sim purely as an offline evaluator for the policy they trained.

## Fix
Two-tier classification:

1. **Strong benchmark signals** (any one wins):
   `mani_skill`, `libero`, `robocasa`, `robosuite`, `isaacgym`, `mujoco-mjx`, `brax`, `dm_control.suite` (when used standalone).

2. **Weak benchmark signals** (need corroboration):
   Bare `mujoco` or `dm_control` AND no IL/RL training entrypoint (`policy.py`, `train_*.py`, `imitate_*.py`). If the entrypoint exists, classify as `policy with embedded sim` and route to policy-generator.

3. Record the matching signal paths in `history.md`.

## Implementation
On the to-do list for T06-classify. The classifier should output both the verdict and the matched signal list so operators can audit.

## Cross-references
- Bug log: `bug-logs/02-act.md` Bug-L3-2
- skill-improvements.md: P4-1
- Related TS: TS-023
- Karpathy guideline: surface assumptions — single signals are over-confident; require corroboration
