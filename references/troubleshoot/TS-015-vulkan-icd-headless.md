---
ts_id: TS-015
slug: vulkan-icd-headless
title: SAPIEN headless requires Vulkan ICD env + libvulkan1
applies_to_tasks: [T05-base-smoke, T12-smoke-l2]
symptom_signatures:
  - regex: 'WARNING.*Vulkan'
  - regex: 'Could not find Vulkan ICD'
  - regex: 'VK_ICD_FILENAMES'
  - regex: 'vulkaninfo: not found'
  - regex: 'failed to load vulkan'
severity: warn
---

# TS-015: SAPIEN headless requires Vulkan ICD env + libvulkan1

## Symptom
SAPIEN's headless renderer prints repeated WARNINGs about Vulkan availability and falls back to CPU rendering (or returns black frames):

```
WARNING: Vulkan not available; falling back to software rasterizer
Could not find Vulkan ICD
```

## Root cause
NVIDIA's container runtime mounts the GPU device but not the Vulkan ICD JSON file by default. Without `VK_ICD_FILENAMES` pointing at `nvidia_icd.json` and the `libvulkan1` userspace library installed, SAPIEN's renderer can't find the GPU. PYOPENGL_PLATFORM also needs `egl` for headless EGL contexts.

## Fix
Two changes:

1. Dockerfile: install Vulkan userspace and tools.
   ```dockerfile
   RUN apt-get update && apt-get install -y --no-install-recommends \
         libvulkan1 vulkan-tools && rm -rf /var/lib/apt/lists/*
   ```

2. compose: declare the env vars and request all driver capabilities.
   ```yaml
   environment:
     - NVIDIA_DRIVER_CAPABILITIES=all
     - PYOPENGL_PLATFORM=egl
     - VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/nvidia_icd.json
   ```

## Implementation
Renderer-side recipe. When T01-probe sees `sapien`, the env block goes into both compose files and the apt install goes into the Dockerfile. The `NVIDIA_DRIVER_CAPABILITIES=all` setting is required so the runtime mounts the Vulkan ICD into the container.

## Cross-references
- Bug log: `bug-logs/03-robotwin.md` Bug-L3-2
- skill-improvements.md: P3-3
- Karpathy guideline: surface assumptions about toolchain defaults — NVIDIA runtime defaults are conservative
