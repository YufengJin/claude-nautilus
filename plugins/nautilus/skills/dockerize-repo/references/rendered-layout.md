# What the renderer writes, and where to edit it

Read this before hand-editing anything under `<repo>/docker/`. Most of what looks hand-editable
is either regenerated on the next `render --force` or is an anchor another skill depends on.

- [Files](#files)
- [Placeholders](#placeholders)
- [Insertion anchors](#insertion-anchors)
- [Surviving a re-render](#surviving-a-re-render)
- [docker/.env and the image tag](#dockerenv-and-the-image-tag)
- [Editing rules](#editing-rules)

## Files

`render_base.py render <repo>` writes into `<repo>/docker/`:

| File | Notes |
|---|---|
| `Dockerfile` | Base image, apt, uv, `/opt/venv`, the install block, the extension anchor, `WORKDIR /workspace/<project>`, entrypoint. |
| `entrypoint.sh` | `set -e`, editable install of the mounted source, post-install hooks, `touch /tmp/entrypoint_done`, `exec "$@"`. Executable bit set by the renderer. |
| `check_prereqs.sh` | Host-side: docker, compose, daemon reachable without sudo, `nvidia-smi`, NVIDIA Container Toolkit registered. No placeholders. Executable. |
| `docker-compose.headless.yaml` | The one to use for anything automated. `network_mode`, `ipc`, `pid` all `host`; GPU reservation; `command: tail -f /dev/null`. |
| `docker-compose.x11.yaml` | Same, plus `DISPLAY`, `/tmp/.X11-unix`, `${HOME}/.Xauthority`. Shares the container-name stem, so only one profile runs at a time. |
| `README.md` | Human-facing quick start for the rendered environment. |
| `.env` | `IMAGE=<slug>:local`, auto-loaded by compose from `docker/`. |
| `setup.sh` | Only when the `is_isaacgym` quirk fires. See `isaacgym.md`. |
| `nvidia_icd.json`, `nvidia_layers.json` | Only when `needs_vulkan_icd` fires; copied verbatim. |

Also written, outside `docker/`: `<repo>/.nautilus/probe.json` (by `probe`) and, by you,
`<repo>/.nautilus/install_plan.json` and `<repo>/install.md`.

`install.md` is the exception to everything below: no code renders it. Its template is a shape
to follow, not a file to substitute into — several of its `{{...}}` slots
(`NVIDIA_DRIVER_MIN`, `PKG_INSTALL_STRATEGY`, `EXTRA_FIRST_RUN_STEPS`) have no source in the
renderer. Fill them from `probe.json` and the smoke JSON, or drop the section. Leaving a raw
`{{PLACEHOLDER}}` in a receipt is worse than omitting the line.

A repo containing `environment.yml`, `Pipfile` or `poetry.lock` is rejected outright. This
pipeline is uv-only; migrate the repo first or dockerize something else.

## Placeholders

Filled by `render_base.py` from `probe.json` plus CLI overrides. You do not write these — the
list is here so that a rendered file's contents are attributable.

| Placeholder | Source |
|---|---|
| `{{PROJECT_NAME}}` | `pyproject`'s `[project] name`, else the directory name, slugified |
| `{{PYTHON_IMPORT_NAME}}` | the same slug with non-alphanumerics as `_` |
| `{{BASE_IMAGE}}` | `nvidia/cuda:<patch>-<cudnn>-<variant>-ubuntu<ubu>` |
| `{{CUDA_VERSION}}` `{{CUDNN_VERSION}}` `{{CUDA_VARIANT}}` `{{UBUNTU_VERSION}}` | probe, or `--cuda` / `--cuda-variant` |
| `{{PYTHON_VERSION}}` | `requires-python` lower bound, default 3.10, or `--python` |
| `{{SERVICE_NAME}}` `{{IMAGE_NAME}}` `{{CONTAINER_NAME}}` | the project slug |
| `{{EXTRA_APT_PACKAGES}}` | `install_plan.system_apt_packages` |
| `{{INSTALL_BLOCK}}` | the rendered install plan, or the fallback heuristic |
| `{{POST_INSTALL_HOOK}}` | `install_plan.post_install_hooks`, sentinel-guarded |
| `{{VULKAN_BLOCK}}` `{{TORCH_CUDA_ARCH_BLOCK}}` | emitted only when the matching quirk fires |
| `{{ISAACGYM_COMMUNITY_IMAGE}}` | `uvarc/isaacgym:1.0.preview4-cuda11`, in `setup.sh` only |

`{{CONTAINER_NAME}}` comes from the **project name**, and the compose template appends
`-headless`. `smoke_test.py`'s own default derives the name from the **repo directory** instead,
so the two disagree whenever a repo is checked out under a different name than its package —
`openpi-no-libero` holding `[project] name = "openpi"` is the case that bit. Always pass
`--container` explicitly with the value `check_rendered.py` printed.

## Insertion anchors

These marker lines are how later skills find their way into a rendered environment. Do not
delete, reword or reorder them.

| Anchor | File | Who inserts |
|---|---|---|
| `# <<<EXTENSION_INSERT_ABOVE>>>` | `Dockerfile` | `package-benchmark`, `serve-policy` — extra `RUN` lines |
| `# {{EXTRA_PIP_INSTALLS}}` | `Dockerfile` | small pip additions above the extension marker |
| `# {{EXTRA_ENV_VARS}}` | `Dockerfile` | additional `ENV` declarations |
| `# {{THIRD_PARTY_DEPS}}` `# {{CONDITIONAL_RENDERING_LIBS}}` | `Dockerfile` | commented scaffolding, left as anchors |
| `# <<<EXTENSION_ENV_INSERT_ABOVE>>>` | both compose files | `runtime_env_vars`, and later skills |
| `# <<<EXTENSION_VOLUME_INSERT_ABOVE>>>` | both compose files | `runtime_mounts`, and later skills |
| `# <<<EXTENSION_ENTRYPOINT_INSERT_ABOVE>>>` | `entrypoint.sh` | pre-exec hooks |
| `# {{EXTRA_ENTRYPOINT_STEPS}}` | `entrypoint.sh` | project-specific start steps |

The `{{...}}` forms survive rendering as comments on purpose: they are anchors, not unfilled
placeholders, and a "cleanup" that removes them silently breaks the next skill in the chain.

## Surviving a re-render

`render --force` overwrites every file above. Anything you want to keep must sit between
sentinel lines:

```dockerfile
# nautilus-preserve-begin
ENV LD_LIBRARY_PATH="/opt/venv/lib:${LD_LIBRARY_PATH}"
ENV MUJOCO_GL=egl
# nautilus-preserve-end
```

The merge is positional: the *n*th preserved block in the old file replaces the *n*th in the
newly rendered one, and any leftover blocks are appended at the end under a header. So a block
that moves between renders can land somewhere unhelpful — for anything that must appear at an
exact spot, put it in `install_plan.json` (as a step, a hook, a runtime mount or a runtime env
var) instead of preserving it by hand. The plan is regenerated deterministically; a sentinel
block is not.

## docker/.env and the image tag

`docker/.env` is written with `# nautilus-managed defaults` on line 1 and one variable:

```
IMAGE=<slug>:local
```

Compose auto-loads it from the compose file's directory, so `docker compose ... build` and
`... up` both pick it up with no extra flags. To build under a different tag, rewrite that one
line; do not export `IMAGE` in a shell, because the setting has to survive into commands run
later and by other skills.

A `docker/.env` **without** the marker on line 1 is treated as user-owned and left untouched
across re-renders. That is the escape hatch if you need more variables there.

The rendered default is `image: ${IMAGE:-<slug>:local}` and the renderer refuses to write a
compose file whose default hardcodes a registry user. A from-scratch build must be reproducible
by anyone; a maintainer prefix in the default would make `docker compose up` silently pull a
published image instead of using the local build. Registry images are opted into per-run by
setting `IMAGE`, never by editing the default.
