# What each host gives you, and what nautilus does without it

Nautilus ships as an [Agent Skills](https://agentskills.io/specification) package and runs
unmodified on Claude Code, Codex CLI, OpenCode and OpenHands. The skills themselves are
portable; the machinery around them is not. Nothing whose absence changes an *outcome* is
allowed to live in that machinery — this file exists so you can tell a missing convenience
from a missing capability.

| | Claude Code | Codex CLI | OpenCode | OpenHands |
|---|---|---|---|---|
| Reads `SKILL.md` | yes | yes | yes | yes |
| Subagents | yes | yes, opt-in | yes | yes |
| MCP client | yes | yes, but not for a plugin-shipped stdio server | yes | yes, per-skill |
| Hooks | yes | no | yes | no |
| Slash commands | yes | converted to skills | yes | via `inputs:` |
| Per-tool allowlist honoured | yes | via config | no | no |

## The registry MCP server, and why Codex does not get it

Codex registers the plugin's server and launches it, but never tells it where the plugin
lives: `${CLAUDE_PLUGIN_ROOT}` and `${PLUGIN_ROOT}` arrive unexpanded and relative paths
resolve against the session directory. The failure surfaces as `MCP startup failed:
handshaking with MCP server failed: connection closed`; the server itself is fine.

So on Codex there is no registry. Say it once, in the problems log, and carry on: nothing in
nautilus needs the registry to reach an outcome. What you lose is the pinned image, commit
and spec you would otherwise have read off an entry — recover them from the repo you are
handed (its `.nautilus/`, its `history.md`) and record where you got them.

## Delegation

Every host can run subagents, so "one stage, one subagent" is available everywhere. Two
wrinkles:

- **Codex requires an explicit request.** Its base prompt injects a guard telling the model
  not to spawn subagents *unless a skill, `AGENTS.md`, or the user asks for it*. A nautilus
  skill saying "delegate this stage" is exactly that request; without it, Codex silently runs
  everything in one thread.
- **Nesting is fine.** Claude Code allows subagents to spawn subagents to depth 3 by default,
  and Codex's own prompt says sub-agents may spawn their own. If a stage naturally splits,
  split it.

Pass **paths** to a subagent, never findings. A subagent that receives `repo_path` and reads
the repo is reproducible; one that receives a summary of the repo inherits whatever the
summary got wrong.

## Hooks

Claude Code and OpenCode only. `plugins/nautilus/hooks/` truncates noisy output, refuses
obviously destructive shell commands, and keeps a turn open while the session holds an
explicit `hold.py add` wait (per session, never inferred from a command). On Codex and
OpenHands none of that runs, so every rule that must hold is in the skills as an instruction;
follow it whether or not a hook would have caught you.

## MCP

All four hosts are MCP clients, but they are configured differently, and OpenHands is the
awkward one: for a skill in AgentSkills format it takes MCP servers **only** from a
`.mcp.json` sibling to that skill's `SKILL.md`. The plugin's server is declared once at
`plugins/nautilus/.mcp.json`, which Claude Code, Codex and OpenCode pick up and OpenHands does
not.

Practical consequence: on OpenHands the registry tools may be absent. Say so once and carry
on — no nautilus skill requires the registry to complete its work. See
`references/registry-tools.md` for what you lose.
