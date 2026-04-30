---
ts_id: TS-019
slug: importlib-metadata
title: smoke test must use importlib.metadata.version, not pkg.__version__
applies_to_tasks: [T05-base-smoke, T12-smoke-l2]
symptom_signatures:
  - regex: 'AttributeError: module .\w+. has no attribute .__version__.'
  - regex: 'module .dm_control. has no attribute .__version__.'
  - regex: 'AttributeError.*__version__'
severity: warn
---

# TS-019: smoke must use importlib.metadata.version

## Symptom
A smoke that worked for one package fails for another with the same recipe:

```
>>> import dm_control; print(dm_control.__version__)
AttributeError: module 'dm_control' has no attribute '__version__'
```

## Root cause
`pkg.__version__` is a convention, not a requirement. dm_control, parts of robosuite, older mujoco wheels, and many research packages don't expose `__version__` at all. Versions still exist in the wheel metadata; they're reachable via `importlib.metadata.version("<pkg>")`.

## Fix
Use the standard-library function:

```python
from importlib.metadata import version
print("<pkg>", version("<pkg-pypi-name>"))
```

Note that `version()` takes the **PyPI name**, not the import name (e.g. `version("dm-control")`, not `version("dm_control")`).

## Implementation
Smoke template generators (T05, T12) should always emit `importlib.metadata.version()` for version printing. Reserve `pkg.__version__` only for cases where the pip-name → import-name lookup (TS-018) is also doing custom work.

## Cross-references
- Bug log: `bug-logs/02-act.md` Bug-L3-1
- skill-improvements.md: P2-3
- Karpathy guideline: surface assumptions — `__version__` is convention, metadata is contract
