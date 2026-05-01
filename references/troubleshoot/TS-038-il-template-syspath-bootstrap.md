---
ts_id: TS-038
slug: il-template-syspath-bootstrap
title: ModuleNotFoundError when run_demo.py / run_eval.py launch from scripts/ subdir
applies_to_tasks: [T08-il-templates, T13-smoke-l3]
symptom_signatures:
  - regex: "ModuleNotFoundError.*No module named .libero"
  - regex: "ModuleNotFoundError.*No module named .robocasa"
  - regex: "ModuleNotFoundError.*No module named .robosuite"
  - regex: 'No module named .{{PROJECT_NAME}}'
severity: warn
---

# TS-038: IL template missing sys.path bootstrap → ModuleNotFoundError on nested-pkg layouts

## Symptom
Inside the benchmark container, running

```
python /workspace/<repo>/scripts/run_demo.py
python /workspace/<repo>/scripts/run_eval.py
```

fails immediately with:

```
ModuleNotFoundError: No module named 'libero'
ModuleNotFoundError: No module named 'robocasa'
ModuleNotFoundError: No module named 'robosuite'
```

…even though the editable install (`uv pip install -e .`) ran successfully
and `python -c "import libero"` from `/workspace/<repo>/` would work.

Triggers strongly on **nested-package layouts** like LIBERO's
`<repo>/libero/<libero-pkg>/...` where the editable install registers the
inner package, not the outer wrapper.

## Root cause
When `python /workspace/<repo>/scripts/run_demo.py` runs, Python sets
`sys.path[0]` to the **directory of the script** (i.e. `/workspace/<repo>/scripts/`),
not the repo root. The nested-pkg layout means the importable `libero`
package is at `/workspace/<repo>/libero/`, which is not on the path.

The editable install (`pip install -e .` / `uv pip install -e .`) does
register the package via `.pth` or `egg-info` so `python -c "import libero"`
works from any CWD — but only when the venv's site-packages is consulted.
Some venv configurations (especially `uv` + `--no-install-project`) skip
the editable install of the project itself, leaving the package only
discoverable via the repo root being on `sys.path`.

## Fix
Add a `sys.path` bootstrap to the top of every template that runs as
`python <repo>/scripts/<file>.py`:

```python
import sys
from pathlib import Path

# Insert <repo> root into sys.path so `import <pkg>` works whether the
# editable install registered the project or not.
_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
```

Place it **before** any project-specific imports, after the stdlib import
block. Idempotent (the `if not in sys.path` guard).

## Implementation
Already enforced (2026-04-30) in:
- `templates/benchmark-generator/scripts/run_demo.py.template` (lines 38-47)
- `templates/benchmark-generator/scripts/run_eval.py.il.template` (lines 48-57)

Verified by simulating the LIBERO layout (`/tmp/<repo>/libero/__init__.py`
+ `/tmp/<repo>/scripts/run.py`): without the bootstrap, `import libero`
fails with `ModuleNotFoundError`; with the bootstrap, it succeeds.

## Cross-references
- bugs.md: P2 #9
- bug-logs/02-libero.md (case 2 benchmark-generator's manual `_REPO_ROOT` patch)
- TS-022 (entrypoint editable install race) — sibling bug in the same family
