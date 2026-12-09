# What each host provides

The skills are the same on all four hosts; the machinery around them is not. No outcome
depends on that machinery, so a missing mechanism is a missing convenience.

| | Claude Code | Codex CLI | OpenCode | OpenHands |
|---|---|---|---|---|
| Reads `SKILL.md` | yes | yes | yes | yes |
| Subagents | yes | on explicit request | yes | yes |
| MCP client | yes | yes, but not for a plugin-shipped stdio server | yes | yes, per-skill |
| Hooks | yes | no | yes | no |
| Slash commands | yes | converted to skills | yes | via `inputs:` |
| Per-tool allowlist honoured | yes | via config | no | no |

- **Subagents.** Where a host spawns them only when a skill, `AGENTS.md` or the user asks, a
  nautilus skill saying "delegate this stage" is that explicit request.
- **Hooks.** `plugins/nautilus/hooks/` folds the long output of a command that succeeds,
  refuses obviously destructive shell commands, and keeps a turn open while the session holds
  an explicit `hold.py add` wait (per session, never inferred from a command). Every rule that
  must hold is also an instruction in a skill: follow it whether or not a hook would catch you.
- **MCP.** The router says what to do when no registry tool is available;
  `plugins/nautilus/mcp/README.md` says how each host registers the server.
