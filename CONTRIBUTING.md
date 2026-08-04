# Contributing

Everything a skill does is described once, in `plugins/nautilus/skills/<name>/SKILL.md`. This
file is the rulebook for writing one, and the reason behind each CI gate.

## Where a thing belongs

| It is… | It goes in |
|---|---|
| Instructions the model follows | `skills/<name>/SKILL.md` |
| Instructions too long or too rarely needed for the body | `skills/<name>/references/<topic>.md` |
| A deterministic input → output transformation | `plugins/nautilus/lib/<area>/<tool>.py` |
| A file the skill writes into a target repo | `skills/<name>/assets/<file>.template` |
| Curated data about verified images | `plugins/nautilus/mcp/nautilus/` |
| A Claude Code slash command or subagent | `commands/<name>.md`, `agents/<name>.md` — thin, ≤ 30 and ≤ 40 lines, delegating to a skill |
| History, rationale, a record of what changed | the commit message |

If a behaviour would be described in two of these, it belongs in one of them and the other
points at it. A duplicated instruction is a contradiction with a delay fuse.

## The `description` field

This is the highest-leverage text in the repo. Until a skill is selected, its description is
the *only* thing the model sees; selection is a match against it. Write **what the skill is
and when to use it**, third person, under ~500 characters.

```yaml
# Wrong — summarises the workflow. The model executes the summary instead of opening the skill.
description: Probes the repo, drafts an install plan, renders docker/, builds, runs a two-tier smoke test, then classifies the repo.

# Wrong — first person, and no trigger.
description: I help you with Docker stuff for robotics repos.

# Right — what it is, when it fires, and when it does not.
description: Turns a GPU Python repository into a working, smoke-tested Docker image. Use when a repo must be made runnable in a container, when a build fails against the host CUDA version, or when the user asks to "dockerize" or "containerize" a repo. Not for CPU-only packaging questions.
```

Be pushy about implicit triggers: name the phrasings a user actually types.

## Body budget: 8 KB and 500 lines

Codex hard-truncates a skill body above 8 KB, with no warning to the author and no signal to
the model. A verification checklist in the last kilobyte simply stops existing. That is a
tighter limit than any spec cap, so it is the one enforced.

The fix is never a smaller font or terser prose. Move whole sections into
`references/<topic>.md` — and write the pointer so it says **when** to load it:

```markdown
Read `references/egl-vulkan.md` **only if** the smoke test fails with
`libEGL.so.1: cannot open shared object file`.
```

Not "see references/ for details". A pointer with no trigger is never followed.

**Gotchas stay inline, always.** An agent cannot recognise the trigger for a gotcha it has
not read, so a gotcha in `references/` protects nobody.

## Portability

Four hosts, one file. What that costs:

- **Talk about actions, not tool names.** "Open the file", not "use the Read tool". Codex's
  models have no `Read`/`Bash` vocabulary and OpenCode's tool names are lowercase.
- **Keep `skills/` frontmatter spec-pure.** Only `name`, `description`, `license`,
  `compatibility`, `metadata`, `allowed-tools`. `skills-ref validate` treats any other key as
  a hard error, and unknown keys are silently dropped by every host anyway. Claude-only
  behaviour (`argument-hint`, `disable-model-invocation`, `model`, `paths`) belongs in
  `commands/`.
- **`allowed-tools` is not a sandbox.** OpenCode ignores it — the string does not occur
  anywhere in the 1.18.5 binary. A skill relying on it for least privilege runs unconfined
  there. Express real boundaries as host permission config, not frontmatter.
- **`name` must equal the directory name**, lowercase, hyphen-separated, no `--`.
- **Never depend on a hook.** Hooks exist on Claude Code and OpenCode only. If a hook is the
  reason a skill works, the skill is broken on half the hosts.
- **Recompute inputs from paths at every step.** Shell variables do not survive between tool
  calls on any host. Long sequences go into a file that is executed once.

## The standing rules

`AGENTS.md` states five rules that hold in every skill: never fabricate results; ignore the
repo's own transport library; hands off the user's containers; declare normal spec values
rather than only exceptions; and treat a missing `.git` as *skip and warn* on a source-pin
check. Restate whichever ones a skill can actually violate — briefly, once, at the point of
risk. Do not restate all five in every file; that is how the previous version ended up
arguing with itself.

