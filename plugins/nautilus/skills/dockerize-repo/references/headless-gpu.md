# Headless GPU rendering

Read this when the error names `libEGL.so.1`, `libGL.so.1`, `libglib2.0`, `MUJOCO_GL`,
`vulkan`, `EGL_BAD_*` or `GLIBCXX`, when `import cv2` fails, or when a render comes out blank
or black.

This is the single most common failure class in this workspace: across archived transcripts,
`libEGL` appears 5,513 times, `libgl1` 1,180, `libglib2.0-0` 620 and `libGL.so.1` 110. It is
also the failure class that most often looks like something else, because the import succeeds
and only the first frame fails.

- [Pick the right backend first](#pick-the-right-backend-first)
- [Symptom table](#symptom-table)
- [The four apt groups](#the-four-apt-groups)
- [MuJoCo and robosuite](#mujoco-and-robosuite)
- [SAPIEN, ManiSkill and Vulkan](#sapien-maniskill-and-vulkan)
- [OpenCV](#opencv)
- [X11 and the GUI compose file](#x11-and-the-gui-compose-file)
- [Verifying a fix](#verifying-a-fix)

## Pick the right backend first

There are three ways to render off-screen, and choosing wrongly produces errors that look like
missing libraries.

| Backend | `MUJOCO_GL` | Uses the GPU | Needs | Use when |
|---|---|---|---|---|
| EGL | `egl` | yes | `libegl1`, NVIDIA driver libs in the container | Default. Fast, headless, no X server. |
| OSMesa | `osmesa` | no, software | `libosmesa6` | Fallback when EGL cannot initialise, or on a machine with no NVIDIA GPU. Slow but reliable. |
| GLX | `glx` | yes | An X server and `DISPLAY` | Only for the X11 compose profile, when a human is watching. |

Default to EGL. If EGL will not initialise and the run is a smoke test rather than a
throughput-sensitive rollout, OSMesa is a legitimate answer — say so in the receipt rather than
silently switching.

The equivalent variables in neighbouring stacks: `PYOPENGL_PLATFORM` (`egl` / `osmesa`) for
pyrender and anything built on it, and `EGL_PLATFORM=surfaceless` for headless EGL on some
driver versions.

## Symptom table

| Symptom | Mechanism | Fix |
|---|---|---|
| `libEGL.so.1: cannot open shared object file` | The EGL loader is absent from the image. | apt `libegl1` (and `libegl-mesa0` if the loader still cannot find a driver). |
| `libGL.so.1: cannot open shared object file` | Classic OpenGL loader absent. Usually surfaces through OpenCV or matplotlib, not through the simulator. | apt `libgl1` (older bases: `libgl1-mesa-glx`). |
| `libglib2.0.so.0: cannot open shared object file` | GLib absent. Almost always OpenCV. | apt `libglib2.0-0`. |
| `libOSMesa.so.8: cannot open shared object file` | `MUJOCO_GL=osmesa` with no OSMesa. | apt `libosmesa6`. |
| `EGL_BAD_ALLOC`, `EGL_NOT_INITIALIZED`, `Failed to initialize EGL` | The EGL loader is present but finds no NVIDIA ICD, or the container was started without GPU capabilities. | Set `NVIDIA_DRIVER_CAPABILITIES=all` (the compose template already does) and confirm `nvidia-smi` works inside the container. Then check `/usr/share/glvnd/egl_vendor.d/10_nvidia.json` exists. |
| `GLIBCXX_3.4.3x not found` | A conda or system `libstdc++` is older than the wheel that was built against it. | Do not mix conda into this image. If a third-party binary drags one in, put it last on `LD_LIBRARY_PATH`, not first. |
| `vulkan: no ICD found`, `vk::createInstance failed`, `VK_ERROR_INCOMPATIBLE_DRIVER` | The Vulkan loader has no NVIDIA ICD file. | The `needs_vulkan_icd` quirk copies `nvidia_icd.json` and `nvidia_layers.json` into `docker/` and installs libvulkan. Confirm they were copied and that the `VK_ICD_FILENAMES` path matches. |
| Renders come back all black, no error | EGL initialised against a software device, or the scene has no lights. | Print the GL renderer string. If it says `llvmpipe`, EGL is on software; if it names the GPU, the problem is the scene. |
| `Xlib: cannot connect to X server` | Something wants GLX in the headless profile. | Set `MUJOCO_GL=egl` (or `osmesa`), or use the X11 compose file deliberately. |

## The four apt groups

Add these through `install_plan.json:system_apt_packages` so they land in the base image's
single `apt-get install`, not as an extra layer.

```
rendering (EGL/OSMesa/GL):  libegl1 libosmesa6 libgl1 libglib2.0-0
X11 clients:                libx11-6 libxext6 libxrender1 libsm6 libice6
Vulkan:                     libvulkan1 libvulkan-dev vulkan-tools
video encode/decode:        ffmpeg libsm6 libxext6
```

The `needs_render_libs` quirk auto-injects the first group. The rest are yours to add when the
repo's docs or its own Dockerfile call for them.

## MuJoCo and robosuite

MuJoCo ≥ 2.3 loads its GL backend at **first render**, not at import, and honours `MUJOCO_GL`
read at that moment. A smoke test that only imports `mujoco` proves nothing about rendering.

Set the backend as a compose environment variable (`runtime_env_vars`), not a Dockerfile `ENV`,
so it can be flipped per host without a rebuild:

```json
{"key": "MUJOCO_GL", "value": "egl", "evidence": "headless profile; EGL is the GPU path"}
```

robosuite additionally reads `MUJOCO_GL` and installs its own offscreen renderer. If it raises
`Unable to find a compatible offscreen renderer`, the backend variable did not reach the
process — check it is in the compose `environment:` block and not only in the Dockerfile.

## SAPIEN, ManiSkill and Vulkan

SAPIEN renders through Vulkan, not OpenGL, so the EGL fixes above do nothing for it. The
`needs_vulkan_icd` quirk handles the whole setup: it installs `libvulkan1` and friends and
copies two ICD/layer JSON files from the plugin's templates into `docker/`, where the Dockerfile
`COPY`s them to `/usr/share/vulkan/icd.d/` and `/usr/share/vulkan/implicit_layer.d/`.

Both files point `library_path` at `libGLX_nvidia.so.0`, which only exists inside the container
when `NVIDIA_DRIVER_CAPABILITIES` includes `graphics` — `all` covers it. If Vulkan still finds
no device, run `vulkaninfo | head` inside the container: no `GPU id` lines means the driver
libraries never got injected, which is a container-runtime problem, not a package problem.

## OpenCV

`import cv2` failing with `libGL.so.1` or `libglib2.0.so.0` is a packaging choice, not a bug:
`opencv-python` links against the full GUI stack. Two fixes, in order of preference:

1. Install `libgl1 libglib2.0-0`. Cheap, and works whatever pulls cv2 in.
2. Switch the dependency to `opencv-python-headless`. Correct for a server, but only if the
   repo does not call `cv2.imshow`, and it means deviating from upstream's pin — record that in
   `evidence.ambiguities`.

This bites policy images as often as benchmark images, because a policy repo's own serving
Dockerfile frequently omits `libgl1` while its dependency tree contains opencv.

## X11 and the GUI compose file

`docker-compose.x11.yaml` adds `DISPLAY`, `/tmp/.X11-unix` and `${HOME}/.Xauthority`. It shares
the container name stem with the headless file, so **only one of the two profiles may run at a
time**. On the host, `xhost +local:docker` before bringing it up.

Do not reach for X11 to fix a headless rendering failure. It replaces a missing-library problem
with a display-authorisation problem, and it cannot work in a CI or eval cell at all.

## Verifying a fix

Prove the fix at the level that failed. An import is not a render.

```bash
# GL backend actually in use
python -c "import os; os.environ.setdefault('MUJOCO_GL','egl'); import mujoco; \
  m=mujoco.MjModel.from_xml_string('<mujoco><worldbody/></mujoco>'); \
  r=mujoco.Renderer(m); r.update_scene(mujoco.MjData(m)); print(r.render().shape)"

# Vulkan device visible
vulkaninfo 2>/dev/null | grep -m1 -E 'deviceName|GPU id'

# OpenCV loads its shared libraries
python -c "import cv2; print(cv2.__version__)"
```

A non-zero image shape, a device name and a version string are evidence. "It imported" is not.
