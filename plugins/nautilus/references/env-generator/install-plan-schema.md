# InstallationPlan schema

`<repo>/.nautilus/install_plan.json` is the agent's structured digest of every install-relevant instruction it found in `README.md` and friends. The renderer (`render_base.py render`) consumes it together with `probe.json` to emit the Dockerfile install block. If `install_plan.json` is missing the renderer falls back to the legacy Option A / Option C heuristic (uv.lock present → `uv sync --frozen`; else `uv pip install .`).

## Top-level fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `primary_install_strategy` | enum | yes | `uv-sync-frozen` / `uv-pip-requirements` / `uv-pip-editable` / `mixed`. Audit-only — renderer derives actual commands from `installation_steps`. |
| `system_apt_packages` | `list[str]` | no | Extra apt packages beyond the base group. Renderer prepends to the existing `EXTRA_APT_PACKAGES` slot. |
| `third_party_clones` | `list[ThirdPartyClone]` | no | Repos cloned to `/opt/third_party/<name>`. See schema below. |
| `installation_steps` | `list[InstallStep]` | yes | Ordered Dockerfile `RUN` lines. **The order is preserved verbatim.** |
| `post_install_hooks` | `list[PostHook]` | no | Commands appended to `entrypoint.sh` under a first-run sentinel. |
| `runtime_mounts` | `list[RuntimeMount]` | no | Compose volume mounts inserted into `docker-compose.{headless,x11}.yaml` above the `EXTENSION_VOLUME_INSERT_ABOVE` anchor. Used for sibling-mounted closed-source deps (IsaacGym, CoppeliaSim) that cannot be cloned at build time. |
| `runtime_env_vars` | `list[RuntimeEnvVar]` | no | Compose environment vars inserted above the `EXTENSION_ENV_INSERT_ABOVE` anchor. |
| `evidence` | `Evidence` | yes | Audit trail: README quotes + flagged ambiguities for AskUserQuestion. |

### `InstallStep`

```json
{"kind": "uv_sync|uv_pip_install|apt_install|git_clone|shell", "args": [...], "cmd": "..."}
```

| `kind` | Required field | Renders to |
|--------|----------------|------------|
| `uv_sync` | `args: list[str]` | `RUN uv sync {args}` |
| `uv_pip_install` | `args: list[str]` | `RUN uv pip install {args} --index-strategy unsafe-best-match` |
| `apt_install` | `pkgs: list[str]` | `RUN apt-get update && apt-get install -y {pkgs} && rm -rf /var/lib/apt/lists/*` |
| `git_clone` | `url`, `dest`, optional `commit` | `RUN git clone {url} {dest} && (cd {dest} && git checkout {commit})` |
| `shell` | `cmd: str` | `RUN {cmd}` (caller is responsible for any `&&` chaining) |

### `ThirdPartyClone`

```json
{"url": "...", "commit": "...", "dest": "/opt/third_party/<name>", "post_clone": "<shell>"}
```

Convenience wrapper. Equivalent to two `installation_steps`: a `git_clone` followed by a `shell`. Use it when the README explicitly groups them as "clone X to /opt/third_party then build it".

### `PostHook`

```json
{"kind": "shell", "cmd": "...", "when": "first_run|every_run"}
```

`first_run` is gated by `if [ ! -f /tmp/.nautilus.first-run ]; then ... ; touch /tmp/.nautilus.first-run; fi` in the rendered `entrypoint.sh`. `every_run` is unconditional.

### `RuntimeMount`

```json
{"host": "../../isaacgym", "container": "/workspace/isaacgym", "ro": false, "evidence": "<README quote>"}
```

`host` is the path written into compose verbatim (relative paths are resolved
against the docker-compose file's directory, so `../../isaacgym` is a sibling
of the project root). `ro` defaults to false. Use this for deps that **must**
be mounted at runtime rather than cloned at build time — IsaacGym Preview 4
(closed-source, ToS), CoppeliaSim (binary tarball), local dataset directories.
Do **not** use this for deps that can be `git clone`-d — those go in
`third_party_clones` so the image is self-contained.

The renderer auto-injects the IsaacGym sibling mount when `probe.json:quirks`
contains `is_isaacgym`, so the agent does not need to write it explicitly. An
explicit entry with the same `host` is treated as a duplicate and skipped.

### `RuntimeEnvVar`

```json
{"key": "TORCH_CUDA_ARCH_LIST", "value": "7.0;7.5;8.0;8.6;8.9;9.0+PTX", "evidence": "auto: needs_devel_base quirk"}
```

