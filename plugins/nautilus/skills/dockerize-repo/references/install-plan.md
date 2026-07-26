# The install plan

`<repo>/.nautilus/install_plan.json` is the structured digest of every install-relevant
instruction found in the repo's README, its other markdown, and any Dockerfile it ships.
`render_base.py render` turns it into the Dockerfile's install block. Without a plan the
renderer falls back to a crude heuristic — `uv sync --frozen` when `uv.lock` exists, otherwise
`uv pip install .` — which is right for perhaps a quarter of real repos.

- [Top-level fields](#top-level-fields)
- [Install steps](#install-steps)
- [Third-party clones, post-install hooks, runtime mounts and env vars](#third-party-clones-post-install-hooks-runtime-mounts-and-env-vars)
- [Evidence](#evidence)
- [Quirk to step](#quirk-to-step)
- [What must never be an install step](#what-must-never-be-an-install-step)
- [Worked examples](#worked-examples)

## Top-level fields

| Field | Type | Required | Meaning |
|---|---|---|---|
| `primary_install_strategy` | enum | yes | `uv-sync-frozen`, `uv-pip-requirements`, `uv-pip-editable` or `mixed`. Audit only — the actual commands come from `installation_steps`. |
| `installation_steps` | list | yes | Ordered Dockerfile `RUN` lines. **Order is preserved verbatim.** |
| `system_apt_packages` | list[str] | no | Extra apt packages folded into the base image's single `apt-get install`. An `apt_install` step whose packages are all listed here is skipped, so nothing installs twice. |
| `third_party_clones` | list | no | Repos cloned to `/opt/third_party/<name>` at build time, rendered *before* `installation_steps`. |
| `post_install_hooks` | list | no | Commands appended to `entrypoint.sh`, i.e. run at container start against the mounted source. |
| `runtime_mounts` | list | no | Compose volumes inserted above the `EXTENSION_VOLUME_INSERT_ABOVE` anchor. |
| `runtime_env_vars` | list | no | Compose environment entries inserted above `EXTENSION_ENV_INSERT_ABOVE`. |
| `evidence` | object | yes | Quotes and ambiguities. This is what makes the plan auditable. |

## Install steps

```json
{"kind": "uv_sync", "args": ["--frozen", "--no-install-project"]}
{"kind": "uv_pip_install", "args": ["--no-build-isolation", "flash-attn==2.5.6"]}
{"kind": "apt_install", "pkgs": ["libegl1", "libosmesa6"]}
{"kind": "git_clone", "url": "https://...", "dest": "/opt/third_party/X", "commit": "abc123"}
{"kind": "shell", "cmd": "cd /opt/third_party/X && uv pip install -e ."}
```

| kind | Renders to |
|---|---|
| `uv_sync` | `RUN uv sync <args>` — the renderer inserts `--active` if absent |
| `uv_pip_install` | `RUN uv pip install <args> --index-strategy unsafe-best-match` |
| `apt_install` | `RUN apt-get update && apt-get install -y <pkgs> && rm -rf /var/lib/apt/lists/*` |
| `git_clone` | `RUN git clone <url> <dest> && (cd <dest> && git checkout <commit>)` |
| `shell` | `RUN <cmd>` verbatim — you own the shell semantics, including any `&&` chaining |

Two renderer behaviours you can rely on and should not duplicate:

- **`--active` on every `uv sync`.** Without it uv creates `/build/.venv` instead of writing
  into the `/opt/venv` the Dockerfile already made, and every torch import fails at smoke
  tier 1 with no obvious cause.
- **`shlex.quote` on `uv_pip_install` args and `apt_install` packages.** Write
  `"setuptools>=62.3,<81"` as a plain string; the renderer stops `sh` reading `<` as a
  redirection. Do not pre-escape it yourself.

If any `uv_sync` or `uv_pip_install` step exists, the renderer prepends `WORKDIR /build` and a
`COPY` of whichever of `pyproject.toml`, `uv.lock`, `requirements.txt`, `setup.py` the probe
actually found. Nothing else from the repo is present at build time.

**The install happens in two phases, and the plan owns only the first.** At build time, in
`/build`, you install the repo's *dependencies* — `uv sync --frozen --no-install-project`, or
`uv pip install .` when there is no lockfile. At container start, `entrypoint.sh` runs
`uv pip install -e .` against the real mounted source. So write `["."]`, never `["-e", "."]`:
an editable install of `/build` pins the package to a directory holding one `pyproject.toml`,
and the real source never becomes importable.

## Third-party clones, post-install hooks, runtime mounts and env vars

```json
{"url": "https://github.com/haosulab/SAPIEN.git", "commit": "v3.0.0.dev",
 "dest": "/opt/third_party/SAPIEN", "post_clone": "cd /opt/third_party/SAPIEN && uv pip install -e ."}

{"kind": "shell", "cmd": "huggingface-cli download org/model --local-dir /workspace/ckpt",
 "when": "first_run"}

{"host": "../../isaacgym", "container": "/workspace/isaacgym", "ro": false,
 "evidence": "README: extract IsaacGym next to the repo"}

{"key": "MUJOCO_GL", "value": "egl", "evidence": "auto: needs_render_libs quirk"}
```

`post_install_hooks` with `when: "first_run"` are wrapped in a `/tmp/.nautilus.first-run`
sentinel guard; `when: "every_run"` are unconditional. This is the only place an install
command may legitimately reference `/workspace/<project>`, because by then the source is
mounted.

`runtime_mounts` `host` paths are written into compose verbatim and resolved relative to the
compose file's directory, so `../../isaacgym` is a sibling of the repo. Use a runtime mount
only for dependencies that *cannot* be cloned — IsaacGym Preview 4 (closed source),
CoppeliaSim (binary tarball), a local dataset directory. Anything cloneable belongs in
`third_party_clones`, so the image stays self-contained. The renderer injects the IsaacGym
sibling mount automatically when the `is_isaacgym` quirk fires; an explicit duplicate is
skipped.

## Evidence

```json
"evidence": {
  "readme_quotes": ["## Installation\n```\npip install --no-build-isolation flash-attn==2.5.6\n```"],
  "dockerfile_quotes": ["RUN pip install torch==2.3.0+cu121 --index-url https://download.pytorch.org/whl/cu121"],
  "ambiguities": ["README says 'install pytorch matching your CUDA' with no version — used cu121 from the probe"]
}
```

Every step that came from prose rather than from a dependency file needs at least one quote in
`readme_quotes` or `dockerfile_quotes`. A step with neither is a guess, and a guess belongs in
`ambiguities` with the default you picked, so that whoever reads the receipt can see which
decisions were yours rather than the repo's.

When the README and a shipped Dockerfile disagree, prefer the Dockerfile — it is executable and
therefore was true at least once — and quote the line.

## Quirk to step

`probe.json:quirks` is computed by regex over the concatenation of `pyproject.toml`,
`requirements.txt`, `uv.lock`, `setup.py` and `setup.cfg`. Emit the step below **unless** the
README or a shipped Dockerfile already prescribes the same fix; in that case use their exact
command and record the quote, so nothing installs twice.

| quirk | trigger | plan entry |
|---|---|---|
| `needs_setuptools_pin` | sapien, mujoco-py, robosuite, rl-games, isaacgym | `uv_pip_install ["--no-deps", "setuptools>=62.3,<81"]`, **before every other step** |
| `has_flash_attn` | `flash-attn` in deps | `uv_pip_install ["--no-build-isolation", "flash-attn==<version from deps>"]` |
| `needs_render_libs` | mujoco, robosuite, gymnasium, panda3d | `apt_install ["libegl1", "libosmesa6", "libgl1", "libglib2.0-0"]` |
| `needs_devel_base` | flash-attn, apex, mamba-ssm | none — the base image variant flips to `devel` |
| `needs_torch_cuda_arch` | implied by `needs_devel_base` | none — the Dockerfile gains `CUDA_HOME` and `TORCH_CUDA_ARCH_LIST` |
| `needs_vulkan_icd` | sapien, mani_skill | none — the Dockerfile gains the libvulkan apt block and copies `nvidia_icd.json` / `nvidia_layers.json` |
| `is_isaacgym` | `isaacgym` in deps | none — see `isaacgym.md`; the probe locks Python 3.8 / CUDA 11.8 / Ubuntu 20.04 and adds the sibling mount |
| `has_third_party_sim` | a `<sim>@<rev>` dependency | informational — decide between `runtime_mounts` and `third_party_clones` |
| `is_jax_repo` | jax in deps | none — but expect `LD_LIBRARY_PATH` work; see `build-and-smoke-failures.md` |

`needs_setuptools_pin` exists because those packages import `pkg_resources`, which setuptools
81 removed. It has to be the first install step: once a later resolve pulls setuptools 81 in as
a transitive dependency, pinning afterwards does not undo the import failure.

## What must never be an install step

`installation_steps` become build-time `RUN` lines. At build time `/workspace/<project>` is
**empty** — the repo is mounted by compose at container start, not copied into the image.
These all fail:

```json
{"kind": "shell", "cmd": "cd /workspace/robocasa && uv pip install -e ."}
{"kind": "shell", "cmd": "cd /workspace/<repo> && python setup.py develop"}
{"kind": "shell", "cmd": "cd /workspace/<repo> && pre-commit install"}
```

The rendered `entrypoint.sh` already runs `uv pip install -e .` against the mounted source on
first start. Putting it in the plan is both redundant and fatal.

If the editable install needs special flags (`--no-deps`, `--no-build-isolation`), add a
`post_install_hooks` entry that re-runs it with those flags after first-run. If an install step
needs a sibling-mounted dependency, it must be a post-install hook with an existence guard:

```json
{"kind": "shell", "when": "first_run",
 "cmd": "if [ -d /opt/third_party/isaacgym/python ]; then cd /opt/third_party/isaacgym/python && uv pip install -e .; else echo 'WARN: isaacgym not mounted'; fi"}
```

## Worked examples

**A repo with a lockfile and nothing unusual.** No prose-derived steps, so no quotes. Output is
identical to the no-plan fallback.

```json
{
  "primary_install_strategy": "uv-sync-frozen",
  "installation_steps": [
    {"kind": "uv_sync", "args": ["--frozen", "--no-install-project", "--active"]}
  ],
  "evidence": {"readme_quotes": [], "dockerfile_quotes": [], "ambiguities": []}
}
```

**flash-attn plus render libs plus a checkpoint download (an OpenVLA-shaped repo).**

```json
{
  "primary_install_strategy": "mixed",
  "system_apt_packages": ["libegl1", "libosmesa6"],
  "installation_steps": [
    {"kind": "uv_pip_install", "args": ["--no-deps", "setuptools>=62.3,<81"]},
    {"kind": "uv_sync", "args": ["--frozen", "--no-install-project"]},
    {"kind": "uv_pip_install", "args": ["--no-build-isolation", "flash-attn==2.5.6"]}
  ],
  "post_install_hooks": [
    {"kind": "shell", "when": "first_run",
     "cmd": "huggingface-cli download openvla/openvla-7b --local-dir /workspace/ckpt"}
  ],
  "evidence": {
    "readme_quotes": [
      "pip install --no-build-isolation flash-attn==2.5.6",
      "Download the checkpoint: huggingface-cli download openvla/openvla-7b ..."
    ],
    "dockerfile_quotes": [],
    "ambiguities": ["README pins flash-attn 2.5.6, pyproject leaves it unpinned — used the README pin"]
  }
}
```

`needs_setuptools_pin` fired and the README was silent, so the step was synthesised.
`has_flash_attn` fired and the README named a version, so the README's command was used and
quoted instead.

**A third-party C++ build (a SAPIEN/ManiSkill-shaped repo).**

```json
{
  "primary_install_strategy": "uv-pip-editable",
  "system_apt_packages": ["libvulkan1", "libvulkan-dev", "vulkan-tools"],
  "third_party_clones": [
    {"url": "https://github.com/haosulab/SAPIEN.git", "commit": "v3.0.0.dev",
     "dest": "/opt/third_party/SAPIEN",
     "post_clone": "cd /opt/third_party/SAPIEN && uv pip install -e . --index-strategy unsafe-best-match"}
  ],
  "installation_steps": [
    {"kind": "uv_pip_install", "args": ["--no-deps", "setuptools>=62.3,<81"]},
    {"kind": "uv_pip_install", "args": ["."]}
  ],
  "evidence": {
    "readme_quotes": ["Clone SAPIEN, checkout v3.0.0.dev, then `pip install -e .`"],
    "dockerfile_quotes": [],
    "ambiguities": []
  }
}
```
