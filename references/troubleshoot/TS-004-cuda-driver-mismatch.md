---
ts_id: TS-004
slug: cuda-driver-mismatch
title: torch wheel cuXXX exceeds host driver max
applies_to_tasks: [T01-probe, T03-check-prereqs, T05-base-smoke]
symptom_signatures:
  - regex: 'NVIDIA driver too old'
  - regex: 'CUDA driver version is insufficient'
  - regex: 'torch\.cuda\.is_available\(\)\s*=\s*False'
  - regex: 'driver\s+12\d+\b.*found'
severity: hard-fail
---

# TS-004: torch wheel cuXXX exceeds host driver max

## Symptom
Build succeeds, but at runtime:

```
torch.cuda.is_available() == False
RuntimeError: NVIDIA driver too old (found 12080)
```

Most often: host driver is 570-series (CUDA 12.8 max) but `uv pip install torch` pulled `+cu130` or `+cu140` because no `--extra-index-url cu1XX` was supplied.

## Root cause
Without an explicit wheel index, `uv pip install torch` walks PyPI and picks the newest published version. PyTorch's PyPI listing tracks the latest CUDA build, so a fresh install on a host with a stale driver gets a wheel the driver can't run. There's no build-time error because the wheel installs cleanly; the failure surfaces only at first GPU op.

## Fix
1. **Probe** the host driver version and clamp the chosen `cuXXX` index to a value the driver supports (`DRIVER_TO_CUDA_MAX` table).
2. **Inject** `--extra-index-url https://download.pytorch.org/whl/cuXXX` (paired with `--index-strategy unsafe-best-match`, see TS-005) on every `uv pip install` line that involves torch.
3. **Fail fast** in `check_prereqs.sh` (T03) before build even begins if the driver is too old for any supported wheel.

## Implementation
Already enforced in `scripts/env-generator/render_base.py`:

- Line 30 (`DRIVER_TO_CUDA_MAX = {...}`) — driver-major → max-CUDA-minor table.
- Line 138 (`eligible = [v for k, v in sorted(DRIVER_TO_CUDA_MAX.items()) if k <= major]`) — clamps the chosen CUDA against host driver.
- The `check_prereqs.sh.template` runs `nvidia-smi --query-gpu=driver_version` at T03 to catch under-spec hosts before build.

## Cross-references
- Bug log: `bug-logs/01-maniskill3.md` Bug-L1-2
- skill-improvements.md: P0-4
- Karpathy guideline: surface assumptions — host-side state (driver version) must be treated as input, not invisible