Compose-level env vars (visible to the running container, in addition to
Dockerfile `ENV` lines). Useful when the value should be tunable per-host
without rebuilding the image — e.g. `WANDB_ENTITY`, `HUGGINGFACE_HUB_CACHE`,
or `COPPELIASIM_ROOT` paired with a `runtime_mount`.

### `Evidence`

```json
{
  "readme_quotes":     ["...", "..."],
  "dockerfile_quotes": ["FROM nvidia/cuda:12.4.1-cudnn-devel-ubuntu22.04", "RUN pip install torch==2.3.0+cu121 --index-url https://download.pytorch.org/whl/cu121"],
  "ambiguities":       ["..."]
}
```

`readme_quotes` should contain ≥1 quote per `installation_steps` entry that came from prose. `dockerfile_quotes` plays the same role for steps mined from a repo-shipped Dockerfile (see env-generator agent doc Step 2b — the agent reads `probe.json:existing_dockerfiles` and quotes the exact `RUN apt-get install …` / `pip install --index-url …` / `git clone … && checkout <commit>` lines). Either source counts toward the ≥1 quote requirement; both can co-exist on the same step. `ambiguities` lists decisions where neither source pinned a value and the agent picked a default — these are surfaced to the user during the Step 4 confirmation.

`probe.json:existing_dockerfiles` is empty when the repo ships no Dockerfile → `dockerfile_quotes` is unused. The README-only path is the unchanged default; this field is purely additive.

## quirks → InstallStep mapping

`probe.json` exposes `quirks: list[str]`. The InstallationPlan extractor must check each entry and emit the corresponding `InstallStep` *unless* the README already prescribes the same fix. In that case the extractor records the README quote in `evidence.readme_quotes` and skips the synthesised step (no double-install).

| Quirk | Auto-injected step (if README silent) |
|-------|---------------------------------------|
| `needs_setuptools_pin` | `uv_pip_install --no-deps "setuptools>=62.3,<81"` *before* any other install |
| `has_flash_attn` | `uv_pip_install --no-build-isolation flash-attn==<version-from-deps>` |
| `needs_render_libs` | `apt_install libegl1 libosmesa6 libgl1 libglib2.0-0` |
| `needs_devel_base` | (handled at base-image layer; no install step) |
| `needs_torch_cuda_arch` | (handled at Dockerfile layer; renderer injects `ENV TORCH_CUDA_ARCH_LIST` and `ENV CUDA_HOME`) |
| `needs_vulkan_icd` | (handled at Dockerfile layer; renderer injects libvulkan apt block + COPYs `nvidia_icd.json` / `nvidia_layers.json`) |
| `is_isaacgym` | (handled at probe + renderer; locks Python 3.8 + CUDA 11.8 + ubuntu 20.04, renders `docker/setup.sh`, auto-adds sibling mount) |
| `has_third_party_sim` | (informational; extractor should consider whether the dep needs `runtime_mounts` rather than `third_party_clones`) |

## Worked example 1 — pure uv.lock simple repo

`evidence.readme_quotes` is empty because no prose-driven steps exist; the plan reduces to one `uv_sync` step. This is the back-compat path — output is bit-for-bit identical to today's `_OPTION_A_BLOCK`.

```json
{
  "primary_install_strategy": "uv-sync-frozen",
  "system_apt_packages": [],
  "third_party_clones": [],
  "installation_steps": [
    {"kind": "uv_sync", "args": ["--frozen", "--no-install-project", "--active"]}
  ],
  "post_install_hooks": [],
  "evidence": {
    "readme_quotes": [],
    "ambiguities": []
  }
}
```

## Worked example 2 — flash-attn + system libs + HF post-install (openvla-oft style)

```json
{
  "primary_install_strategy": "mixed",
  "system_apt_packages": ["libegl1", "libosmesa6"],
  "third_party_clones": [],
  "installation_steps": [
    {"kind": "apt_install", "pkgs": ["libegl1", "libosmesa6"]},
    {"kind": "uv_pip_install", "args": ["--no-deps", "setuptools>=62.3,<81"]},
    {"kind": "uv_sync", "args": ["--frozen", "--no-install-project", "--active"]},
    {"kind": "uv_pip_install", "args": ["--no-build-isolation", "flash-attn==2.5.6"]}
  ],
  "post_install_hooks": [
    {"kind": "shell",
     "cmd": "huggingface-cli download openvla/openvla-7b --local-dir /workspace/ckpt",
     "when": "first_run"}
  ],
  "evidence": {
    "readme_quotes": [
      "## Installation\n```\npip install --no-build-isolation flash-attn==2.5.6\n```",
      "Download the OpenVLA checkpoint: `huggingface-cli download openvla/openvla-7b ...`"
    ],
    "ambiguities": [
      "README pins flash-attn==2.5.6 but our pyproject.toml has it unpinned — used README's pin"
    ]
  }
}
```

