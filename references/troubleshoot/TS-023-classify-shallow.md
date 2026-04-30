---
ts_id: TS-023
slug: classify-shallow
title: classify.py only scans top-level files; misses subdir signals
applies_to_tasks: [T06-classify]
symptom_signatures:
  - regex: 'classification:\s*plain'
  - regex: 'category:\s*plain'
  - regex: 'no benchmark signals found'
severity: warn
---

# TS-023: classify.py only scans top-level files

## Symptom
A repo that clearly contains benchmark code (e.g. RoboTwin's nested `RoboTwin/scripts/*` importing `sapien`) is classified as `plain` because the top-level `setup.py` doesn't show a benchmark signal.

## Root cause
The original `classify.py` walked only the immediate top of the repo. Strong benchmark signals frequently live in subdirectories: `<repo>/scripts/`, `<repo>/<pkg>/envs/`, etc.

## Fix
Use `git ls-files` (or a recursive `pathlib.Path.rglob`) and grep across the entire repo for benchmark-suite imports:

```bash
git ls-files | xargs grep -l "import sapien\|import mani_skill\|import libero\|import robocasa\|import robosuite\|from isaacgym\|import mujoco_mjx\|from mujoco import mjx"
```

Record the matched file paths in `history.md` so operators can audit the classification.

## Implementation
On the to-do list. The new T06-classify task should call into this updated logic. Output should include "matched signal paths" alongside the classification verdict.

## Cross-references
- Bug log: `bug-logs/03-robotwin.md` Bug-L1-2
- skill-improvements.md: P4-1
- Karpathy guideline: surface assumptions — top-level scanning is incomplete for nested research projects
