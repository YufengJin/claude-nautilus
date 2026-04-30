---
ts_id: TS-006
slug: cuda-tag-dynamic
title: NVIDIA cuda image tag scheme changed at 12.4 (cudnn no digit)
applies_to_tasks: [T02-render-base, T04-build]
symptom_signatures:
  - regex: 'nvidia/cuda:12\.\d+\.\d+-cudnn\d+-.*not found'
  - regex: 'manifest for nvidia/cuda:.*not found'
  - regex: 'pull access denied for nvidia/cuda'
  - regex: '12\.4\.0-cudnn9'
severity: hard-fail
---

# TS-006: NVIDIA cuda image tag scheme changed at 12.4

## Symptom
Build aborts on `FROM nvidia/cuda:...`:

```
nvidia/cuda:12.4.0-cudnn9-runtime-ubuntu22.04 not found
```

The tag was synthesized by an old rule "CUDA 11.x → cudnn8; 12.x → cudnn9; patch 0". This rule was correct for 12.0–12.3 but breaks at 12.4 onward.

## Root cause
Starting with CUDA 12.4, NVIDIA dropped the digit suffix from the cudnn segment (`-cudnn-` not `-cudnn9-`) and ships patch `.1` instead of `.0` for the runtime / devel variants. Hardcoded synthesis rules can't keep up.

## Fix
1. Resolve the cuda tag dynamically against Docker Hub's tag listing for `nvidia/cuda`, with caching to avoid hammering the API.
2. Fall back to a static table of human-verified tags (`KNOWN_CUDA_TAGS`) if the API is unreachable.
3. Record `cuda_tag_source` in `probe.json` (`hub-api | static-table | synthesized`) so downstream tasks can audit how the tag was selected.

## Implementation
Already enforced in `scripts/env-generator/render_base.py`:

- Line 253–297, function `_resolve_cuda_tag(cuda_minor, variant, ubuntu)` — queries Hub API, falls back to static table, synthesizes only as last resort.
- Line 227–235 — caches results at `~/.cache/nautilus/cuda_tags_<minor>.json` for 30 days.
- Line 297–298 — stores the chosen `tag` and `source` on the probe object for `probe.json` emission.
- Line 369 — surfaces the source in human-readable summary output.

## Cross-references
- Bug log: `bug-logs/05-loco-mujoco.md` Bug-L1-3, `bug-logs/01-maniskill3.md` Bug-L1-1
- skill-improvements.md: P1-1
- Karpathy guideline: prefer probing real state over re-implementing vendor naming rules
