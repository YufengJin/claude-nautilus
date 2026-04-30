---
ts_id: TS-009
slug: arch-list-cpp-extension
title: TORCH_CUDA_ARCH_LIST must be set when building CUDA cpp_extension packages
applies_to_tasks: [T04-build, T10-bench-rebuild]
symptom_signatures:
  - regex: 'IndexError: list index out of range.*_get_cuda_arch_flags'
  - regex: 'No CUDA architectures.*nvcc'
  - regex: 'TORCH_CUDA_ARCH_LIST'
  - regex: 'unsupported gpu architecture'
severity: hard-fail
data_files: [data/cpp-extension-packages.json]
---

# TS-009: TORCH_CUDA_ARCH_LIST must be set for CUDA cpp_extension builds

## Symptom
Build fails inside `torch.utils.cpp_extension` while compiling a CUDA kernel:

```
IndexError: list index out of range
  File ".../torch/utils/cpp_extension.py", line ..., in _get_cuda_arch_flags
```

Triggered by curobo, flash-attn, apex, xformers, bitsandbytes, mamba-ssm, causal-conv1d, etc. — any package that runs nvcc during `pip install`.

## Root cause
`torch.utils.cpp_extension._get_cuda_arch_flags` queries `torch.cuda.get_device_capability()` at build time. Inside docker build with no GPU exposed, this returns an empty list and the indexing fails. Even with GPU exposed, nvcc still needs explicit arch flags to emit reasonable PTX.

## Fix
Set `TORCH_CUDA_ARCH_LIST` as an env var in the Dockerfile **before** any cpp_extension install:

```dockerfile
ENV TORCH_CUDA_ARCH_LIST="7.0;7.5;8.0;8.6;8.9+PTX"
```

The list above covers V100 (7.0), T4 (7.5), A100 (8.0), A6000/RTX 30-series (8.6), and L40/RTX 40-series + PTX fallback (8.9+PTX). Adjust per known target hardware.

## Implementation
Renderer-side recipe. When T01-probe finds any package from [`data/cpp-extension-packages.json`](data/cpp-extension-packages.json) in the dependency text, T02-render-base should inject the `ENV TORCH_CUDA_ARCH_LIST=...` line into the Dockerfile before the install block. The list of CUDA-cpp-extension packages is curated in `data/cpp-extension-packages.json`.

## Cross-references
- Bug log: `bug-logs/03-robotwin.md` Bug-L1-1
- skill-improvements.md: P1-4
- Karpathy guideline: surface assumptions — build-time GPU detection is unreliable, give nvcc explicit flags
