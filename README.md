# nautilus

Nautilus takes a GPU Python robot-learning repository from clone to a reproducible
evaluation: it builds and smoke-tests a Docker image, wires the benchmark's evaluation entry
point, exposes a policy as an inference server, and runs the policy against the benchmark —
reporting whatever the run actually produced.

It is an [Agent Skills](https://agentskills.io/specification) plugin. The same `skills/` tree
runs on **Claude Code**, **Codex CLI**, **OpenCode** and **OpenHands** with no build step and
no per-host fork.

> **Status:** this branch is a ground-up rewrite. The repository layout, manifests and CI
> gates are in place; `plugins/nautilus/skills/` is being authored. Until it lands, the
> carried-over `commands/` and `agents/` describe the previous version's behaviour.

## What it does

| Skill | Use it when |
|---|---|
| `nautilus-router` | The task spans more than one skill, or it is unclear which applies. |
| `dockerize-repo` | A repo has to become a working, GPU-capable container image. |
| `package-benchmark` | A simulation benchmark needs a runnable evaluation entry point and a declared observation/action spec. |
| `serve-policy` | A policy must answer `get_action` over the `policy-websocket` protocol. |
| `cross-eval` | A policy must be evaluated against a benchmark it was not trained on. |
| `train-policy` | A policy must be trained or finetuned on a benchmark-native or LeRobot dataset. |
| `karpathy-guidelines` | Any code is being written or reviewed. |

Plus an MCP server holding the curated registry of verified benchmark and policy images, and
a set of deterministic Python CLIs under `plugins/nautilus/lib/` that the skills call for
anything that must be reproducible rather than reasoned about.

## Thirty-second demo

```bash
git clone https://github.com/YufengJin/claude-nautilus.git ~/nautilus
cd /path/to/some/robot-learning-repo

claude --plugin-dir ~/nautilus/plugins/nautilus \
  "Dockerize this repo for my GPU and prove the smoke test passes."
```

Nautilus probes the repo for its CUDA and Python constraints, drafts an install plan from the
README, renders `docker/`, builds, and runs a two-tier smoke test inside the container
(`nvidia-smi`, then a real import of the package under test). You get a working image and an
`install.md` recording exactly how it was built — or a specific failure, never a claim of
success it cannot support.

## Prerequisites

| Tool | Why | Sudo |
|---|---|---|
| `uv` | Starts the MCP registry server without a per-host virtualenv. | no |
| Docker + Compose v2 | Runs benchmark and policy containers. | yes |
| NVIDIA Container Toolkit | Passes the host GPU into containers; the driver alone is not enough. | yes |

`nvidia-smi` must already print your GPU. On Ubuntu/Debian,
`sudo ./plugins/nautilus/lib/install/install_prerequisites.sh` installs the three in order,
skipping whatever is already present; log out and back in afterwards so the `docker` group
takes effect.

## Install

### Claude Code

```bash
claude plugin marketplace add YufengJin/claude-nautilus
claude plugin install nautilus@nautilus
```

For local development, skip the marketplace and point at the plugin directly:

```bash
claude --plugin-dir /path/to/claude-nautilus/plugins/nautilus
```

### Codex CLI

Codex reads `.agents/skills/` from the current directory and from the repo root, following
symlinks. Link the plugin's skills into the project you are working on:

```bash
mkdir -p .agents
ln -s /path/to/claude-nautilus/plugins/nautilus/skills .agents/skills
codex "Dockerize this repo and run the smoke test."
```

Invoke a skill explicitly with `$skill-name`, e.g. `codex '$dockerize-repo containerize this'`.
To register the MCP registry server, add to `~/.codex/config.toml`:

```toml
[mcp_servers.nautilus]
command = "uv"
args = ["run", "--no-project", "--with", "mcp[cli]>=1.0.0", "--with", "pyyaml",
        "python", "/path/to/claude-nautilus/plugins/nautilus/mcp/nautilus/server.py"]
```

### OpenCode

OpenCode scans `.opencode/skills/`, `.claude/skills/` and `.agents/skills/`, so either
symlink above works. To use the tree without symlinking, name it in `opencode.json`:

```json
{ "skills": { "paths": ["/path/to/claude-nautilus/plugins/nautilus/skills"] } }
```

```bash
opencode run --format json "Serve this policy over policy-websocket."
```

### OpenHands

OpenHands searches `<work_dir>/.agents/skills/` and the repo root, and reads `AGENTS.md`
as an always-on skill:

```bash
mkdir -p .agents
ln -s /path/to/claude-nautilus/plugins/nautilus/skills .agents/skills
openhands "Evaluate this policy on LIBERO and report the success rate."
```

## Layout

```
.claude-plugin/marketplace.json     the repo root IS the marketplace
.agents/plugins/marketplace.json    cross-CLI registration
AGENTS.md                           canonical repo context (CLAUDE.md symlinks to it)
README.md  ARCHITECTURE.md  CONTRIBUTING.md
plugins/nautilus/
  .claude-plugin/plugin.json        no "version" key: installs track the git SHA
  .codex-plugin/plugin.json
  skills/                           THE SOURCE OF TRUTH
  .agents/skills -> ../skills       Codex, OpenCode, OpenHands
  .claude/skills -> ../skills       Claude Code project scope, OpenCode
  commands/ agents/                 Claude Code wrappers
  hooks/                            Claude Code + OpenCode only, never load-bearing
  lib/                              deterministic Python CLIs, incl. lib/ci/ gates
  mcp/nautilus/  .mcp.json          registry MCP server
  templates/ references/ tests/     carry-over, being folded into skills/
evals/cases/                        per-skill trigger and behaviour cases
tests/{claude-code,codex,opencode,openhands}/
.github/workflows/validate.yml
```

`ARCHITECTURE.md` explains why one tree plus two symlinks plus three manifests, and what each
host actually reads.

## Contributing

Read `CONTRIBUTING.md` before writing a skill. The two rules that get broken most: a
`description` says *what and when*, never the workflow; and a `SKILL.md` body over 8 KB is
silently truncated by Codex. Both are enforced in CI.

## License

MIT.
