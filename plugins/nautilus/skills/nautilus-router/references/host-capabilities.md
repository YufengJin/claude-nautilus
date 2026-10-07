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

Measured on Codex CLI 0.152.0, 2026-09-02. Codex reads the plugin's `.mcp.json` and registers
the server (`codex mcp get nautilus` shows it), and it does launch the process on first use.
What it does not do is tell that process where the plugin lives: `${CLAUDE_PLUGIN_ROOT}` and
`${PLUGIN_ROOT}` are both passed through **unexpanded**, a `./`-relative command resolves
against the *session* directory, and a wrapper launched by Codex reports
`PLUGIN_ROOT=unset CLAUDE_PLUGIN_ROOT=unset PLUGIN_DATA=unset` with `pwd` equal to the
session cwd. Every path form therefore misses, and the failure surfaces as
`MCP startup failed: handshaking with MCP server failed: connection closed`. The server is
fine — launched by absolute path it completes the handshake and answers.

So on Codex there is no registry. Say it once, in the problems log, and carry on: nothing in
nautilus needs the registry to reach an outcome. What you lose is the pinned image, commit
and spec you would otherwise have read off an entry — recover them from the repo you are
handed (its `.nautilus/`, its `history.md`) and record where you got them.

The durable fix is not another placeholder: it is to make the server reachable **by name**
rather than by path, i.e. ship it as a console script the host can run from `PATH`
(`uvx nautilus-registry`), which needs no plugin-root at all and works identically on every
host. Until that exists, Codex runs registry-less by design.

## Delegation

Every host can run subagents, so "one stage, one subagent" is available everywhere. Two
wrinkles:

- **Codex requires an explicit request.** Its base prompt injects a guard telling the model
  not to spawn subagents *unless a skill, `AGENTS.md`, or the user asks for it*. A nautilus
  skill saying "delegate this stage" is exactly that request; without it, Codex silently runs
  everything in one thread.
- **Nesting is fine.** Claude Code allows subagents to spawn subagents to depth 3 by default,
  and Codex's own prompt says sub-agents may spawn their own. If a stage naturally splits,
  split it. The previous version of this plugin forbade nesting in seven files and measured
  zero delegations across every archived run as a result.

Pass **paths** to a subagent, never findings. A subagent that receives `repo_path` and reads
the repo is reproducible; one that receives a summary of the repo inherits whatever the
summary got wrong.

## Hooks

Claude Code and OpenCode only. `plugins/nautilus/hooks/` truncates noisy output, refuses
obviously destructive shell commands, appends an audit line, and keeps a turn open while the
session holds an explicit `hold.py add` wait (per session, never inferred from a command). On
Codex and OpenHands none
of that runs. That is why the safety rules are written into the skills as instructions rather
than left to `pretool_safety_check.sh`, and why the previous SessionStart registry hook was
replaced by prose in `nautilus-router` — two of four hosts never saw it.

If a hook degrades (a missing interpreter, an unreadable file), it must say so out loud. A
hook that silently returns success is worse than no hook, because the run looks guarded.

## MCP

All four hosts are MCP clients, but they are configured differently, and OpenHands is the
awkward one: for a skill in AgentSkills format it takes MCP servers **only** from a
`.mcp.json` sibling to that skill's `SKILL.md`. The plugin's server is declared once at
`plugins/nautilus/.mcp.json`, which Claude Code, Codex and OpenCode pick up and OpenHands does
not.

Practical consequence: on OpenHands the registry tools may be absent. Say so once and carry
on — no nautilus skill requires the registry to complete its work. See
`references/registry-tools.md` for what you lose.

## Tool allowlists are not a sandbox

`allowed-tools` in skill frontmatter is advisory at best; OpenCode does not implement it at
all. Do not rely on it to prevent anything. Where a real restriction is needed it belongs in
the host's own permission configuration, and where a rule must hold regardless of host it
belongs in the skill body as an instruction — which is where nautilus keeps the
anti-fabrication, transport-library and container-ownership rules.

## Vocabulary

Skills describe **actions**, not tool names: "open the file", not "use the Read tool". Codex's
models have no `Read`/`Bash` vocabulary and OpenCode's tool names are lowercase. If you find
yourself writing a host's tool name into a skill, write what the tool *does* instead.
