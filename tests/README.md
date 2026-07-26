# Per-host integration tests

One directory per supported CLI. These answer "does the plugin load and fire on this host",
which is a different question from "is the skill well written" (`plugins/nautilus/lib/ci/`)
and from "does the library work" (`plugins/nautilus/tests/`).

| Directory | What it must prove |
|---|---|
| `claude-code/` | The plugin installs from the root marketplace and from `--plugin-dir`; skills, commands, agents, hooks and the MCP server all register; the symlinked `.claude/skills` survives the install cache. |
| `codex/` | `.agents/skills` is discovered through the symlink; a `$skill-name` invocation loads the body; no `SKILL.md` is truncated in the rendered prompt input. |
| `opencode/` | Skills are discovered via `.claude/skills` and `.agents/skills`. Verify with `opencode debug skill`, never `GET /api/skill` — the HTTP endpoint under-reports and omits exactly those two directories. |
| `openhands/` | `.agents/skills` loads through the SDK; `AGENTS.md` is picked up as an always-on skill; per-skill `.mcp.json` resolves. |

Each host has its own way of proving a skill was really selected rather than merely listed.
The reliable pattern is a probe skill whose body demands a unique token, then asserting the
token appears in the transcript — listing a skill and loading its body are separate events on
every one of these hosts.

These tests need the corresponding CLI installed and are not run by
`.github/workflows/validate.yml`.
