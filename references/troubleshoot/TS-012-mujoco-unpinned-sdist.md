---
ts_id: TS-012
slug: mujoco-unpinned-sdist
title: requirements.txt 'mujoco' without pin selects sdist with MUJOCO_PATH check
applies_to_tasks: [T04-build, T12-smoke-l2]
symptom_signatures:
  - regex: 'RuntimeError: MUJOCO_PATH environment variable is not set'
  - regex: 'mujoco-py.*MUJOCO_PATH'
  - regex: 'mjpro\d+'
severity: hard-fail
---

# TS-012: requirements.txt 'mujoco' without pin selects sdist that requires MUJOCO_PATH

## Symptom
At build time, during `uv pip install -r requirements.txt`:

```
RuntimeError: MUJOCO_PATH environment variable is not set
```

The container has no native mujoco-py binary, so the sdist setup.py crashes.

## Root cause
A bare `mujoco` line in `requirements.txt` has no version constraint. uv may resolve it to a transitional version in the 2.1.x series whose `setup.py` still does the old mujoco-py-style `MUJOCO_PATH` check (it predates the manylinux wheel rollup at 2.3+). Without the wheel, install runs sdist; without `MUJOCO_PATH`, sdist aborts.

## Fix
Force a modern manylinux wheel by pinning a floor:

```dockerfile
RUN uv pip install "mujoco>=2.3,<3"
```

placed before the `pip install -r requirements.txt` so the requirements re-resolve onto an already-installed wheel.

## Implementation
The renderer should grep the repo for an unpinned `mujoco` (regex `^mujoco$` or `^mujoco\s*$`) in any requirements / setup file, and on match prepend the floor-pin install line. The simple pin is owned by this TS rather than a JSON data file — single line, single rule.

## Cross-references
- Bug log: `bug-logs/06-libero.md` Bug-L2-1
- skill-improvements.md: P3-5
- Karpathy guideline: define verifiable success criteria — mujoco wheel availability is verifiable; rely on it
