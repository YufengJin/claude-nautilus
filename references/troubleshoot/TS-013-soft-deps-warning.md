---
ts_id: TS-013
slug: soft-deps-warning
title: 'soft optional' deps (robosuite_models, mimicgen) are de-facto required
applies_to_tasks: [T12-smoke-l2, T13-smoke-l3]
symptom_signatures:
  - regex: 'Could not import robosuite_models'
  - regex: 'mimicgen environments not imported'
  - regex: 'WARNING.*not installed'
  - regex: 'WARNING.*Could not import'
  - regex: 'WARNING.*failed to load'
severity: warn
---

# TS-013: 'soft optional' deps are de-facto required

## Symptom
At smoke / runtime, `import <pkg>` prints (but does not raise):

```
[robosuite WARNING] Could not import robosuite_models. Some robots may not be available.
[robocasa WARNING] mimicgen environments not imported since mimicgen is not installed!
```

Tests pass but specific robot configs (GR1, H1, kitchen tasks) silently fail later.

## Root cause
Robotics packages frequently wrap optional submodule imports in `try/except` and emit a WARNING rather than a `pip install`-time failure. This makes the package "install" cleanly but fail at use-time. For benchmark workflows the optional deps are de-facto mandatory.

## Fix
1. After build, `docker exec ... python -c "import <pkg>" 2>&1 | grep -iE "WARNING|not installed|failed to load|could not import"` to enumerate gaps.
2. Map each warning to its remediation (e.g. `robosuite_models` → `git+https://github.com/ARISE-Initiative/robosuite_models.git`).
3. Add the remediation install lines as a Dockerfile patch and rebuild.

## Implementation
Ownership is on the benchmark-generator (T08, T09). At T12-smoke-l2, the runner captures stderr and applies regex matches from this TS. The mapping table (warning regex → install command) lives in this TS file and grows as we observe more cases:

| Warning regex | Install line |
|---|---|
| `Could not import robosuite_models` | `uv pip install git+https://github.com/ARISE-Initiative/robosuite_models.git` |
| `mimicgen environments not imported` | `uv pip install git+https://github.com/NVlabs/mimicgen.git` |

## Cross-references
- Bug log: `bug-logs/07-robocasa.md` Bug-L2-2, Bug-L2-3
- skill-improvements.md: P3-6, P4-5
- Karpathy guideline: define verifiable success criteria — WARNING is a signal, not noise
