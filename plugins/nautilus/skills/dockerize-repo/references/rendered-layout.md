# What the renderer writes, and where to edit it

Read this before hand-editing anything under `<repo>/docker/`. Most of it is either regenerated
on the next `render --force` or an anchor another skill depends on.

- [Files](#files)
- [Insertion anchors](#insertion-anchors)
- [Surviving a re-render](#surviving-a-re-render)
- [docker/.env and the image tag](#dockerenv-and-the-image-tag)

## Files

`render_base.py render <repo>` writes into `<repo>/docker/`. It never replaces a file it did not
write, with or without `--force`. Where the repo ships its own `Dockerfile`, `entrypoint.sh`,
`nvidia_icd.json` or `nvidia_layers.json`, ours is `nautilus.<name>`, and the rendered files
refer to that name. When any other name below is taken, it writes nothing and exits 1: report
the file and let the user decide. **The Dockerfile**, here and in later skills, is the one that
the headless compose file's `dockerfile:` names; `check_rendered.py` reads that one.

| File | Notes |
|---|---|
| `Dockerfile` | Base image, apt, uv, `/opt/venv`, the install block, the extension anchor, `WORKDIR /workspace/<project>`, entrypoint. |
| `entrypoint.sh` | `set -e`, removes `/tmp/entrypoint_done`, editable install of the mounted source, post-install hooks, `touch /tmp/entrypoint_done`, `exec "$@"`. Executable bit set by the renderer. |
| `check_prereqs.sh` | Host-side: docker, compose, daemon reachable without sudo, `nvidia-smi`, NVIDIA Container Toolkit registered. No placeholders. Executable. |
| `docker-compose.headless.yaml` | The one to use for anything automated. `network_mode`, `ipc`, `pid` all `host`; GPU reservation; `command: tail -f /dev/null`. |
| `docker-compose.x11.yaml` | Same, plus `DISPLAY`, `/tmp/.X11-unix`, `${HOME}/.Xauthority`, for a person watching; the host must first allow it with `xhost +local:docker`. Run only one profile at a time. Acceptance is always checked in the headless one. |
| `.env` | `IMAGE=<slug>:local`, auto-loaded by compose from `docker/`. One the repo ships is kept ([below](#dockerenv-and-the-image-tag)). |
| `setup.sh` | Only when the `is_isaacgym` quirk fires. See `isaacgym.md`. |
| `nvidia_icd.json`, `nvidia_layers.json` | Only when `needs_vulkan_icd` fires; copied verbatim. |

Also written, outside `docker/`: `<repo>/.nautilus/probe.json` (by `probe`) and, by you,
`<repo>/.nautilus/install_plan.json` and `<repo>/install.md`.

`install.md` is the exception to everything below: no code renders it. Follow the shape of
`assets/install.md.template` and fill every `{{...}}` slot yourself from `probe.json`,
`install_plan.json`, the smoke JSON and the acceptance checks, or drop the line. Leave no raw
`{{PLACEHOLDER}}`; a check result is never dropped.

This pipeline is uv-only. `probe` refuses a repo whose only dependency files are
`environment.yml`, `Pipfile` or `poetry.lock`. Beside a `pyproject.toml`, `uv.lock`,
`requirements.txt` or `setup.py`, they only get a warning, and the uv path is rendered.

## Insertion anchors

These marker lines are how later skills find their way into a rendered environment. Do not
delete, reword or reorder them.

| Anchor | File | Who inserts |
|---|---|---|
| `# <<<EXTENSION_INSERT_ABOVE>>>` | the Dockerfile | later skills (`package-benchmark`, `serve-policy`) — their install lines |
| `# <<<EXTENSION_ENV_INSERT_ABOVE>>>` | both compose files | `runtime_env_vars`, and later skills |
| `# <<<EXTENSION_VOLUME_INSERT_ABOVE>>>` | both compose files | `runtime_mounts`, and later skills |

`check_rendered.py` fails when one is missing from the Dockerfile or the headless compose.
Start-time steps go in `install_plan.json:post_install_hooks`, not in a hand edit of
`entrypoint.sh`.

## Surviving a re-render

`render --force` replaces every file above that an earlier render wrote. Put a change in
`install_plan.json` (a step, a hook, a runtime mount or a runtime env var) whenever it fits:
the plan renders the same way every time. Anything else you want to keep must sit between two
sentinel lines:

```dockerfile
# nautilus-preserve-begin
ENV <NAME>=<value>
# nautilus-preserve-end
```

Each marker is a comment line of its own. A block goes back above the line below it, or else
below the nearest line above it, that the new render still has. After each `--force`, diff
`docker/` against the previous render: each preserved block appears once, where it still takes
effect, and nothing else changed unintentionally.

Change the base image or Python version with `--cuda`, `--cuda-variant` or `--python`, not by
editing the Dockerfile. Flags given to `probe` are kept in `probe.json`; flags given to `render`
apply to that render only. `cuda_tag_source` in `probe.json` says how the base tag was chosen:
`hub-api` means it was listed on Docker Hub; `static-table` (built in) and `synthesized`
(constructed from the version) mean nothing confirmed that it exists.

## docker/.env and the image tag

`docker/.env` is written with `# nautilus-managed defaults` on line 1 and one variable:

```
IMAGE=<slug>:local
```

Compose auto-loads it from the compose file's directory, so `docker compose ... build` and
`... up` both pick it up with no extra flags. To build under a different tag, rewrite that one
line; do not export `IMAGE` in a shell, because the setting has to survive into commands run
later and by other skills.

`render --force` rewrites a `docker/.env` that has the marker on line 1. It keeps an edited
`IMAGE` and updates an unedited one to the new default. After every render, `check_rendered.py`
must print the tag this run chose before anything is built. A `docker/.env` **without** the
marker is treated as user-owned and left untouched across re-renders.

The rendered default is `image: ${IMAGE:-<slug>:local}`, and `check_rendered.py` fails a
compose file whose default names a registry account, so that `docker compose up` runs the local
build. Registry images are opted into per-run by setting `IMAGE`, never by editing the default.
