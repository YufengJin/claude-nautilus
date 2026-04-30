---
ts_id: TS-020
slug: uv-pip-show
title: uv-managed venv has no 'pip' binary; use 'uv pip' or 'python -m pip'
applies_to_tasks: [T05-base-smoke, T12-smoke-l2]
symptom_signatures:
  - regex: 'pip: command not found'
  - regex: 'bash:.*pip:'
  - regex: 'pip: not found'
severity: warn
---

# TS-020: uv-managed venv has no 'pip' binary

## Symptom
```
$ docker exec <container> bash -c "pip show robocasa"
bash: line 3: pip: command not found
```

## Root cause
`uv venv /opt/venv` does not install a standalone `pip` executable — only `uv pip` and `python -m pip` work. Smoke recipes copy-pasted from older docs use bare `pip`.

## Fix
Use one of:

- `uv pip show <pkg>` (preferred when `uv` is on PATH)
- `python -m pip show <pkg>` (universal fallback)

Optionally `RUN uv pip install pip` in the Dockerfile to satisfy muscle memory; this adds ~7 MB to the image.

## Implementation
Smoke generator templates and README templates should default to `uv pip` everywhere. The base Dockerfile template should *not* install standalone pip — keep image lean and let users explicitly opt in.

## Cross-references
- Bug log: `bug-logs/07-robocasa.md` Bug-L3-1
- skill-improvements.md: P2-4
- Karpathy guideline: surface assumptions — uv venv != cpython venv exactly
