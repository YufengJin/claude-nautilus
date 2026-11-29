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
| History, a record of what changed | the commit message |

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

Codex has been observed to truncate a skill body above 8 KB, with no warning to the author
and no signal to the model; a verification checklist in the last kilobyte simply stops
existing. That is tighter than any spec cap, so it is the one enforced (on the body, not the
frontmatter).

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
  calls on any host. Long sequences go into a file that is executed once. A subagent is given
  paths, not findings, and re-derives from disk.
- **Prove a skill loaded, not just that it is listed.** Listing a skill and loading its body
  are separate events on every host. The reliable probe is a skill whose body demands a unique
  token, then a check that the token appears in the transcript. On OpenCode use
  `opencode debug skill`; `GET /api/skill` under-reports and omits `.claude/skills` and
  `.agents/skills`.

## The standing rules

`AGENTS.md` states the five rules that hold in every skill. Restate whichever ones a skill can
actually violate — briefly, once, at the point of risk — and no others.

## CI gates

`.github/workflows/validate.yml` runs these on every push, through the `Makefile` and nothing
else. Each one exists because something got through without it.

| Gate | Defends against |
|---|---|
| `skills-ref validate` | Frontmatter keys outside the spec, name/directory mismatch, over-long descriptions. |
| `claude plugin validate --strict` (`lib/ci/validate_manifests.sh`) | Malformed or wrongly-typed manifests, on both the marketplace and the plugin, with no warning tolerated. It descends into components only because the marketplace manifest lives at the repo root (`ARCHITECTURE.md`). |
| `lib/ci/check_frontmatter.py` | Frontmatter that is not valid YAML. A command whose frontmatter fails to parse loads with *empty metadata*: it still works when typed, but the model has no description to match on and never selects it. Nothing at runtime reports it: `plugin_errors` stays absent and the command still lists. |
| `lib/ci/check_skill_size.py` | A body over 8 KB or 500 lines. No published linter checks it. |
| `lib/ci/check_dead_links.py` | Pointers to files that were renamed or deleted. A stale pointer costs a turn and then gets improvised around. |
| `lib/ci/check_name_collisions.py` | Two components claiming one name — Codex lists both and picks arbitrarily; Claude Code resolves by load order, which differs between a local and a marketplace install. |
| `skills/nautilus-router/scripts/skill_inventory.py --check skills/nautilus-router/SKILL.md --strict` | The router's skill table drifting from the installed skills: a skill missing from it is one the router never names. |
| `lib/ci/validate_registry.py` | A registry entry claiming an image, digest or spec that is not there — every claim is queried back through the MCP tools and compared. |
| `lib/ci/check_symlinks.py` | A link that is absolute, escapes the checkout, leaves `plugins/nautilus/` from inside it, or dangles. All four work on the author's machine and break in an install. |
| `lib/ci/check_mcp_tools.py` | The registry's tool surface drifting. A renamed tool breaks every skill that queries it, at model-call time, and looks like the model failing to find a benchmark. |
| `lib/ci/check_manifest_parity.py` | Four manifests describing one plugin differently. `claude plugin validate` opens neither Codex manifest, so it cannot see them disagree; the symptom is a model that behaves differently per host for no visible reason. |
| `lib/ci/check_description_budget.py` | A `description` over the house budget of 500. The spec's cap is 1024, so `skills-ref` alone lets a 519-character one through. |
| `pytest` (`make test`) | Regressions in `lib/`, hooks, skill scripts and the command/agent wrappers. |

Run them locally exactly as CI does:

```bash
make check        # every gate above, plus the tests
make gates        # the static gates only, no pytest
make skills-ref   # the external spec validator (needs the network)
```

Every gate fails when it finds nothing to check, and resolves its default root from its own
location rather than the current directory, so a wrong root can never pass vacuously.

## Evals

A new worker skill needs a fixture under `evals/routing/fixtures/` and rows in
`evals/routing/run.sh`: a deictic prompt that should select it, and a boundary prompt in a
neighbour's vocabulary. A `MISROUTED` boundary row means fix the over-reaching description,
not the prompt. The table drives real models and costs
money, so it is run by hand (`evals/routing/README.md`), not in CI.
