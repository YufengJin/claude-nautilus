---
ts_id: TS-043
slug: torch-cuda-wheel-mismatch
title: torch wheel built against newer CUDA than host driver supports
applies_to_tasks: [T02-render-base, T05-base-smoke, T12-smoke-l2]
symptom_signatures:
  - regex: "CUDA initialization: The NVIDIA driver on your system is too old"
  - regex: "torch._C._cuda_getDeviceCount\\(\\) > 0"
  - regex: "cuda_available[: =] *False"
severity: hard-fail
---

# TS-043: torch wheel built against newer CUDA than host driver supports

## Symptom

Tier 1 smoke shows `nvidia-smi: pass` but `torch.cuda: fail`. Stack trace mentions:
```
CUDA initialization: The NVIDIA driver on your system is too old (found version 12080).
```
Or `cuda_available=False` despite `device_count=1`.

`torch.version.cuda` returns a CUDA version newer than the host driver capability (e.g. `13.0` on a host driver that only supports CUDA 12.8).

## Root cause

A bare `pip install torch` (or `uv pip install torch`) pulls the **latest** PyPI wheel, which is built against the **latest** CUDA runtime — currently CUDA 13. The host driver (NVIDIA Container Toolkit GPU passthrough) only supports the CUDA version its driver capability allows. If the wheel's CUDA > host max CUDA, torch cannot initialize.

The `probe.json:cuda_version` field already captures the host's CUDA capability (via `_detect_host_driver_cuda_max()`). Plans that install torch should use a wheel matching this version.

## Fix

In the `InstallationPlan` (`<repo>/.nautilus/install_plan.json`), pin torch to the host's CUDA index:

```json
{
  "kind": "uv_pip_install",
  "args": [
    "torch", "torchvision",
    "--index-url", "https://download.pytorch.org/whl/cu128"
  ]
}
```

The CUDA tag (`cu128` here) must match `probe.json:cuda_version`:

| `probe.cuda_version` | Index URL |
|----------------------|-----------|
| 11.8 | `https://download.pytorch.org/whl/cu118` |
| 12.1 | `https://download.pytorch.org/whl/cu121` |
| 12.4 | `https://download.pytorch.org/whl/cu124` |
| 12.6 / 12.7 / 12.8 | `https://download.pytorch.org/whl/cu128` (12.8 is newest published) |
| 13.x | `https://download.pytorch.org/whl/cu130` (or default PyPI for cu13+) |

If the renderer's `--index-strategy unsafe-best-match` already drops behind `--index-url`, pass both — `unsafe-best-match` only widens the search; `--index-url` narrows torch's source.

## Hot-fix in a running container (no rebuild)

```bash
docker exec -i <container> bash -c '
uv pip uninstall torch torchvision
uv pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match
python -c "import torch; print(torch.cuda.is_available(), torch.version.cuda)"
'
```

Re-run `smoke_test.py` to confirm Tier 1 verdict flips to `pass`.

## Future improvement (renderer-side)

`render_base.py` could auto-inject `--index-url https://download.pytorch.org/whl/cu<NNN>` when:
- A `uv_pip_install` step in the plan contains `torch` (or `torchvision`, `torchaudio`)
- AND `probe.cuda_version` is set
- AND the args don't already contain `--index-url`

This would make the plan author's job easier and prevent this bug at the renderer layer. Tracked separately; not yet implemented.
