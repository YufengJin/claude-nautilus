---
ts_id: TS-028
slug: warning-scan
title: benchmark soft-deps detected via stderr WARNING scan
applies_to_tasks: [T12-smoke-l2, T13-smoke-l3]
symptom_signatures:
  - regex: 'WARNING.*not installed'
  - regex: 'WARNING.*Could not import'
  - regex: 'WARNING.*falling back'
  - regex: 'Some robots may not be available'
severity: warn
---

# TS-028: benchmark soft-deps detected via stderr WARNING scan

## Symptom
Smoke passes but key features silently disabled:

```
[robocasa WARNING] mimicgen environments not imported since mimicgen is not installed!
[robosuite WARNING] Could not import robosuite_models. Some robots may not be available.
```

Operator believes the environment is healthy because no exception is raised; downstream eval scripts fail because GR1 / kitchen robots can't be loaded.

## Root cause
Robotics packages widely use `try/except ImportError: warnings.warn(...)` to wrap optional submodules. Builds and imports succeed; only at use-time does the user discover the missing piece. Today's smoke runner ignores stderr.

## Fix
At T12 / T13 smoke time:

```bash
docker exec <container> python -c "import <pkg>" 2>&1 | \
  grep -iE "warning|could not import|not installed|failed to load"
```

Map matches against [`TS-013`](TS-013-soft-deps-warning.md)'s remediation table. Re-run install with the additional packages, rebuild, re-smoke.

## Implementation
This is the runner-side counterpart of TS-013. T12-smoke-l2 captures stderr, applies the regex set, and emits a `partial-degraded` status if any soft-dep is missing. The status is propagated to history.md.

## Cross-references
- Bug log: `bug-logs/07-robocasa.md` Bug-L2-2, Bug-L2-3
- skill-improvements.md: P4-5
- Related TS: TS-013
- Karpathy guideline: define verifiable success criteria — silent warnings must be promoted to actionable signals
