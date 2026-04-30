---
ts_id: TS-014
slug: sapien-physx-mount
title: SAPIEN downloads physx GPU binary at runtime; mount /root/.sapien
applies_to_tasks: [T05-base-smoke, T12-smoke-l2, T13-smoke-l3]
symptom_signatures:
  - regex: 'sapien.*Downloading.*physx'
  - regex: '/root/\.sapien'
  - regex: 'PhysX.*not found'
  - regex: 'sapien\.core\..*physx'
severity: warn
---

# TS-014: SAPIEN runtime physx download → mount /root/.sapien

## Symptom
First-time `import sapien` triggers a multi-hundred-megabyte download:

```
sapien: Downloading physx_gpu_5.4.2.tar.gz to /root/.sapien/...
```

If the container exits before the download completes, every subsequent run repeats it. CI / smoke tests appear to "hang" while sapien fetches.

## Root cause
SAPIEN packages a CPU-side wheel via PyPI but downloads the GPU PhysX binary on first import to keep the wheel small. The cache lives at `/root/.sapien/` and is wiped when the container is recreated.

## Fix
Mount a host directory for the cache so it persists across container recreations:

```yaml
# docker-compose.headless.yaml
services:
  <slug>:
    volumes:
      - ${HOME}/.cache/sapien:/root/.sapien
```

Pre-warm the cache on the host once (run `python -c "import sapien"` inside the container with the mount active and let it complete) and every subsequent run is offline.

## Implementation
Renderer-side recipe. When T01-probe sees `sapien` in deps, T02 should add the volume mount to all generated compose files. Headless and X11 templates both need the mount.

## Cross-references
- Bug log: `bug-logs/01-maniskill3.md` Bug-L3-1
- skill-improvements.md: P3-2
- Karpathy guideline: surface assumptions — runtime downloads inside containers are network + state side effects
