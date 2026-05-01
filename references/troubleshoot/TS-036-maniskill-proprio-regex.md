---
ts_id: TS-036
slug: maniskill-proprio-regex
title: BENCHMARK_PROPRIO_REGEX["maniskill"] included extra.* (task-specific) → cross-task verify fails
applies_to_tasks: [T13-smoke-l3, T15-spec-capture]
symptom_signatures:
  - regex: 'cross-task verify failed.*maniskill'
  - regex: 'extra\.(is_grasped|tcp_pose|goal_pos|obj_pose|tcp_to_obj_pos)'
  - regex: 'PickCube.*PushCube.*disagree'
severity: warn
---

# TS-036: ManiSkill cross-task spec verify fails because extra.* is task-specific

## Symptom
`scripts/benchmark-generator/capture_spec.py --benchmark-name maniskill
--verify-make-expr "<other-task>"` exits non-zero with a diff that lists
keys like `extra.is_grasped`, `extra.tcp_pose`, `extra.goal_pos`,
`extra.obj_pose`, `extra.tcp_to_obj_pos` as differing between PickCube-v1
and any other task. The `agent.*` proprio fields agree; only the `extra.*`
fields disagree.

## Root cause
The original `BENCHMARK_PROPRIO_REGEX["maniskill"]` was:

```python
"maniskill": r"^(agent|extra|sensor_data)\."
```

ManiSkill envs distinguish three categories of obs keys:
- `agent.*` — robot proprio (qpos, qvel, joint positions). Task-invariant.
- `sensor_data.*` — cameras / depth / segmentation. Task-invariant.
- `extra.*` — **task-conditioned** quantities (object poses, goal positions,
  TCP-to-object distances, success flags). These vary across tasks by
  design — they are exactly the things capture_spec is supposed to drop
  into `dropped_task_specific_keys`.

Including `extra.*` in the proprio include-regex caused capture_spec to
treat task-specific keys as part of the policy interface, breaking
cross-task agreement.

## Fix
Tighten the regex:

```python
"maniskill": r"^(agent|sensor_data)\."
```

After this, `extra.*` keys land in `dropped_task_specific_keys` (where
they belong) and PickCube ↔ PushCube cross-verify converges.

## Implementation
Already enforced (2026-04-30) in:
- `scripts/benchmark-generator/capture_spec.py:67` (with comment block citing this TS)

## Cross-references
- bugs.md: P1 #6
- bug-logs/01-maniskill3.md (case 1a benchmark-generator's manual `--include-keys-regex` override)
- TS-013 (soft-deps warn) — sibling category of "fields that look like proprio but aren't"
