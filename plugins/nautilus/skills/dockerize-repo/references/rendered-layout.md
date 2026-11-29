# What the renderer writes, and where to edit it

Read this before hand-editing anything under `<repo>/docker/`. Most of what looks hand-editable
is either regenerated on the next `render --force` or is an anchor another skill depends on.

- [Files](#files)
- [Insertion anchors](#insertion-anchors)
- [Surviving a re-render](#surviving-a-re-render)
- [docker/.env and the image tag](#dockerenv-and-the-image-tag)

## Files

`render_base.py render <repo>` writes into `<repo>/docker/`:

| File | Notes |
|---|---|
| `Dockerfile` | Base image, apt, uv, `/opt/venv`, the install block, the extension anchor, `WORKDIR /workspace/<project>`, entrypoint. |
| `entrypoint.sh` | `set -e`, editable install of the mounted source, post-install hooks, `touch /tmp/entrypoint_done`, `exec "$@"`. Executable bit set by the renderer. |
| `check_prereqs.sh` | Host-side: docker, compose, daemon reachable without sudo, `nvidia-smi`, NVIDIA Container Toolkit registered. No placeholders. Executable. |
| `docker-compose.headless.yaml` | The one to use for anything automated. `network_mode`, `ipc`, `pid` all `host`; GPU reservation; `command: tail -f /dev/null`. |
| `docker-compose.x11.yaml` | Same, plus `DISPLAY`, `/tmp/.X11-unix`, `${HOME}/.Xauthority`. Run only one profile at a time. |
| `.env` | `IMAGE=<slug>:local`, auto-loaded by compose from `docker/`. |
| `setup.sh` | Only when the `is_isaacgym` quirk fires. See `isaacgym.md`. |
| `nvidia_icd.json`, `nvidia_layers.json` | Only when `needs_vulkan_icd` fires; copied verbatim. |

Also written, outside `docker/`: `<repo>/.nautilus/probe.json` (by `probe`) and, by you,
`<repo>/.nautilus/install_plan.json` and `<repo>/install.md`.

`install.md` is the exception to everything below: no code renders it. Follow the shape of
`assets/install.md.template` and fill every `{{...}}` slot yourself from `probe.json`,
`install_plan.json` and the smoke JSON, or drop the line. Leaving a raw `{{PLACEHOLDER}}` in a
receipt is worse than omitting the line.

This pipeline is uv-only. A repo with no `pyproject.toml`, `uv.lock`, `requirements.txt` or
`setup.py` is refused, and the error names any `environment.yml`, `Pipfile` or `poetry.lock`
it found; when those sit beside a uv signal, the renderer warns and renders the uv path only.

## Insertion anchors

These marker lines are how later skills find their way into a rendered environment. Do not
delete, reword or reorder them.

| Anchor | File | Who inserts |
|---|---|---|
| `# <<<EXTENSION_INSERT_ABOVE>>>` | `Dockerfile` | later skills (`package-benchmark`) — extra `RUN` lines |
| `# <<<EXTENSION_ENV_INSERT_ABOVE>>>` | both compose files | `runtime_env_vars`, and later skills |
| `# <<<EXTENSION_VOLUME_INSERT_ABOVE>>>` | both compose files | `runtime_mounts`, and later skills |

`check_rendered.py` fails when one is missing from the Dockerfile or the headless compose.
Start-time steps go in
`install_plan.json:post_install_hooks`, not in a hand edit of `entrypoint.sh`.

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

The rendered default is `image: ${IMAGE:-<slug>:local}`, and `check_rendered.py` fails a
compose file whose default names a registry account. A from-scratch build must be reproducible
by anyone; a maintainer prefix in the default would make `docker compose up` silently pull a
published image instead of using the local build. Registry images are opted into per-run by
setting `IMAGE`, never by editing the default.
