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
points at it.

## Workflow and acceptance criteria, nothing else

Everything an agent reads — skill bodies, references, commands, agents, and the comments in
`assets/` it copies — gives it the work to do and the test for having done it. What went
wrong and how to fix it is the agent's own thinking. So a sentence is one of:

- **Workflow** — steps, order, inputs and outputs, delegation, and what decides each branch.
- **Acceptance criterion** — an outcome and how it is observed: a command, gate, smoke tier
  or artifact.
- **Contract** — fields, flags, protocol semantics, file locations, and what each error code
  or stage asserts, never its usual cause or remedy.
- **Integrity or safety rule** — including stop conditions, retry limits and the evidence a
  failure report carries. One clause of *why* may name what the rule protects.
- **Input the agent cannot discover** — a licence-gated download, what our renderer does.

Anything else is cut: symptom → cause → fix tables, troubleshooting and pitfall lists, quirks
of a named upstream repo or version, workaround recipes, case studies of a past bug.

- **A failure that stops the run needs no text.** The agent will read the error.
- **A failure that would pass silently becomes a criterion**, naming neither cause nor fix,
  in the `SKILL.md` body or a reference its step always opens, because nothing else would
  prompt the agent to look:

  ```markdown
  <!-- Wrong — hands over a diagnosis and its fix. -->
  Frames come out upside down; flip them with `[::-1, ::-1]`.

  <!-- Right — states what must be true and how to see it. -->
  A frame saved from the observation the policy receives has the same orientation as a frame
  from its training data; compare the two images.
  ```

How an agent responds to a failed check is stated once, under "When a check fails" in
`skills/nautilus-router/SKILL.md`. A skill adds only its own stop conditions, limits and
evidence.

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

The cap is on the body, not the frontmatter, so that all of it reaches the model on every
host. Stay under it by moving whole sections into `references/<topic>.md`, not by writing
terser prose, and write the pointer so it says **when** to load it:

```markdown
Read `references/registry-submit.md` **only if** the user asks to publish the image.
```

Not "see references/ for details". A pointer with no trigger is never followed.

## Portability

Four hosts, one file. What that costs:

- **Talk about actions, not tool names.** "Open the file", not "use the Read tool". Codex's
  models have no `Read`/`Bash` vocabulary and OpenCode's tool names are lowercase.
- **Keep `skills/` frontmatter spec-pure.** Only `name`, `description`, `license`,
  `compatibility`, `metadata`, `allowed-tools`. `skills-ref validate` treats any other key as
  a hard error, and unknown keys are silently dropped by every host anyway. Claude-only
  behaviour (`argument-hint`, `disable-model-invocation`, `model`, `paths`) belongs in
  `commands/`.
- **`allowed-tools` is not a sandbox.** Not every host honours it. Express real boundaries as
  host permission config, not frontmatter.
- **`name` must equal the directory name**, lowercase, hyphen-separated, no `--`.
- **Never depend on a hook.** Hooks exist on Claude Code and OpenCode only. If a hook is the
  reason a skill works, the skill is broken on half the hosts.
- **Recompute inputs from paths at every step.** Shell variables do not survive between tool
  calls on any host. Long sequences go into a file that is executed once. A subagent is given
  paths, not findings, and re-derives from disk.
- **Prove a skill loaded, not just that it is listed.** Listing a skill and loading its body
  are separate events on every host. A host loads skills when a probe skill whose body demands
  a unique token puts that token in the transcript.

## The standing rules

`AGENTS.md` states the five rules that hold in every skill. Restate whichever ones a skill can
actually violate — briefly, once, at the point of risk — and no others.

## CI gates

`.github/workflows/validate.yml` runs these on every push, through the `Makefile` and nothing
else.

| Gate | Defends against |
|---|---|
| `skills-ref validate` | Frontmatter keys outside the spec, name/directory mismatch, over-long descriptions. |
| `claude plugin validate --strict` (`lib/ci/validate_manifests.sh`) | Malformed or wrongly-typed manifests, on both the marketplace and the plugin, with no warning tolerated. It descends into components only because the marketplace manifest lives at the repo root (`ARCHITECTURE.md`). |
| `lib/ci/check_frontmatter.py` | Frontmatter that is not valid YAML, which a host can load as empty metadata without reporting anything. |
| `lib/ci/check_skill_size.py` | A body over 8 KB or 500 lines. No published linter checks it. |
| `lib/ci/check_dead_links.py` | Pointers to files that do not exist. |
| `lib/ci/check_name_collisions.py` | Two components claiming one name, which each host resolves its own way, or a skill whose name is not its directory's. |
| `skills/nautilus-router/scripts/skill_inventory.py --check skills/nautilus-router/SKILL.md --strict` | The router's skill table drifting from the installed skills: a skill missing from it is one the router never names. Also a description with no "Use when" clause, which the table is cut from. |
| `lib/ci/validate_registry.py` | A registry entry claiming an image, digest or spec that is not there — every claim is queried back through the MCP tools and compared. |
| `lib/ci/check_symlinks.py` | A link that is absolute, escapes the checkout, leaves `plugins/nautilus/` from inside it, or dangles. All four work on the author's machine and break in an install. |
| `lib/ci/check_mcp_tools.py` | The registry's tool surface drifting from the three tools the skills call. |
| `lib/ci/check_manifest_parity.py` | Four manifests describing one plugin differently. `claude plugin validate` opens neither Codex manifest, so it cannot see them disagree. |
| `lib/ci/check_description_budget.py` | A `description` over the house budget of 500; `skills-ref` enforces only the spec's 1024. |
| `pytest` (`make test`) | Regressions in `lib/`, hooks, skill scripts and the command/agent wrappers, and a documented call naming a script, flag, skill, subagent or MCP tool that does not exist. |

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
neighbour's vocabulary. Both rows must pass with their prompts unchanged. The table drives
real models and costs money, so it is run by hand (`evals/routing/README.md`), not in CI.
