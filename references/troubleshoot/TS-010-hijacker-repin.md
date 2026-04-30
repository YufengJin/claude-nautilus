---
ts_id: TS-010
slug: hijacker-repin
title: lerobot/diffusers/transformers/peft re-resolve torch and numpy; pin in last layer
applies_to_tasks: [T04-build, T10-bench-rebuild, T12-smoke-l2]
symptom_signatures:
  - regex: 'AssertionError: numpy version must be'
  - regex: 'numpy\.__version__ ==.*assert'
  - regex: 'torch==2\.\d+\.\d+\b(?!\+cu)'
  - regex: 'torch.*was downgraded|torch.*was upgraded'
severity: hard-fail
data_files: [data/hijacker-packages.json]
---

# TS-010: hijacker packages silently re-resolve torch and numpy

## Symptom
Either build-time:

```
- torch==2.5.1+cu121
+ torch==2.7.1
```

after `uv pip install lerobot==0.3.3`, or runtime:

```
AssertionError: numpy version must be 2.2.5. Please install this version.
  File /workspace/<repo>/<pkg>/__init__.py line ...
```

The torch / numpy version that was carefully pinned earlier in the Dockerfile is silently replaced after a "hijacker" package installs.

## Root cause
uv is a global graph resolver, not a sequential installer. When an unpinned ML package (lerobot, diffusers, transformers, accelerate, peft, sentence-transformers) is installed, uv re-resolves the entire graph and picks the newest torch / numpy that satisfies the new constraint set — *replacing* the earlier `+cuXXX` wheel with a default-PyPI wheel. Robotics packages that hard-assert `numpy.__version__` in their `__init__.py` then crash at import.

## Fix
Three rules, all applied by the renderer:

1. **Hijackers go first**: install all hijacker packages near the top of the Dockerfile install section.
2. **Re-pin at the end**: append a final `RUN uv pip install <pkg>==<ver> ...` layer that re-asserts torch / numpy / scipy / numba versions, with `--extra-index-url` and `--index-strategy unsafe-best-match`.
3. **Detect repo-side asserts**: grep the cloned repo for `assert.*__version__\s*==` and fold those package names into the re-pin list automatically.

## Implementation
Recipe lives in this TS file plus [`data/hijacker-packages.json`](data/hijacker-packages.json) (lerobot, diffusers, transformers, accelerate, peft, sentence-transformers). Renderer logic is on the to-do list for the next env-generator pass.

## Cross-references
- Bug log: `bug-logs/07-robocasa.md` Bug-L1-1, Bug-L2-1
- skill-improvements.md: P1-5
- Karpathy guideline: order matters in installers; encode the dependency graph, not just the set
