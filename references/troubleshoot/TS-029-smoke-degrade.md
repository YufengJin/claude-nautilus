---
ts_id: TS-029
slug: smoke-degrade
title: smoke must support strict / partial-degraded / blocked grades
applies_to_tasks: [T05-base-smoke, T11-smoke-l1, T12-smoke-l2, T13-smoke-l3]
symptom_signatures:
  - regex: 'EOFError: EOF'
  - regex: 'sibling mount.*missing'
  - regex: 'IsaacGym not mounted'
  - regex: 'asset.*not found'
severity: info
---

# TS-029: smoke must support strict / partial-degraded / blocked

## Symptom
Several legitimately-healthy environments are reported as "failed" because the smoke runner treats every non-zero exit as fatal:

- LIBERO: main package import fails on `EOFError`, but every transitive dep imports fine.
- DexterousHands: `import bidexhands` fails because IsaacGym sibling-mount is absent (host tarball missing).
- RoboTwin: `import robocasa` succeeds but `robocasa.envs.kitchen` fails for missing assets.

Operators treat these as showstoppers and re-run the whole pipeline.

## Fix
Three explicit smoke grades:

| Grade | Definition | Action |
|---|---|---|
| `strict` | Main package + main entrypoint import succeeds within timeout | pass |
| `partial-degraded` | Main package fails (TS-021 / TS-016 / TS-014), transitive smokes pass | pass with note |
| `blocked` | User must do something (download asset, sibling-mount IsaacGym) before re-run | not-fail; surface required action |

All three count as non-failure for the orchestrator's status gate. `failed` is reserved for actual brokenness (build broken, runtime exception in pure-python deps).

## Implementation
On the to-do list. The grade is recorded in the run-log evidence section as `smoke_grade: strict | partial-degraded | blocked` and propagated to history.md with the reason text.

## Cross-references
- Bug log: `bug-logs/06-libero.md` Bug-L3-1, `bug-logs/04-dexteroushands.md` Bug-L3-1, `bug-logs/03-robotwin.md` Bug-L3-1
- skill-improvements.md: P4-6
- Related TS: TS-021, TS-016, TS-014
- Karpathy guideline: define verifiable success criteria — multiple grades beat single boolean
