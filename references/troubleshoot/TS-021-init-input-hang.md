---
ts_id: TS-021
slug: init-input-hang
title: upstream __init__.py calls input() or loads assets at import time
applies_to_tasks: [T05-base-smoke, T12-smoke-l2, T13-smoke-l3]
symptom_signatures:
  - regex: 'EOFError: EOF when reading a line'
  - regex: 'input\(\)'
  - regex: 'FileNotFoundError.*__init__\.py'
  - regex: 'sys\.stdin\.isatty'
severity: warn
---

# TS-021: upstream __init__.py is not import-safe

## Symptom
```
>>> from libero.libero import benchmark
EOFError: EOF when reading a line
```

or, with a TTY attached, the import hangs at:

```
Do you want to specify a custom dataset path?
```

RoboTwin variant: `FileNotFoundError: assets/objects/objaverse/list.json` because the module tries to load an asset on import.

## Root cause
Some upstream packages put `input()`, asset-loading, or other side effects at the top level of `__init__.py`. In a non-interactive container `input()` raises EOFError; with a TTY it hangs the smoke test indefinitely. This is an upstream bug, but the harness must handle it.

## Fix
Three-part recipe:

1. **Timeout the import**: wrap smoke `import` in `timeout 10s python -c "..."`. Anything that hangs > 10s is treated as not-import-safe.
2. **Degrade**: if the main package import fails, fall back to importing key transitive deps (e.g. for LIBERO: import robosuite, mujoco, bddl, robomimic). This still proves the environment is healthy.
3. **Document**: write a clear note in `history.md` and `install.md` saying the upstream package isn't import-safe, citing the line in the upstream `__init__.py`. Operators need this context to interpret the smoke output.

## Implementation
Smoke runners (T05, T12, T13) call `timeout 10s` and catch EOFError / TimeoutError specifically. The runner emits a `partial-degraded` status (see TS-029) rather than failing the task outright.

## Cross-references
- Bug log: `bug-logs/06-libero.md` Bug-L3-1, `bug-logs/03-robotwin.md` Bug-L3-1
- skill-improvements.md: P2-5
- Karpathy guideline: surface assumptions — upstream import is not always free
