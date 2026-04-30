---
ts_id: TS-005
slug: unsafe-best-match
title: uv multi-index resolver requires --index-strategy unsafe-best-match
applies_to_tasks: [T04-build, T10-bench-rebuild]
symptom_signatures:
  - regex: '× No solution found.*packaging=='
  - regex: 'was found on https://download\.pytorch\.org/whl/'
  - regex: 'first-index-wins'
  - regex: 'A compatible version may be available on a subsequent index'
severity: hard-fail
---

# TS-005: uv multi-index resolver requires --index-strategy unsafe-best-match

## Symptom
`docker compose build` aborts at the `uv pip install` layer:

```
× No solution found when resolving dependencies:
╰─▶ Because there is no version of packaging==23.0 and you require
    packaging==23.0, we can conclude that your requirements are
    unsatisfiable.

    hint: `packaging` was found on https://download.pytorch.org/whl/cu118,
    but not at the requested version (packaging==23.0). A compatible
    version may be available on a subsequent index ...
```

## Root cause
uv defaults to `first-index-wins` to defeat dependency-confusion attacks: once a package name appears on the first index (`--extra-index-url https://download.pytorch.org/whl/cuXXX`), uv refuses to look at any other index for *any* version of that package. PyTorch's wheel index re-publishes a small set of common deps (packaging, typing-extensions, setuptools, etc.) at frozen versions; this collides with project requirements that pin to PyPI versions.

## Fix
Add `--index-strategy unsafe-best-match` to every `uv pip install` / `uv sync` line. With this flag, uv considers every configured index and picks the version that satisfies the constraints, regardless of which index it lives on.

## Implementation
Already enforced in `templates/env-generator/Dockerfile.template`:

- Line 78 (the `uv sync --frozen` line) and lines 82, 86, 90, 91 (commented alternative install blocks) all carry `--index-strategy unsafe-best-match`.
- Lines 59 + 68 in the template comments document the rationale, ensuring downstream operators don't strip the flag.

The template is the only source of these install lines; `render_base.py` does not synthesize new install commands.

## Cross-references
- Bug log: `bug-logs/02-act.md` Bug-L2-1
- skill-improvements.md: P0-5
- Karpathy guideline: surface assumptions about toolchain defaults (uv's first-index-wins default)
