---
ts_id: TS-001
slug: template-path
title: render_base.py template path missing 'base/' subdirectory
applies_to_tasks: [T02-render-base]
symptom_signatures:
  - regex: 'template .*Dockerfile\.template missing'
  - regex: 'TEMPLATES_DIR not found'
  - regex: 'templates/env-generator/Dockerfile\.template'
severity: hard-fail
---

# TS-001: render_base.py template path missing 'base/' subdirectory

## Symptom
`render_base.py` aborts at startup with:

```
error: template /home/yjin/.claude/plugins/cache/nautilus/nautilus/0.1.0/templates/env-generator/Dockerfile.template missing
```

Hit on 3 / 7 phase-A repos (act, loco-mujoco, DexterousHands). Each time agent fell back to manually copying templates, bypassing the script's probe + audit logic.

## Root cause
The script computed `SCRIPT_DIR.parent / "templates"`, but the templates actually live in `templates/env-generator/` (note the `base/` subdir). The script also tried multiple hardcoded development-tree fallbacks (`/mnt/ssd2T/yjin/claude-nautilus/`, `/home/yjin/localdisk/...`), making the failure mode dependent on which workspace the operator was sitting in.

## Fix
1. Resolve `TEMPLATES_DIR` deterministically from `__file__`.
2. Append the `base/` subdirectory.
3. Fail fast with a clear error if the directory is absent.
4. Forbid any external hardcoded absolute path.

## Implementation
Already enforced in `scripts/env-generator/render_base.py` line 58–63:

```python
TEMPLATES_DIR = SCRIPT_DIR.parent / "templates" / "base"
if not TEMPLATES_DIR.is_dir():
    raise SystemExit(
        f"render_base.py: TEMPLATES_DIR not found: {TEMPLATES_DIR}\n"
        ...
    )
```

The `assert` runs at import time so any caller (orchestrator, `run_task.py`, or a sub-agent) that imports `render_base` gets the failure immediately, not deep inside `render_file()`.

## Cross-references
- Bug log: `bug-logs/02-act.md` Bug-L1-1, `bug-logs/05-loco-mujoco.md` Bug-L1-1, `bug-logs/04-dexteroushands.md` Bug-L1-1
- skill-improvements.md: P0-1
- Karpathy guideline: surface assumptions about toolchain defaults (no hidden absolute paths)
