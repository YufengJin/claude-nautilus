# Architecture

Why this repo is shaped the way it is. `AGENTS.md` is the map of what lives where;
`CONTRIBUTING.md` is the authoring rulebook. This file is the reasoning behind both.

## Invariants

1. **`plugins/nautilus/skills/` is the only source of truth.** Every other path that a host
   reads is a symlink to it or a manifest that names it. Nothing is generated, so nothing can
   drift out of date, and there is no build step to forget to run.
2. **A behaviour is described exactly once.** The previous version stated "do not delegate"
   eleven times across seven files while stating the opposite four times in one file. The
   agent obeyed the majority and delegated zero times in every archived run. Restating an
   instruction is not emphasis; it is how a repo starts arguing with itself.
3. **Hosts degrade, they do not break.** Hooks exist on two of the four hosts and
   `allowed-tools` is honoured on one. Nothing whose absence changes an outcome may live in
   either.
4. **Every gate reports a fix, not just a failure.** A CI script that says a file is 11 KB
   without saying what to move is a script someone will disable.
5. **Prompts are not changelogs.** No `P0-N fix`, no dated banners, no "kept as a marker so
   future readers don't expect a Step 3". Git records history; a prompt records intent.

## One skills tree, two symlinks, three manifests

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

The three manifests are thin and each host ignores the keys it does not recognise. They are
separate files rather than one superset because Codex's `interface{}` block and Claude's
`dependencies` / `userConfig` diverge enough that a merged file is confusing, and
`claude plugin validate --strict` turns unrecognised keys into errors.

## The marketplace is at the repo root, and this is a bug fix

`claude plugin validate` picks the *marketplace* manifest when a directory contains both
`marketplace.json` and `plugin.json` in `.claude-plugin/`, and marketplace validation does not
descend into `commands/`, `agents/` or `skills/`. The previous layout co-located both files,
so validation reported the repo as passing while two command files had frontmatter that did
not parse as YAML at all — and a command whose frontmatter fails to parse loads with *empty*
metadata. It still works when a human types the slash command; the model simply has no
description to match on, so it never selects it. The two files affected were the plugin's
registry entry points.

Separating the two manifests is what makes `claude plugin validate ./plugins/nautilus
--strict` a real gate. `lib/ci/check_frontmatter.py` is the belt to that braces: it parses
every frontmatter block in the repo, including the ones no vendor validator looks at.

## Manifest choices worth explaining

**`version` is `2.0.0`, and it is not optional.** The original design left it out: Claude Code
falls back to the git commit SHA when `version` is absent, so every commit is a new version and
installed copies track the branch, whereas a pinned string strands users until someone bumps it
— the previous manifest said `0.1.0` for the plugin's entire lifetime and nobody who installed
it ever received an update. That reasoning still holds, and it lost: `claude plugin validate
--strict` exits 1 without the key, and `validate_manifests.sh` used to whitelist exactly that
one warning. A gate with a single exception carved out of it is a gate someone will widen, so
the whitelist went and the key came in. Both manifests carry it, and
`lib/ci/check_manifest_parity.py` now fails if they ever disagree about which version it is.

**No component-path keys either.** `commands`, `agents` and `outputStyles` *replace* their
default directories rather than adding to them, and since v2.1.140 declaring a key that points
at the default folder produces a warning that `--strict` promotes to an error. Auto-discovery
of `skills/`, `commands/`, `agents/`, `hooks/hooks.json` and `.mcp.json` does the right thing
with nothing declared.

## What is not a skill

**The registry is an MCP server** (`plugins/nautilus/mcp/nautilus/`). It is read-only, its
data is curated in git, and all four hosts speak MCP. A skill cannot enforce "never read the
YAML directly"; a tool boundary can.

**Hooks are Claude Code and OpenCode only.** They may make things faster or tidier — output
truncation, an audit line — and they may never be the reason a skill works. Anything the old
SessionStart hook guaranteed is stated outright in `nautilus-router` instead. A hook that
degrades must say so out loud rather than silently returning success.

**`lib/` is deterministic Python.** Rendering a Dockerfile, diffing two batch schemas, probing
a container: if the same inputs must give the same output, it is a script the skill calls, not
a paragraph the model interprets.

## Carry-over

`plugins/nautilus/{commands,agents,templates,references,lib,mcp,hooks,tests}` are still the
previous version's contents, moved but not rewritten. They are correct about the machinery
they drive and stale about nearly everything else. Treat them as reference for what a
component was *for*, never as prose to migrate. `plugins/nautilus/lib/ci/` and the manifests
are the only parts of the plugin directory written fresh so far.

## See also

- `AGENTS.md` — repo context, skill map, standing rules.
- `CONTRIBUTING.md` — authoring rules and what each CI gate defends against.
- `PROTOCOL.md` in the sibling `policy-websocket` repository — the wire protocol both the
  policy and the benchmark side implement. It is normative; anything in this repo that
  contradicts it is wrong.
