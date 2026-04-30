---
ts_id: TS-018
slug: import-name-map
title: PyPI name != Python import name; smoke must use the right name
applies_to_tasks: [T05-base-smoke, T12-smoke-l2]
symptom_signatures:
  - regex: 'No module named .mujoco_mjx.'
  - regex: 'No module named .opencv_python.'
  - regex: 'No module named .pillow.'
  - regex: 'No module named .pyyaml.'
severity: warn
data_files: [data/import-name-map.json]
---

# TS-018: PyPI name != Python import name

## Symptom
Smoke tests instructed to `import <pkg>` fail because the tester used the pip-name verbatim:

```
>>> import mujoco_mjx
ModuleNotFoundError: No module named 'mujoco_mjx'
```

Correct import is `import mujoco.mjx` (mjx is shipped as a submodule of `mujoco`).

## Root cause
Several common patterns in robotics ML:

- `mujoco-mjx` ships as `mujoco.mjx`.
- `opencv-python` and `opencv-python-headless` both import as `cv2`.
- `pillow` imports as `PIL`.
- `pyyaml` imports as `yaml`.
- `scikit-learn` imports as `sklearn`.
- `beautifulsoup4` imports as `bs4`.

PEP-503 normalization (hyphen → underscore) is **not** universally applied — package authors choose the import name independently of the pip name.

## Fix
At smoke-test generation time, look up each pip-name in the import-name map and emit `import <correct-name>` instead.

## Implementation
[`data/import-name-map.json`](data/import-name-map.json) holds the mapping. T05-base-smoke and T12-smoke-l2 should both consult this map when synthesizing their test commands; if a pip-name is in the map, use the value, else fall back to `pip-name.replace('-', '_')`.

## Cross-references
- Bug log: `bug-logs/05-loco-mujoco.md` Bug-L3-1
- skill-improvements.md: P2-2
- Karpathy guideline: define verifiable success criteria — encode lookup tables, don't recompute from rules
