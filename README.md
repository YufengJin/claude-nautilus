# nautilus

Nautilus takes a GPU Python robot-learning repository from clone to a reproducible
evaluation: it builds and smoke-tests a Docker image, wires the benchmark's evaluation entry
point, exposes a policy as an inference server, and runs the policy against the benchmark —
reporting whatever the run actually produced.

It is an [Agent Skills](https://agentskills.io/specification) plugin. The same `skills/` tree
runs on **Claude Code**, **Codex CLI**, **OpenCode** and **OpenHands** with no build step and
no per-host fork. It ships seven skills (the skill map is in `AGENTS.md`), an MCP server
holding the curated registry of verified benchmark images, and deterministic Python CLIs
under `plugins/nautilus/lib/` for anything that must be reproducible rather than reasoned
about.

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

`nvidia-smi` must already print your GPU. Install the rest from upstream:
[uv](https://docs.astral.sh/uv/getting-started/installation/),
[Docker Engine](https://docs.docker.com/engine/install/),
[NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html).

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
To register the MCP registry server, add to `~/.codex/config.toml` (the server pins its own
dependencies in its PEP 723 header):

```toml
[mcp_servers.nautilus]
command = "uv"
args = ["run", "--no-project",
        "/path/to/claude-nautilus/plugins/nautilus/mcp/nautilus/server.py"]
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

## Contributing

`AGENTS.md` maps the repo, `ARCHITECTURE.md` explains why it is shaped that way, and
`CONTRIBUTING.md` holds the authoring rules. Read the last one before writing a skill.

## License

MIT.
