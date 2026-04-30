---
ts_id: TS-008
slug: pkg-resources-removed
title: setuptools >= 81 removed pkg_resources; pin <81 for legacy users
applies_to_tasks: [T04-build, T05-base-smoke, T10-bench-rebuild, T12-smoke-l2]
symptom_signatures:
  - regex: 'No module named .pkg_resources.'
  - regex: 'pkg_resources is deprecated'
  - regex: 'import pkg_resources'
severity: hard-fail
data_files: [data/pkg-resources-users.json]
---

# TS-008: setuptools >= 81 removed pkg_resources

## Symptom
At smoke time:

```
>>> import sapien
ModuleNotFoundError: No module named 'pkg_resources'
```

Build had no errors — the failure surfaces only when an old package (sapien, old mujoco-py, parts of robosuite) tries `import pkg_resources` at runtime.

## Root cause
`setuptools>=81` (released 2025-Q3) finally followed through on the years-long deprecation and **removed** the bundled `pkg_resources` module. Older robotics packages still `import pkg_resources` directly in their `__init__.py`, so any environment with the new setuptools breaks them at import.

## Fix
Pin `setuptools` to a version that still ships `pkg_resources`:

```dockerfile
RUN uv pip install "setuptools>=62.3,<81" --index-strategy unsafe-best-match
```

Place this **before** any other `pip install` so subsequent installs don't pull a newer setuptools transitively.

## Implementation
Recipe is on the orchestrator side, not yet baked into the template. When the probe (T01) detects any package from `data/pkg-resources-users.json` in the dependency text, the renderer should prepend the `setuptools<81` install line at the top of the install block.

The known-affected list is in [`data/pkg-resources-users.json`](data/pkg-resources-users.json) — currently sapien, mujoco-py legacy, parts of robosuite — and grows as we observe more cases.

## Cross-references
- Bug log: `bug-logs/01-maniskill3.md` Bug-L2-1, `bug-logs/03-robotwin.md` Bug-L2-1
- skill-improvements.md: P1-3
- Karpathy guideline: define verifiable success criteria (smoke must catch missing `pkg_resources`)
