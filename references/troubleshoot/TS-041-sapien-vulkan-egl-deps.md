---
ts_id: TS-041
slug: sapien-vulkan-egl-deps
title: SAPIEN Vulkan needs libegl1/libegl-mesa0/libosmesa6 to negotiate NVIDIA ICD
applies_to_tasks: [T05-base-smoke, T12-smoke-l2, T13-smoke-l3]
symptom_signatures:
  - regex: 'svulkan2.*Your GPU driver does not support Vulkan'
  - regex: 'vk::createInstanceUnique: ErrorIncompatibleDriver'
  - regex: 'Failed to find a supported physical device "cuda:0"'
  - regex: 'loader_scanned_icd_add: Could not get .vkCreateInstance.'
severity: error
---

# TS-041: SAPIEN Vulkan needs libegl1/libegl-mesa0/libosmesa6

## Symptom

After installing `libvulkan1 vulkan-tools mesa-vulkan-drivers` (TS-015) and
COPYing `nvidia_icd.json` + `nvidia_layers.json`, SAPIEN env construction
still fails with one of:

```
[svulkan2] [error] Your GPU driver does not support Vulkan.
RuntimeError: vk::createInstanceUnique: ErrorIncompatibleDriver
RuntimeError: Failed to find a supported physical device "cuda:0"
```

`vulkaninfo` reports only `llvmpipe` (CPU software rasterizer), never the
NVIDIA GPU, even with `NVIDIA_DRIVER_CAPABILITIES=all` and
`capabilities: [gpu, compute, utility, graphics, display, video]` in compose.

A direct dlopen test confirms the NVIDIA ICD's negotiation function returns
`VK_ERROR_INCOMPATIBLE_DRIVER (-3)` for interface version 7, so the loader
silently skips it:

```c
PFN_negot neg = dlsym(libGLX_nvidia, "vk_icdNegotiateLoaderICDInterfaceVersion");
unsigned int ver = 7;
neg(&ver);  // returns -3 in broken setup, 0 in working setup
```

## Root cause

`libGLX_nvidia.so.0` (mounted from the host into the container by the NVIDIA
container runtime) loads its dependencies dynamically at the moment
`vk_icdNegotiateLoaderICDInterfaceVersion` is called — specifically the EGL
userspace stack (`libegl1`, `libegl-mesa0`) and the OS-level off-screen
mesa renderer (`libosmesa6`). When those packages are missing, the negotiation
internally fails and returns `VK_ERROR_INCOMPATIBLE_DRIVER`. Because the
loader treats `-3` as "this ICD does not match this driver" rather than a
hard error, the NVIDIA ICD disappears from the device list and only `lvp`
remains, breaking `sapien.Device("cuda")`.

The libs were installed in the older NVIDIA `cudagl` images by default, which
is why the ManiSkill case-study image worked. On the leaner `cuda:*-runtime`
base they are absent.

## Fix

Add to the Dockerfile's `--needs-vulkan` apt block, alongside `libvulkan1`
and `mesa-vulkan-drivers`:

```dockerfile
RUN apt-get update && apt-get install -y --no-install-recommends \
    libvulkan1 vulkan-tools libvulkan-dev mesa-vulkan-drivers \
    libegl1 libegl-mesa0 libosmesa6 \
    && rm -rf /var/lib/apt/lists/*
```

Compose-side: in addition to `NVIDIA_DRIVER_CAPABILITIES=all`, request the
graphics caps explicitly (otherwise compose strips them from the device
mount):

```yaml
deploy:
  resources:
    reservations:
      devices:
        - driver: nvidia
          count: all
          capabilities: [gpu, compute, utility, graphics, display, video]
```

Do NOT set `VK_ICD_FILENAMES` in compose — forcing a single ICD (e.g.
`/usr/share/vulkan/icd.d/nvidia_icd.json`) bypasses the loader's natural
multi-ICD search and makes the negotiation failure fatal instead of
recoverable.

## Implementation

`scripts/benchmark-generator/extend_base.py --needs-vulkan` block now
includes `libegl1 libegl-mesa0 libosmesa6`. Compose extension is left to
the env-generator base since it lives outside the benchmark skill's anchor.

## Cross-references

- TS-014: SAPIEN PhysX warm-up (separate issue, both required for ManiSkill)
- TS-015: original Vulkan ICD recipe (covered loader+ICD JSON, missed EGL)
- bug log: `logs/1a-maniskill3-bench-gen.md` (smoking gun: dlopen test
  showed `negotiate(7) = -3` in broken image, `0` in working image — same
  binary)
