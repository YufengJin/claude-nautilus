---
ts_id: TS-023
slug: classify-shallow
title: (OBSOLETE) classify.py only scans top-level files; misses subdir signals
applies_to_tasks: [T06-classify]
symptom_signatures:
  - regex: 'classification:\s*plain'
  - regex: 'category:\s*plain'
  - regex: 'no benchmark signals found'
severity: obsolete
---

# TS-023: classify.py only scans top-level files (OBSOLETE)

## Status
**Obsolete as of the env-generator refactor.** `classify.py` has been deleted. Classification is now performed semantically by the `env-generator` agent itself (Step 7 of `agents/env-generator.md`), which reads README + every markdown file under the repo (excluding vendored dirs) — see Step 2 of the workflow. Subdir signals are covered by the `markdown_files` index that `render_base.py probe` writes to `<repo>/.nautilus/probe.json`.

## Original symptom
A repo that clearly contains benchmark code (e.g. RoboTwin's nested `RoboTwin/scripts/*` importing `sapien`) was classified as `plain` because the top-level `setup.py` didn't show a benchmark signal.

## Original root cause
The deleted `classify.py` walked only the immediate top of the repo. Strong benchmark signals frequently live in subdirectories: `<repo>/scripts/`, `<repo>/<pkg>/envs/`, etc.

## How the new pipeline avoids it
1. `render_base.py probe` walks the repo with `rglob` (capped at 200 files) and indexes every `.md/.rst` into `probe.json:markdown_files`.
2. The agent's Step 2 reads all of those markdowns, capturing the elevator pitch and "what this repo IS" sections.
3. Step 7 makes the verdict from prose understanding, not regex over deps.

If the new pipeline ever misclassifies a deeply nested repo, file a new TS recipe describing the README phrasing that confused the agent — do not resurrect the old grep-based classifier.

## Cross-references
- Replaced by: `agents/env-generator.md` Steps 2 + 7
- Removed file: `scripts/env-generator/classify.py`
- Original bug log: `harness-refactor/bug-logs/03-robotwin.md` Bug-L1-2
