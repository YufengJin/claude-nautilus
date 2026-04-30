---
ts_id: TS-027
slug: multi-source-deps
title: README vs setup.py vs conda_env.yaml disagree on versions
applies_to_tasks: [T01-probe]
symptom_signatures:
  - regex: 'Python\s+3\.\d+'
  - regex: 'mujoco\s+\d+\.\d+'
  - regex: 'multiple python_version sources'
severity: warn
---

# TS-027: README vs setup.py vs conda_env.yaml disagree

## Symptom
Probe finds the same fact (Python version, mujoco version, dm_control version) stated differently in different files:

| Field | conda_env.yaml | README |
|---|---|---|
| Python | 3.9 | 3.8.10 |
| mujoco | 2.3.3 | 2.3.7 |
| dm_control | 1.0.9 | 1.0.14 |

Without a clear policy, the renderer picks an arbitrary value and the operator can't audit why.

## Root cause
Research repos rarely have a CI step that re-asserts versions across all the docs, so README drifts from conda_env.yaml from setup.py. The maintainer fixes one and forgets the others.

## Fix
1. Probe greps each of (README.md, README.rst, pyproject.toml, setup.py, conda_env.yaml, .github/workflows/*) for the same canonical questions: Python version, torch version, mujoco version, dm_control version.
2. Build a side-by-side table, write it into `history.md`'s "Decisions" section.
3. Resolve conflicts by priority: **README > pyproject > setup.py > conda_env.yaml** (newest doc wins; conda_env tends to be stalest).
4. Record the chosen value AND the source in `probe.json`.

## Implementation
On the to-do list for the next env-generator pass. The history.md template should reserve a "Decisions" subsection so the resolved-from-conflict values are easy to audit.

## Cross-references
- Bug log: `bug-logs/02-act.md` Bug-L1-2
- skill-improvements.md: P4-4
- Karpathy guideline: define verifiable success criteria — explicit conflict resolution beats silent precedence
