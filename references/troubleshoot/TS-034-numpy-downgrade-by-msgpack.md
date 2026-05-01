---
ts_id: TS-034
slug: numpy-downgrade-by-msgpack
title: policy_websocket → msgpack silently downgrades numpy and breaks numpy>=2.x repos
applies_to_tasks: [T09-bench-extend, T10-bench-rebuild, T12-smoke-l2]
symptom_signatures:
  - regex: 'ImportError.*numpy.*1\.26'
  - regex: 'AttributeError.*numpy.*has no attribute'
  - regex: 'compiled using NumPy 1\.x cannot be run'
  - regex: 'numpy\.dtype size changed'
severity: hard-fail
---

# TS-034: numpy gets silently downgraded by policy_websocket → msgpack

## Symptom
After benchmark-generator extends a base image (`--is-il`) with
`policy_websocket`, importing the target benchmark fails with one of:

```
A module that was compiled using NumPy 1.x cannot be run in NumPy 2.x
ImportError: numpy.core.multiarray failed to import
AttributeError: module 'numpy' has no attribute 'float'
```

Triggers on any base image whose project pins `numpy>=2.0` (robocasa pins
`numpy==2.2.5`; ManiSkill3 + many recent releases do too). The `policy_websocket`
extend layer ostensibly only adds one wire-protocol package — but its transitive
deps include `msgpack`, whose pre-built wheel matrix often resolves to an
older numpy (1.26.x) at install time, silently downgrading the venv.

## Root cause
`uv pip install git+...policy_websocket` does not pass `--no-deps`, so
`msgpack` (and possibly `websockets`, `pydantic`, etc.) are pulled in fresh.
`msgpack`'s sdist falls back to a numpy version that's older than what the
base image had. Without an explicit reassert step, the next layer or
container runtime hits `import` with the wrong numpy.

## Fix
In `extend_base.py`, wrap the `policy_websocket` install with a
freeze-and-reassert pair:

```python
if flags.is_il:
    block.append(
        '# Capture base numpy version BEFORE policy_websocket install\n'
        'RUN python -c "import numpy; print(numpy.__version__)" '
        '> /tmp/numpy.frozen 2>/dev/null || true\n'
        f'RUN uv pip install {POLICY_WEBSOCKET_GIT_URL}\n'
        '# Reassert original numpy — undoes any silent downgrade\n'
        'RUN _NP=$(cat /tmp/numpy.frozen 2>/dev/null) && \\\n'
        '    if [ -n "$_NP" ]; then \\\n'
        '        uv pip install --force-reinstall "numpy==$_NP" '
        '--index-strategy unsafe-best-match; \\\n'
        '    fi && rm -f /tmp/numpy.frozen')
```

This dynamically captures whatever numpy the base resolved (could be 2.2.5
for robocasa, 2.3.x for ManiSkill, 1.26.x for legacy stacks) and restores it
after policy_websocket's transitive resolution.

## Implementation
Already enforced (2026-04-30) in:
- `scripts/benchmark-generator/extend_base.py` (≈ lines 99-115)

## Cross-references
- bugs.md: P1 #4
- bug-logs/01-robocasa.md (case 1b agent's manual `RUN uv pip install "numpy==2.2.5"` patch — now generic in extend_base.py)
- TS-010 (lerobot/diffusers re-resolving torch+numpy) — same family of "transitive deps re-pin numpy" bugs
