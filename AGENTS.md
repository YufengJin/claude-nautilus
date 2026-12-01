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

The registry of verified benchmark images is an MCP server (`plugins/nautilus/mcp/nautilus/`),
not a skill. Query it through its tools; never read its YAML files directly.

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
ordered component layout; per action, a space id, bounds and units. A default is a value
nobody checked. A benchmark spec passes `package-benchmark`'s `validate_spec.py`; a policy
server passes `serve-policy`'s `check_policy_server.py`.

**A source-pin check has three outcomes, not two.** Local pin matches the registry, local pin
differs — stop and ask — or the repo has no `.git` — skip the check and warn. The rule is
*The source pin* in `nautilus-router`; other skills point to it. Never re-clone to resolve a
mismatch. `rm -rf <repo>` appears in no automatically executed path.

## Where things live

```
.claude-plugin/marketplace.json   marketplace manifest; the repo root IS the marketplace
.agents/plugins/marketplace.json  the same registration for non-Claude hosts
plugins/nautilus/                 the plugin
  .claude-plugin/ .codex-plugin/  plugin manifests, held in parity
  skills/                         source of truth: one directory per skill, each with
                                  scripts/, references/ and assets/ as it needs them
  .agents/skills -> ../skills     read by Codex, OpenCode, OpenHands
  .claude/skills -> ../skills     read by Claude Code (project scope) and OpenCode
  commands/  agents/              Claude Code only: thin wrappers that hand off to a skill
  lib/                            deterministic Python CLIs the skills call
  lib/ci/                         the repo's own validation gates
  mcp/nautilus/  .mcp.json        registry MCP server, its data and its JSON specs
  hooks/                          Claude Code + OpenCode only, never load-bearing
  tests/                          the pytest suite (`make test`)
evals/routing/                    routing table: does the right skill fire (manual, paid)
Makefile                          every gate; CI runs these targets and nothing else
```

## Working on this repo

- Author in `plugins/nautilus/skills/`, and describe each behaviour there once.
- Read `CONTRIBUTING.md` before writing or changing a skill; it holds the authoring rules and
  what each gate defends against.
- Run `make check` before pushing. It is exactly what CI runs.
