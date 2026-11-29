# Architecture

Why this repo is shaped the way it is. `AGENTS.md` is the map of what lives where;
`CONTRIBUTING.md` is the authoring rulebook. This file is the reasoning behind both.

## Invariants

1. **`plugins/nautilus/skills/` is the only source of truth.** Every other path that a host
   reads is a symlink to it or a manifest that names it. Nothing is generated, so nothing can
   drift out of date, and there is no build step to forget to run.
2. **A behaviour is described exactly once.** Restating an instruction is not emphasis; it
   is how a repo starts arguing with itself. Eleven "do not delegate" statements against four
   that said the opposite produced an agent that delegated zero times.
3. **Hosts degrade, they do not break.** Hooks exist on two of the four hosts and
   `allowed-tools` is honoured on one. Nothing whose absence changes an outcome may live in
   either.
4. **Every gate reports a fix, not just a failure.** A CI script that says a file is 11 KB
   without saying what to move is a script someone will disable.
5. **Prompts are not changelogs.** No `P0-N fix`, no dated banners, no "used to" or "kept
   for back-compat". Git records history; a prompt records intent.

## One skills tree, two symlinks, four manifests

Agent Skills is an open standard, not a Claude Code feature. All four target hosts consume a
`SKILL.md` with `name` + `description` frontmatter and the same `scripts/` + `references/` +
`assets/` layout. What they disagree about is *where they look*.

| Host | Project-scope skill paths | Plugin manifest |
|---|---|---|
| Claude Code | plugin `skills/`, `.claude/skills/` | `.claude-plugin/plugin.json` |
| Codex CLI | `.agents/skills/`, `.codex/skills/` | `.codex-plugin/plugin.json` |
| OpenCode | `.opencode/skills/`, `.claude/skills/`, `.agents/skills/` | `opencode.json` `skills.paths` |
| OpenHands | `.agents/skills/`, `.openhands/skills/` | `.plugin/marketplace.json` |

The asymmetry that decides the layout: **Claude Code is the only host that does not read
`.agents/skills/`, and OpenCode is the only one that reads `.claude/skills/`.** So one real
tree covers Claude Code natively, and two committed symlinks cover the other three:

```
plugins/nautilus/skills/            the real directory
plugins/nautilus/.agents/skills  -> ../skills     Codex, OpenCode, OpenHands
plugins/nautilus/.claude/skills  -> ../skills     Claude Code project scope, OpenCode
```

Both are **relative** and both resolve **inside the plugin root**. That is not cosmetic.
Claude Code preserves a symlink that resolves within the plugin's own directory as a relative
symlink in its install cache; a symlink pointing anywhere else is dereferenced (marketplace
install) or skipped entirely (`--plugin-dir` and local installs). An absolute symlink, or one
reaching up past `plugins/nautilus/`, silently yields a plugin with no skills.

The four manifests (two marketplaces, two plugin manifests) are thin and each host ignores
the keys it does not recognise. They are separate files rather than one superset because
Codex's `interface{}` block and Claude's `dependencies` / `userConfig` diverge enough that a
merged file is confusing, and `claude plugin validate --strict` turns unrecognised keys into
errors.

## The marketplace is at the repo root

`claude plugin validate` picks the *marketplace* manifest when a directory holds both
`marketplace.json` and `plugin.json` in `.claude-plugin/`, and marketplace validation does not
descend into `commands/`, `agents/` or `skills/`. Keeping the marketplace at the repo root and
`plugin.json` under `plugins/nautilus/` is what makes `claude plugin validate ./plugins/nautilus
--strict` parse every component's frontmatter. A command whose frontmatter fails to parse
loads with *empty* metadata, so the model never selects it; `lib/ci/check_frontmatter.py`
parses every frontmatter block in the repo, including the ones no vendor validator opens.

## Manifest choices

**`version` is required.** `claude plugin validate --strict` exits 1 without it, and the gate
tolerates no warnings. Both plugin manifests carry it and `lib/ci/check_manifest_parity.py`
fails if they disagree. A pinned version means installed copies update only when it is
bumped, so bump it with any change users should receive.

**No component-path keys.** `commands`, `agents` and `outputStyles` *replace* their default
directories rather than adding to them, and `--strict` errors on a key that points at the
default folder. Auto-discovery of `skills/`, `commands/`, `agents/`, `hooks/hooks.json` and
`.mcp.json` does the right thing with nothing declared.

## What is not a skill

**The registry is an MCP server** (`plugins/nautilus/mcp/nautilus/`). It is read-only, its
data is curated in git, and all four hosts speak MCP. A skill cannot enforce "never read the
YAML directly"; a tool boundary can.

**Hooks are Claude Code and OpenCode only.** They may make things faster or safer — output
folding, a destructive-command guard, a turn hold — and they may never be the reason a skill
works. A hook that degrades must say so out loud rather than silently returning success.

**`lib/` is deterministic Python.** Rendering a Dockerfile, diffing two batch schemas, probing
a container: if the same inputs must give the same output, it is a script the skill calls, not
a paragraph the model interprets.

## Outside `skills/`

Everything else in `plugins/nautilus/` exists to serve the skills, and none of it describes a
behaviour a second time:

- `commands/` and `agents/` are Claude-Code-only wrappers. A command is user-invocable only,
  so it never competes with a skill description; an agent loads exactly one skill and returns
  literal values read from files. `plugins/nautilus/tests/test_host_adapters.py` keeps both
  thin and pointed at an installed skill.
- `lib/` holds the CLIs whose output must not depend on the model; `lib/ci/` holds the gates.
- `mcp/nautilus/` is the registry: data, JSON specs and the server.
- `hooks/` holds the conveniences above, tested by `plugins/nautilus/tests/test_hooks.py`
  and `plugins/nautilus/tests/test_hold_turn.py`.

There is no plugin-level `templates/` or `references/`. A file a skill writes into a target
repo lives in that skill's `assets/`; reading material lives in its `references/`.

## See also

- `AGENTS.md` — repo context, skill map, standing rules.
- `CONTRIBUTING.md` — authoring rules and what each CI gate defends against.
- `PROTOCOL.md` in the sibling `policy-websocket` repository — the wire protocol both the
  policy and the benchmark side implement. It is normative; anything in this repo that
  contradicts it is wrong.
