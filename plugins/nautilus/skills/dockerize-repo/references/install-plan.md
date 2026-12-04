# The install plan

`<repo>/.nautilus/install_plan.json` is the structured digest of every install-relevant
instruction found in the repo's README, its other markdown, and any Dockerfile it ships.
`render_base.py render` turns it into the Dockerfile's install block. Without a plan the
renderer falls back to the probe alone: `uv sync --frozen` with a `uv.lock`, else
`uv pip install -r pyproject.toml` when uv can read its dependencies (below), else
`uv pip install -r requirements.txt`. A repo with none of these nor a `setup.py`, or with a
`pyproject.toml` uv cannot read and neither other file, renders only from a plan that has
`installation_steps`.

- [Top-level fields](#top-level-fields)
- [Install steps](#install-steps)
- [Third-party clones, post-install hooks, runtime mounts and env vars](#third-party-clones-post-install-hooks-runtime-mounts-and-env-vars)
- [Evidence](#evidence)
- [Quirks and their criteria](#quirks-and-their-criteria)
- [What must never be an install step](#what-must-never-be-an-install-step)

## Top-level fields

| Field | Type | Required | Meaning |
|---|---|---|---|
| `primary_install_strategy` | enum | yes | `uv-sync-frozen`, `uv-pip-requirements`, `uv-pip-editable` or `mixed`. Audit only — the actual commands come from `installation_steps`. |
| `installation_steps` | list | yes | Ordered Dockerfile `RUN` lines. **Order is preserved verbatim.** |
| `system_apt_packages` | list[str] | no | Extra apt packages folded into the base image's single `apt-get install`. An `apt_install` step whose packages are all listed here is skipped, so nothing installs twice. |
| `third_party_clones` | list | no | Repos cloned to `/opt/third_party/<name>` at build time, rendered *before* `installation_steps`. |
| `post_install_hooks` | list | no | Commands added to `entrypoint.sh` after its editable install, i.e. run at container start against the mounted source. |
| `runtime_mounts` | list | no | Compose volumes inserted above the `EXTENSION_VOLUME_INSERT_ABOVE` anchor. |
| `runtime_env_vars` | list | no | Compose environment entries inserted above `EXTENSION_ENV_INSERT_ABOVE`; one whose key the template sets replaces that default. |
| `evidence` | object | yes | Quotes and ambiguities. This is what makes the plan auditable. |

## Install steps

```json
{"kind": "uv_sync", "args": ["--frozen", "--no-install-project"]}
{"kind": "uv_pip_install", "args": ["<package>==<version>"]}
{"kind": "apt_install", "pkgs": ["<package>"]}
{"kind": "git_clone", "url": "https://...", "dest": "/opt/third_party/X", "commit": "abc123"}
{"kind": "shell", "cmd": "cd /opt/third_party/X && uv pip install -e ."}
```

| kind | Renders to |
|---|---|
| `uv_sync` | `RUN uv sync <args>`, with `--active` and `--index-strategy unsafe-best-match` added if absent |
| `uv_pip_install` | `RUN uv pip install <args> --index-strategy unsafe-best-match` |
| `apt_install` | `RUN apt-get update && apt-get install -y <pkgs> && rm -rf /var/lib/apt/lists/*` |
| `git_clone` | `RUN git clone <url> <dest> && (cd <dest> && git checkout <commit>)` |
| `shell` | `RUN <cmd>` verbatim — you own the shell semantics, including any `&&` chaining |

Do not duplicate or remove what the renderer adds:

- **`--active`** makes `uv sync` install into `/opt/venv`, the environment the image runs.
- **`--index-strategy unsafe-best-match`** lets a version come from any configured index. Put
  it on every uv command written by hand: in `shell`, `post_clone`, a hook or the Dockerfile.
- **`shlex.quote`** covers `uv_pip_install` args, `apt_install` packages and
  `system_apt_packages`. Write each as one plain string; do not pre-escape it.

If any `uv_sync` or `uv_pip_install` step exists, the renderer prepends `WORKDIR /build` and a
`COPY` of whichever of `pyproject.toml`, `uv.lock`, `requirements.txt`, `setup.py` the probe
actually found. Nothing else of the repo's source is present at build time.

**The install happens in two phases, and the plan owns only the first.** At build time, in
`/build`, you install the repo's *dependencies*, never the repo's own package —
`uv sync --frozen --no-install-project`, or, when there is no lockfile, `["-r", "pyproject.toml"]`
(plus `"--extra", "<name>"` for each extra the docs select). `/build` holds only the copied
manifests, so `-r pyproject.toml` is allowed only when uv reads the dependencies without the
build backend: a `[project]` table whose `dynamic` names neither `dependencies` nor
`optional-dependencies`. Otherwise (dependencies only under `[tool.poetry]`, say) the args are
the declared requirements, one PEP 508 string each. `check_rendered.py` and the fallback apply
the same rule. At container start, `entrypoint.sh` runs `uv pip install -e .` against the real
mounted source, so the interpreter imports it, not `/build`.

## Third-party clones, post-install hooks, runtime mounts and env vars

```json
{"url": "https://github.com/<org>/<repo>.git", "commit": "<commit>",
 "dest": "/opt/third_party/<repo>",
 "post_clone": "cd /opt/third_party/<repo> && uv pip install . --index-strategy unsafe-best-match"}

{"kind": "shell", "cmd": "huggingface-cli download org/model --local-dir /workspace/ckpt",
 "when": "first_run"}

{"host": "../../<sibling>", "container": "/workspace/<sibling>", "ro": false,
 "evidence": "README: extract <sibling> next to the repo"}

{"key": "<NAME>", "value": "<value>", "evidence": "README: ..."}
```

`post_install_hooks` with `when: "first_run"` are wrapped in a `/tmp/.nautilus.first-run`
sentinel guard; `when: "every_run"` are unconditional. This is the only place an install
command may legitimately reference `/workspace/<project>`, because by then the source is
mounted. `entrypoint.sh` runs under `set -e`. A hook that needs a sibling mount must, when the
mount is absent, print a warning and still let the container start.

`runtime_mounts` `host` paths are written into compose verbatim and resolved relative to the
compose file's directory, so `../../<sibling>` is a sibling of the repo. Use a runtime mount
only for dependencies that *cannot* be cloned: a closed-source or binary-only download, a local
dataset directory, a download cache. Anything cloneable belongs in `third_party_clones`, so the image stays
self-contained. A repo that loads models or datasets from the Hugging Face Hub gets its cache
as a runtime mount: `container` is `/root/.cache/huggingface`, and `host` is the directory the
user names, else the path in `HF_HOME` when it is set, else `${HOME}/.cache/huggingface`. The
renderer injects the IsaacGym sibling mount automatically when the `is_isaacgym` quirk fires; an explicit entry with the same `host`
replaces it.

A setting that varies by host, such as the rendering backend, goes in `runtime_env_vars` rather
than a Dockerfile `ENV`, so that changing it needs no rebuild.

## Evidence

```json
"evidence": {
  "readme_quotes": ["## Installation\n```\npip install -r requirements.txt\n```"],
  "dockerfile_quotes": ["RUN pip install <package> --index-url <url>"],
  "ambiguities": ["README says 'install pytorch matching your CUDA' with no version — used the probe's CUDA version"]
}
```

Every step that came from prose rather than from a dependency file needs at least one quote in
`readme_quotes` or `dockerfile_quotes`. A step with neither is a guess, and a guess belongs in
`ambiguities` with the default you picked, so that whoever reads the receipt can see which
decisions were yours rather than the repo's. So does every departure from the repo's own pins,
including the versions in any lockfile it ships (`poetry.lock`, `Pipfile.lock`): name each
package with both versions.

When the README and a shipped Dockerfile disagree, prefer the Dockerfile and quote the line.

## Quirks and their criteria

`probe.json:quirks` is computed by regex over `pyproject.toml`, `requirements.txt`, `uv.lock`,
`setup.py` and `setup.cfg`, comments excluded, and over the commands in the plan, once there is
one. `quirk_sources` gives the file and the text that triggered each. `render` stops when the
plan or these files trigger a quirk that `probe.json` lacks: run `probe` again with the same
flags, and make the plan meet the new criterion.

Where the third column says "nothing", meeting the criterion is the plan's job. When the README
or a shipped Dockerfile prescribes a command for it, use that exact command once and record the
quote. Check each criterion in the running container, after `/tmp/entrypoint_done` exists.

A criterion is `not applicable` only if every entry in the quirk's `quirk_sources` names a
package for which all of these hold, and `install.md` shows the output or lines that say so:

- `uv pip show <package>` in the container does not find it;
- in the plan's commands and the files above except `uv.lock`, every line that names it is no
  requirement, or one that the repo's documented install in the container does not select (an
  extra, a group or a marker);
- with a `uv.lock`, every branch that this prints, for the container's Python version, ends in
  an unselected extra or group: `uv tree --frozen --all-groups --python-platform linux
  --python-version <x.y> --invert --package <package>`.

| quirk | trigger | what the renderer does | criterion |
|---|---|---|---|
| `needs_setuptools_pin` | sapien, mujoco-py, robosuite, rl-games, isaacgym: packages that import `pkg_resources` | nothing when there is a plan | `import pkg_resources` succeeds |
| `has_flash_attn` | `flash-attn` in deps | nothing beyond `needs_devel_base` | `import flash_attn` succeeds, at the version the repo names |
| `needs_render_libs` | mujoco, robosuite, gymnasium, panda3d | nothing | the skill's **Frame** check, for each renderer the repo uses |
| `needs_devel_base` | flash-attn, apex, mamba-ssm, or `--cuda-variant devel` | uses the `devel` base image | `nvcc --version` succeeds; each CUDA extension built imports |
| `needs_torch_cuda_arch` | set with `needs_devel_base` | sets `CUDA_HOME` and `TORCH_CUDA_ARCH_LIST` | each CUDA extension built runs one operation on this GPU |
| `needs_vulkan_icd` | sapien, mani_skill | installs a Vulkan apt block, copies `nvidia_icd.json` and `nvidia_layers.json` into the image | Vulkan lists the NVIDIA GPU (`vulkaninfo`), and the **Frame** check holds |
| `is_isaacgym` | `isaacgym` in deps | see `isaacgym.md` | see `isaacgym.md` |
| `has_third_party_sim` | a `<sim> @ <ref>` dependency: robosuite, gymnasium-robotics, coppeliasim, robocasa | nothing; choose `runtime_mounts` or `third_party_clones` | the simulator imported is the `<ref>` the repo names |
| `is_jax_repo` | flax or optax in deps, or jax without torch | nothing; smoke tier 1 probes jax instead of torch | tier 1 reports `gpu_runtime: jax` and `jax_cuda: pass` |

## What must never be an install step

`installation_steps` become build-time `RUN` lines. At build time `/workspace/<project>` is
**empty** — the repo is mounted by compose at container start, not copied into the image. No
step may reference it, for example:

```json
{"kind": "shell", "cmd": "cd /workspace/<project> && uv pip install -e ."}
```

`entrypoint.sh` already runs the editable install on every container start. A different
editable-install command goes in a `post_install_hooks` entry, which runs after it. An install
that needs a sibling mount is a hook too.
