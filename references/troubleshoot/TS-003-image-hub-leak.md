---
ts_id: TS-003
slug: image-hub-leak
title: rendered compose silently uses Hub image instead of local build
applies_to_tasks: [T02-render-base]
symptom_signatures:
  - regex: 'image:\s*\$\{IMAGE:-yufengjin/'
  - regex: 'compose file leaked Hub URL'
severity: hard-fail
---

# TS-003: rendered compose silently uses Hub image instead of local build

## Symptom
After `render_base`, the generated `docker/docker-compose.headless.yaml` contains:

```yaml
image: ${IMAGE:-yufengjin/<name>:latest}
```

instead of the documented `${IMAGE:-<slug>:local}`. Result: `docker compose up -d` (without `--build`) silently pulls the verified Hub image while the operator believes they are testing the from-scratch build. Even worse, `up --build` re-tags the new local image with `yufengjin/<name>:latest`, overwriting the previously-pulled official image so the user can't easily roll back.

## Root cause
The plugin-installed template at `templates/env-generator/docker-compose.headless.yaml.template` line 24 correctly says `${IMAGE:-{{PROJECT_NAME}}:local}`. The leak came from agents finding stale copies of templates (in development worktrees `/home/yjin/localdisk/...`, `/mnt/ssd2T/.../claude-nautilus/`) which had the Hub URL hand-edited in. Single-source-of-truth violation.

## Fix
1. After rendering each compose file, the script greps for `${IMAGE:-yufengjin/` and aborts if found.
2. Treat plugin-installed `templates/base/` as the only valid source; `TEMPLATES_DIR` must be derived from `__file__` (see TS-001).
3. `from-scratch` rendering must always end with `:local`. Verified Hub use is a **separate** Step 0 short-circuit, not a default in the rendered file.

## Implementation
Already enforced in `scripts/env-generator/render_base.py` line 333–352, function `_audit_rendered_compose`:

```python
def _audit_rendered_compose(text: str, out_name: str) -> None:
    bad = re.search(r"^\s*image:\s*\$\{IMAGE:-yufengjin/", text, re.MULTILINE)
    if bad:
        raise SystemExit(
            f"render_base.py: rendered {out_name} contains a Hub-namespaced "
            f"default image; from-scratch path must default to "
            f"`${{IMAGE:-<slug>:local}}`. See agents/env-generator.md meta-bug L1-0."
        )
```

Called from the render loop at line 452 for every generated compose file.

## Cross-references
- Bug log: `bug-logs/02-act.md` Bug-L1-0 META, `bug-logs/05-loco-mujoco.md` Bug-L2-0 META
- skill-improvements.md: P0-3
- Karpathy guideline: single source of truth — refuse to render two similar paths from different files
