# Build and smoke failures

Read this when `docker build` fails, when the container exits at start, or when a smoke tier
reports `fail` or `partial`. Graphics and rendering symptoms are in `headless-gpu.md` instead.

- [Diagnosing rather than guessing](#diagnosing-rather-than-guessing)
- [Build-time failures](#build-time-failures)
- [Container start failures](#container-start-failures)
- [Smoke tier 1: GPU not visible](#smoke-tier-1-gpu-not-visible)
- [Smoke tier 2: imports](#smoke-tier-2-imports)
- [Why the renderer's flags are load-bearing](#why-the-renderers-flags-are-load-bearing)

## Diagnosing rather than guessing

Read the failing output, name the mechanism, then change one thing. `smoke_test.py` gives you
`build_log_tail`, `tier1_basic_env.error` and `tier2_project_imports.imports_failed[].error`;
`docker compose -f docker/docker-compose.headless.yaml logs` gives you the entrypoint's output.
Two attempts per tier, then record the failure and move on.

Changing the base image, the Python version and three apt packages in one pass tells you
nothing about which of them mattered, and each retry costs a full build.

## Build-time failures

| Symptom in the build log | Mechanism | Fix |
|---|---|---|
| `manifest for nvidia/cuda:<tag> not found` | The tag was synthesised, not confirmed. `probe.json:cuda_tag_source` says `synthesized`. | Pass `--cuda <x.y>` with a version that exists, or set the tag by hand. CUDA 11.x uses `cudnn8`; CUDA 12.x uses `cudnn9`. `12.x-cudnn8` has never existed. |
| `No such file or directory: pyproject.toml` at a `COPY` | The plan names a file the probe did not find. | The renderer only copies files that exist. Check the path is repo-relative and really present. |
| `cd /workspace/<project>: No such file or directory` | An install step reaches for the mounted source at build time. | Move it to `post_install_hooks`. See `install-plan.md`. |
| `error: Failed to download ... 404` from uv, for a package that exists on PyPI | uv's default first-index-wins: once an extra index mentions a package, uv treats that index as its only source. | Keep `--index-strategy unsafe-best-match` on the line. |
| `flash-attn` build ends in `ModuleNotFoundError: No module named 'torch'` | flash-attn's `setup.py` imports torch during a PEP 517 isolated build. | `--no-build-isolation`, and the `devel` base variant so `nvcc` exists. |
| `nvcc: not found` or `Failed to build ... requires CUDA toolkit` | The base is the `runtime` variant. | Set the `needs_devel_base` quirk's effect by passing `--cuda-variant devel`. |
| `pkg_resources` / `Package would be ignored` / `AttributeError: module 'pkgutil' has no attribute 'ImpImporter'` | setuptools ≥ 81 removed `pkg_resources`; sapien, mujoco-py, robosuite and rl-games still import it. | Install `setuptools>=62.3,<81` as the **first** step, before anything can pull a newer one in transitively. |
| `/bin/sh: 1: cannot open 81: No such file` | A version specifier like `setuptools>=62.3,<81` was passed through unquoted. | Put it in `args` as one plain string; the renderer quotes it. Do not pre-escape. |
| The build succeeds but nothing is installed in `/opt/venv` | `uv sync` created `/build/.venv`. | `--active`. The renderer adds it; do not remove it when hand-editing. |

## Container start failures

The container runs `entrypoint.sh`, which does the editable install and then
`exec "$@"` (`tail -f /dev/null` in the headless compose). If it exits, read its log.

| Symptom | Mechanism | Fix |
|---|---|---|
| `ModuleNotFoundError` naming the repo's own package, immediately at start | The mount is empty. Under docker-outside-of-docker a relative `-v ..` is resolved by the **host** daemon, so it binds the host's `..`, not the container's. | Mount by volume name, or `docker cp` the source in. Never rely on a container-internal path in a compose file that a sibling daemon will read. |
| An empty directory appears at the host filesystem root | Same cause: the host daemon could not resolve the path and created it. | Same fix. Remove the stray directory. |
| `${HOME}/.cache/huggingface` mounts something empty | `$HOME` inside the container is `/root`, so the host daemon binds the host's `/root/.cache/huggingface`. | Write the real host path, or pass it in as a variable resolved on the host. |
| The entrypoint hangs for minutes on first start | It is resolving and installing the editable package. | Wait. `/tmp/entrypoint_done` is touched when it finishes; poll that rather than guessing. |
| `error while creating mount source path ... permission denied` | The bind target does not exist on the host. | Create it, or drop the mount. |

## Smoke tier 1: GPU not visible

| Symptom | Mechanism | Fix |
|---|---|---|
| `nvidia-smi: command not found` inside the container | The NVIDIA container runtime is not attached. | `bash docker/check_prereqs.sh` on the host. The compose file needs the `deploy.resources.reservations.devices` block, and the daemon needs the NVIDIA Container Toolkit registered. |
| `torch.cuda.is_available()` is `False` while `nvidia-smi` works | A CPU-only torch wheel was installed — usually because an index URL was dropped, or `--index-strategy` was missing and uv resolved from PyPI. | Check `python -c "import torch; print(torch.__version__)"`; a version with no `+cuXXX` suffix from the PyTorch index is the tell. Reinstall from the right index. |
| `CUDA error: no kernel image is available for execution on this device` | The wheel was compiled for a different compute capability than the GPU. | Match the wheel to the card. Do not add `+PTX` architectures speculatively; they make builds enormous and often do not help. |
| `libcuda.so.1: cannot open shared object file` | The container was started without the GPU runtime. | Same as the first row. |

## Smoke tier 2: imports

Tier 2 collects the module-level imports of the repo's own entry scripts and runs them inside
the container. A `partial` verdict names each failed module and its error.

**Do not install a module tier 2 could not import.** In practice a missing module means
upstream's `setup.py` omits a real dependency (robocasa's missing `trimesh` is the canonical
case), or that the import belongs to an optional extra the repo does not need here (hydra, jax
and wandb in a ManiSkill baseline). Installing it silently papers over the upstream bug, adds
weight to the image, and can trigger a resolution that breaks imports which previously passed.
Report the failed module, the error, and the command that would install it if the user wants
it. Let them decide.

Two exceptions where an install *is* the right fix, because the repo did declare the
dependency and something else went wrong:

- The module is in the repo's own `pyproject.toml` or `requirements.txt` but the install step
  skipped it — usually `--no-install-project` plus a plan that never installs the project's
  dependencies. Fix the plan, not the symptom.
- The import fails with a version error rather than `ModuleNotFoundError`. That is a pin
  conflict; resolve it in the plan.

If `import <the repo's own package>` fails, the editable install did not take. Check that the
mount is not empty and that `entrypoint.sh` ran to completion.

## Why the renderer's flags are load-bearing

Three defaults exist because their absence produced failures that were hard to attribute.

**`--index-strategy unsafe-best-match` on every uv install line.** uv's default is
first-index-wins: as soon as any configured extra index — the PyTorch CUDA wheel index, for
example — lists a package name at all, uv treats that index as the sole source for it and will
not consult PyPI for a better version. Partial mirrors then break ordinary pins like
`packaging==23.0` with a 404. The flag tells uv to consider all indexes and pick the best
match, which is what everyone assumes it does. It is harmless when no extra index is
configured, and irrelevant on a `uv sync --frozen`, which resolves nothing.

**`--active` on every `uv sync`.** The Dockerfile creates `/opt/venv` and puts it on `PATH`
before the install block runs. `uv sync` without `--active` ignores that and materialises
`/build/.venv`, which no later layer references. The build succeeds; every import fails.

**cuDNN suffix matched to the CUDA major.** `nvidia/cuda` publishes `11.x-cudnn8` and
`12.x-cudnn9`. The mismatched combinations are not tags, so the failure is a manifest 404 at
the very first build layer rather than anything informative.