Note: `needs_setuptools_pin` is in `quirks` AND the README is silent on it → extractor auto-injected the `setuptools>=62.3,<81` step. `has_flash_attn` is in `quirks` AND the README mentions flash-attn → extractor took the README's exact command (with `==2.5.6` pin) instead of synthesising one, recorded the quote.

## Worked example 3 — third-party C++ build (ManiSkill / SAPIEN style)

```json
{
  "primary_install_strategy": "uv-pip-editable",
  "system_apt_packages": ["libvulkan1", "libvulkan-dev", "vulkan-tools"],
  "third_party_clones": [
    {"url": "https://github.com/haosulab/SAPIEN.git",
     "commit": "v3.0.0.dev",
     "dest": "/opt/third_party/SAPIEN",
     "post_clone": "cd /opt/third_party/SAPIEN && pip install -e ."}
  ],
  "installation_steps": [
    {"kind": "apt_install", "pkgs": ["libvulkan1", "libvulkan-dev", "vulkan-tools"]},
    {"kind": "git_clone",
     "url": "https://github.com/haosulab/SAPIEN.git",
     "commit": "v3.0.0.dev",
     "dest": "/opt/third_party/SAPIEN"},
    {"kind": "shell", "cmd": "cd /opt/third_party/SAPIEN && uv pip install -e . --index-strategy unsafe-best-match"},
    {"kind": "uv_pip_install", "args": ["-e", "."]}
  ],
  "post_install_hooks": [],
  "evidence": {
    "readme_quotes": [
      "## SAPIEN install\nClone https://github.com/haosulab/SAPIEN.git, checkout v3.0.0.dev, then `pip install -e .`",
      "## Vulkan\nMake sure libvulkan1 and vulkan-tools are installed before running ..."
    ],
    "ambiguities": []
  }
}
```

## What NOT to put in `installation_steps`

`installation_steps` are rendered as build-time Dockerfile `RUN` lines. The repo's source is **mounted at runtime** via compose (`..:/workspace/<project>`), it is **not COPY-ed** into the image. So at build time `/workspace/<project>/` is empty.

**Wrong** — these will all fail at `docker build`:

```json
{"kind": "shell", "cmd": "cd /workspace/robocasa && uv pip install -e ."}
{"kind": "shell", "cmd": "cd /workspace/<repo> && python setup.py develop"}
{"kind": "shell", "cmd": "cd /workspace/<repo> && pre-commit install"}
```

The rendered `entrypoint.sh` already runs `uv pip install -e .` against the mounted source on first container start (see Dockerfile section 7 + entrypoint section 1). Putting it in the plan is redundant **and** breaks the build.

If the repo's editable install needs special flags (`--no-deps`, `--no-build-isolation`), add them to `entrypoint.sh` via a `shell` `post_install_hooks` entry that re-runs the install with the desired flags after first-run.

If the repo's install needs a sibling-mounted dependency (e.g. IsaacGym Preview 4 mounted at `/opt/third_party/isaacgym`), that volume is only present at **runtime**, not build time. Move that install step to `post_install_hooks` with a directory-existence guard:

```json
{"kind": "shell",
 "cmd": "if [ -d /opt/third_party/isaacgym/python ]; then cd /opt/third_party/isaacgym/python && uv pip install -e .; else echo 'WARN: isaacgym not mounted'; fi",
 "when": "first_run"}
```

## Renderer contract

`_render_install_block(plan, probe)` in `render_base.py`:

1. If `plan` is `None` → fall back to legacy `_OPTION_A_BLOCK` / `_OPTION_C_*` (today's behavior).
2. Else iterate `installation_steps` in order, emit one `RUN` line per step using the `kind → Dockerfile` mapping above.
3. `system_apt_packages` is **also** appended to the standalone `{{EXTRA_APT_PACKAGES}}` placeholder (so `apt-get install` happens once at the system layer rather than re-running for each step). The renderer skips `apt_install` steps whose `pkgs` are already covered by `system_apt_packages` to avoid double-install.
4. `third_party_clones` is rendered before `installation_steps` if both exist (clones first → install can `pip install -e /opt/third_party/X`).
5. `quirks`-derived auto-steps the extractor synthesised are already present in `installation_steps`; the renderer does not re-inject anything from `probe.quirks`.
