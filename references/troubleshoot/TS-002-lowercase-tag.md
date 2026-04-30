---
ts_id: TS-002
slug: lowercase-tag
title: docker image tag must be lowercase (PEP 503-style slug)
applies_to_tasks: [T02-render-base, T04-build, T09-bench-extend, T10-bench-rebuild, T11-extend-docker]
symptom_signatures:
  - regex: 'invalid tag ".*": repository name must be lowercase'
  - regex: 'repository name must be lowercase'
severity: hard-fail
---

# TS-002: docker image tag must be lowercase

## Symptom
`docker compose build` exits immediately with:

```
invalid tag "LIBERO-upstream:local": repository name must be lowercase
```

Triggers on any upstream repo whose directory name has uppercase letters: LIBERO, ManiSkill3, DexterousHands, RoboTwin, ALOHA, Franka, etc.

## Root cause
Docker image repository names are restricted to `[a-z0-9._-]+`; any uppercase character is rejected by the daemon before build even begins. The original `render_base.py` substituted `{{PROJECT_NAME}}` with `repo.resolve().name` directly, preserving case.

## Fix
Lowercase + PEP-503-normalize the project name once, in a `_slug()` helper, and use the slugged value for every placeholder that ends up in a docker tag, container name, or compose service name.

## Implementation
Already enforced:

- `scripts/env-generator/render_base.py` line 214–215:
  ```python
  def _slug(name: str) -> str:
      return re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "app"
  ```
- Used at line 305–317 to derive `slug` and feed `{{PROJECT_NAME}}`, `{{SERVICE_NAME}}`, `{{IMAGE_NAME}}`, `{{CONTAINER_NAME}}` from the slug rather than the raw name.
- Mirrored in `scripts/policy-generator/extend_base_for_serve.py` line 28–30 (same `_slug()` definition) so the serve extension never re-introduces uppercase.
- The raw repo name is preserved separately for `{{PROJECT_TITLE}}` (line 314), which is only used in human-readable strings.

## Cross-references
- Bug log: `bug-logs/06-libero.md` Bug-L1-1
- skill-improvements.md: P0-2
- Karpathy guideline: define verifiable success criteria — runtime constraints (docker tag charset) must be encoded in code, not in agent prose
