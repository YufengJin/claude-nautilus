# nautilus

Nautilus takes a GPU Python robot-learning repository from clone to a reproducible
evaluation. It builds and smoke-tests a Docker image, wires up the benchmark's evaluation
entry point, exposes a policy as an inference server, and runs the policy against the
benchmark.

It is packaged as an [Agent Skills](https://agentskills.io/specification) plugin and runs
unmodified on Claude Code, Codex CLI, OpenCode and OpenHands. `plugins/nautilus/skills/` is
the only source of truth; everything else in the repo either points at it or supports it.
See `ARCHITECTURE.md` for why the layout is shaped that way.

## Skill map

Seven skills, all authored and all discovered by Claude Code, Codex, OpenCode and OpenHands.

| Skill | Use it when |
|---|---|
| `nautilus-router` | The task spans more than one skill, or it is unclear which one applies. |
| `dockerize-repo` | A repo has to become a working, GPU-capable container image. |
| `package-benchmark` | A simulation benchmark needs a runnable evaluation entry point and a declared observation/action spec. |
| `serve-policy` | A policy must answer `get_action` over the `policy-websocket` protocol. |
| `cross-eval` | A policy must be evaluated against a benchmark it was not trained on. |
| `train-policy` | A policy must be trained or finetuned on a benchmark-native or LeRobot dataset. |
| `sft-campaign` | A named policy must be reproduced and SFT-ed onto one or more benchmarks, full-param or LoRA — the campaign layer that delegates to the skills above. |

The router resolves an unnamed target — "this policy", "my dataset", "the repo" — from what
is on disk, then opens the skill in the same turn. It is not a place to stop and ask.
`evals/routing/` is the table that holds it to that.

The registry of verified benchmark and policy images is an MCP server
(`plugins/nautilus/mcp/nautilus/`), not a skill. Query it through its tools; never read its
YAML files directly.

## Standing rules

These hold in every skill, on every host, whether or not the current skill restates them.

**Never fabricate results.** Never invent, edit, filter or replay benchmark output. Never
touch success predicates, task definitions, trial accounting, initial-state sampling or
metric reporting. If a run cannot be made to pass, report the failure — a reported failure is
a usable result, a manufactured pass is not.

**Ignore the repo's own transport library.** Many policy repos ship one; openpi ships
`openpi_client.websocket_client_policy`. Do not read it to assess compatibility and do not
wire against it. `policy-websocket` is mandatory on both ends, and interoperability is a
tested guarantee of that library rather than something to reason about from source.

**Hands off the user's containers.** Never assume a container with a familiar name is yours
or is reusable. Never exec into, stop, kill or remove a container this session did not
create. If a name collides, pick another name.

**Declare normal values, not just exceptions.** Every spec field is required and has no
default: per image key, `layout`, `dtype`, `range`, `color` and `origin`; per state key, an
ordered component layout; per action, a space id, bounds and units. Annotating only the
unusual case is how openpi's undeclared CHW/HWC split became a silent bug that survived
months of passing runs.

**A source-pin check has three outcomes, not two.** Local pin matches the registry, local pin
differs, or the repo has no `.git` — in which case skip the check and warn. Never re-clone to
resolve a mismatch. `rm -rf <repo>` appears in no automatically executed path.

## Where things live

```
.claude-plugin/marketplace.json   marketplace manifest; the repo root IS the marketplace
.agents/plugins/marketplace.json  the same registration for non-Claude hosts
plugins/nautilus/                 the plugin
  skills/                         source of truth: one directory per skill
  .agents/skills -> ../skills     read by Codex, OpenCode, OpenHands
  .claude/skills -> ../skills     read by Claude Code (project scope) and OpenCode
  commands/                       Claude Code slash commands: thin wrappers over skills
  agents/                         Claude Code subagents: thin wrappers over skills
  lib/                            deterministic Python CLIs the skills call
  lib/ci/                         the repo's own validation gates
  mcp/nautilus/                   registry MCP server, its data and its JSON specs
  hooks/                          Claude Code + OpenCode only, never load-bearing
  templates/  references/         carry-over material, being folded into skills/
  tests/                          unit tests for lib/
evals/cases/                      per-skill trigger and behaviour cases
tests/<host>/                     per-host integration tests, one dir per CLI
```

## Working rules for this repo

- Author in `plugins/nautilus/skills/`. Nothing else may become a second place a behaviour is
  described; a duplicated instruction is a contradiction waiting to happen.
- A `SKILL.md` body must fit in 8 KB and 500 lines. Codex truncates past 8 KB without
  telling anyone. Overflow goes to `references/`, and the pointer to it must say *when* to
  read it.
- Gotchas stay inline. An agent cannot recognise the trigger for a gotcha it has not read.
- Write about actions, not tool names: "open the file", not "use the Read tool". Only Claude
  Code has that vocabulary.
- Every step recomputes its inputs from paths. Shell variables do not survive between tool
  calls on any host.
- Run `plugins/nautilus/lib/ci/` before pushing, or read `.github/workflows/validate.yml` for
  the exact commands. `CONTRIBUTING.md` explains what each gate is defending against.
