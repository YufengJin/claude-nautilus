---
ts_id: TS-017
slug: package-aliases
title: common pyproject typos resolve to stub packages
applies_to_tasks: [T01-probe, T04-build, T10-bench-rebuild]
symptom_signatures:
  - regex: 'No module named .orbax\.checkpoint.'
  - regex: 'sklearn package is deprecated'
  - regex: 'pip install sklearn'
  - regex: 'orbax has no attribute'
severity: warn
data_files: [data/package-aliases.json]
---

# TS-017: common pyproject typos resolve to stub packages

## Symptom
A package "installs" but is missing the expected submodule:

```
>>> from orbax import checkpoint
ModuleNotFoundError: No module named 'orbax.checkpoint'
```

or the install prints a deprecation banner:

```
The sklearn PyPI package is deprecated, use scikit-learn instead.
```

## Root cause
Several common upstream pyproject / requirements typos point to stub or deprecated packages:

- `orbax` is a placeholder — the real Google library is `orbax-checkpoint`.
- `sklearn` is a deprecation stub — actual library is `scikit-learn`.
- `cv2`, `PIL`, `skimage`, `yaml` are import-names, not pip-names.

These typos compound because flax / scikit-learn / opencv-python often land transitively as well, masking the typo.

## Fix
Maintain an alias map (this TS's data file) and rewrite pyproject / requirements lines at probe time. Warn the user when a rewrite happens so they can upstream a fix.

## Implementation
[`data/package-aliases.json`](data/package-aliases.json) holds the map. The renderer should walk every dep source (pyproject.toml, requirements.txt, setup.py) at T01-probe and replace any key with its correct value, recording the substitution in `history.md`'s "Decisions" section.

## Cross-references
- Bug log: `bug-logs/05-loco-mujoco.md` Bug-L2-2
- skill-improvements.md: P2-1
- Karpathy guideline: define verifiable success criteria — alias map is a data table, not prose