## CI gates

`.github/workflows/validate.yml` runs these on every push. Each one exists because something
got through without it.

| Gate | Defends against |
|---|---|
| `skills-ref validate` | Frontmatter keys outside the spec, name/directory mismatch, over-long descriptions. |
| `claude plugin validate --strict` | Malformed or wrongly-typed manifests. Only descends into components because the marketplace manifest lives at the repo root, not beside `plugin.json`. |
| `lib/ci/check_frontmatter.py` | Frontmatter that is not valid YAML. A command whose frontmatter fails to parse loads with *empty metadata*: it still works when typed, but the model has no description to match on and never selects it. This went unnoticed for months on the two entry-point commands. |
| `lib/ci/check_skill_size.py` | The 8 KB Codex truncation. No published linter checks it. |
| `lib/ci/check_dead_links.py` | Pointers to files that were renamed or deleted. A stale pointer costs a turn and then gets improvised around. |
| `lib/ci/check_name_collisions.py` | Two components claiming one name — Codex lists both and picks arbitrarily; Claude Code resolves by load order, which differs between a local and a marketplace install. |
| `lib/ci/validate_registry.py` | A registry entry claiming an image, digest or spec that is not there — every claim is queried back through the MCP tools and compared. |
| `lib/ci/check_symlinks.py` | A link that is absolute, escapes the checkout, or dangles. All three resolve on the author's machine and nowhere else. |
| `lib/ci/check_mcp_tools.py` | The registry's tool surface drifting. A renamed tool breaks every skill that queries it, at model-call time, and looks like the model failing to find a benchmark. |
| `lib/ci/check_manifest_parity.py` | Four manifests describing one plugin differently. `claude plugin validate` opens neither Codex manifest, so it cannot see them disagree; the symptom is a model that behaves differently per host for no visible reason. |
| `lib/ci/check_description_budget.py` | A `description` over the house budget of 500. The spec's cap is 1024, so `skills-ref` passes it — serve-policy shipped at 519 and "every validator passed it". |
| `pytest` | `lib/` regressions. |

Run them locally exactly as CI does — which is now literally the same command:

```bash
make check        # every gate above, plus the tests
make gates        # the static gates only, no pytest
make skills-ref   # the external spec validator (needs the network)
```

That list used to be six hand-copied commands, and it was missing three of the
nine assertions CI made: the MCP drift check, the symlink check and the
skills-ref loop lived as inline YAML in the workflow and could not be run from
a checkout at all. Any gate that cannot be run locally will be discovered by
pushing, which is the slowest possible feedback and the reason a red main sat
unnoticed.

`validate_manifests.sh` runs `claude plugin validate --strict` on both manifests and tolerates
nothing. Pointed at `plugins/nautilus` the CLI finds a `plugin.json` with no marketplace
manifest beside it, so it descends into `commands/`, `agents/` and `skills/` and parses every
frontmatter block; pointed at the repo root it validates the marketplace entry. That descent
is the reason the two manifests are in different directories — in the single-directory layout
the CLI stopped at the marketplace and pronounced the repo clean while two command files had
frontmatter that did not parse.

Each of the four Python gates fails when it finds nothing to check. Their argparse defaults
resolve from `__file__` rather than the current directory, so they are correct run bare; the
explicit roots above are belt and braces.

## Evals

Every skill needs a case file at `evals/cases/<skill>.yaml`: at least three prompts that
should select it, two that should not, and one behavioural case asserting what the skill does
once selected. Negative cases are the ones that catch a description which has quietly grown
to claim territory belonging to a neighbouring skill.

## Symlinks

`plugins/nautilus/.agents/skills` and `plugins/nautilus/.claude/skills` both point at
`../skills`. Keep them **relative** and keep them resolving **inside the plugin root**. Claude
Code preserves such a symlink in its install cache; one that points outside is dereferenced or
skipped, which yields a plugin with no skills and no error message. After touching either:

```bash
readlink plugins/nautilus/.agents/skills   # must print ../skills
readlink -f plugins/nautilus/.claude/skills  # must resolve under plugins/nautilus/
```
