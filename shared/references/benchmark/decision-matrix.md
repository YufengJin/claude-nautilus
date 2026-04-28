# Decision Matrix

Three small tables cover 95% of benchmark repos in this class. Pick one row per table based on probe results, then fill the conditional flags in the templates.

## Table 1: Base Image

| Case | Probe signal | Base image | Reference |
|------|--------------|-----------|-----------|
| MuJoCo / robosuite only, no CUDA ext | no `sapien`, no `curobo/flash-attn` | `nvidia/cuda:11.8.0-cudnn8-runtime-ubuntu20.04` | LIBERO, robocasa |
| SAPIEN (runtime, no ext build) | `sapien` or `mani_skill` | `nvidia/cudagl:11.3.1-devel-ubuntu20.04` | ManiSkill |
| SAPIEN + CUDA ext build | `sapien` + `curobo` / `flash-attn` | `nvidia/cuda:12.1.1-cudnn8-devel-ubuntu22.04` | RoboTwin |
| MuJoCo only + CUDA ext build | no `sapien`, has `flash-attn` | `nvidia/cuda:<ver>-cudnn8-devel-ubuntu20.04` | - |
| **IsaacGym benchmark** | `isaacgym` in deps | `nvidia/cuda:11.8.0-cudnn8-runtime-ubuntu20.04` + Python 3.8 + second volume mount `../../isaacgym:/workspace/isaacgym` (alongside the base `..:/workspace/<project>`) + generated `setup.sh` | DexterousHands |

**Notes**:
- `cudagl` adds GLVND libraries needed for SAPIEN Vulkan; plain `cuda` images can still work when you add `libegl1 libgles2-mesa libvulkan1` yourself, but `cudagl` is less surprising.
- `devel` variants include `nvcc` -> needed to compile CuRobo / flash-attn / PyTorch C++ extensions at build time.
- Ubuntu 20.04 is the safest default; 22.04 is fine for CUDA 12.x. Do not mix 18.04 with recent toolchains.
- CUDA 11.x -> `cudnn8`. CUDA 12.x -> `cudnn9` (or `cudnn8` for 12.1 since NVIDIA still ships both).

## Table 2: Package Manager

| Case | Probe signal | Manager | Flavor |
|------|--------------|---------|--------|
| Default | `pyproject.toml` + `uv.lock` exist | **uv** | `Dockerfile.uv.template` |
| No lock, only `pyproject.toml` | no `uv.lock` | uv | same template, drop `--frozen` |
| Only `setup.py` + `requirements.txt` | legacy (`NO_UV_LOCK=1`) | uv | `uv pip install -r requirements.txt` (+ explicit version pins for anything mentioned only in `setup.py`, e.g. `numpy==1.23.0`) |
| SAPIEN + strict setuptools pin | SAPIEN wants `setuptools<75` | **micromamba** | `Dockerfile.mamba.template` |
| Only `environment.yml` / conda env | upstream hasn't migrated | micromamba | translate env.yml -> `micromamba create -f` |

**Rule of thumb**: prefer **uv** unless the repo has an explicit conda-only build recipe that you do not want to rewrite. Three of the four reference benchmarks (LIBERO / robocasa / RoboTwin) are uv; only ManiSkill uses mamba because of the SAPIEN / setuptools dance.

## Table 3: Rendering apt Groups

Compose these groups into the Dockerfile's `apt-get install` list.

### Base group (always)

```
curl bzip2 ca-certificates git build-essential \
lsof psmisc tmux vim x11-apps \
ffmpeg
```

### MUJOCO_RENDER (MuJoCo / robosuite rendering)

```
libgl1 libglib2.0-0 libx11-6 libxext6 libxrender1 libsm6 libegl1 libosmesa6
```

### SAPIEN_RENDER (SAPIEN / Vulkan rendering, adds to MUJOCO_RENDER)

```
libvulkan1 vulkan-tools libjpeg-dev libpng-dev xvfb \
libxrandr2 libxcursor1 libxdamage1 libxi6 libxtst6
```

Plus `COPY docker/nvidia_icd.json` + `docker/nvidia_layers.json` (see [Vulkan ICD files](#vulkan-icd-files) below).

### CUDA_EXT_BUILD (compile CUDA extensions)

```
cmake ninja-build git-lfs unzip
```

Plus env vars:
```dockerfile
ENV TORCH_CUDA_ARCH_LIST="7.0;7.5;8.0;8.6;8.9;9.0+PTX"
ENV CUDA_HOME=/usr/local/cuda
```

`TORCH_CUDA_ARCH_LIST` is critical: docker builds have no GPU, so torch's `cpp_extension` cannot auto-detect arch and compilation fails with "arch_list is empty".

## Vulkan ICD files

When `NEEDS_VULKAN=1`, place two files next to the Dockerfile before building and `COPY` them:

`docker/nvidia_icd.json`:

```json
{
    "file_format_version": "1.0.0",
    "ICD": {
        "library_path": "libGLX_nvidia.so.0",
        "api_version": "1.3.194"
    }
}
```

`docker/nvidia_layers.json`:

```json
{
    "file_format_version": "1.0.0",
    "layer": {
        "name": "VK_LAYER_NV_optimus",
        "type": "INSTANCE",
        "library_path": "libGLX_nvidia.so.0",
        "api_version": "1.3.194",
        "implementation_version": "1",
        "description": "NVIDIA Optimus layer",
        "functions": {
            "vkGetInstanceProcAddr": "vk_optimusGetInstanceProcAddr",
            "vkGetDeviceProcAddr": "vk_optimusGetDeviceProcAddr"
        },
        "enable_environment": {
            "__NV_PRIME_RENDER_OFFLOAD": "1"
        },
        "disable_environment": {
            "DISABLE_LAYER_NV_OPTIMUS_1": ""
        }
    }
}
```

Reference: `ManiSkill/docker/nvidia_icd.json`, `ManiSkill/docker/nvidia_layers.json`. See upstream issue https://github.com/haosulab/ManiSkill/issues/9.

## Minimum GPU compose block

All GPU benchmarks share this footer in `docker-compose.*.yaml`:

```yaml
environment:
  - NVIDIA_VISIBLE_DEVICES=${GPU:-all}
  - NVIDIA_DRIVER_CAPABILITIES=all
deploy:
  resources:
    reservations:
      devices:
        - driver: nvidia
          count: all
          capabilities: [gpu]
```

`NVIDIA_DRIVER_CAPABILITIES=all` (or at minimum `compute,utility,graphics,video`) is mandatory for Vulkan; `all` is the safest default for a benchmark image.
