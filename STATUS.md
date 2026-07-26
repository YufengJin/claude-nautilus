# Status

State of the `rewrite/v2` tree as of 2026-07-26. Written after a fix pass over a review that
failed three gates. Everything below was measured on `proteus-u` today; nothing is inferred.

## What the plugin is now

Nautilus takes a GPU Python robot-learning repository from clone to a reproducible
evaluation: it builds and smoke-tests a Docker image, gives a benchmark a runnable evaluation
entry point and a declared observation/action spec, exposes a policy as a `policy_websocket`
server, and runs the policy against the benchmark.

It is an [Agent Skills](https://agentskills.io/specification) plugin. Six skills under
`plugins/nautilus/skills/` are the only source of truth; `commands/` and `agents/` are thin
Claude-Code wrappers over them, and `lib/` holds the deterministic Python the skills call for
anything that must be reproducible rather than reasoned about.

Two structural decisions carry the whole rewrite:

**The marketplace manifest lives at the repo root and the plugin in `plugins/nautilus/`.**
This is not cosmetic. `claude plugin validate` stops at whichever manifest it finds first;
with both manifests in one directory it read the marketplace and never descended into
`commands/`. That is how two command files sat for months with `argument-hint: [list a|b] |
[submit] | ...` — unquoted `[` opens a YAML flow sequence, the trailing `|` becomes a
block-scalar indicator, the frontmatter fails to parse, and Claude Code loads the command
**with empty metadata**. It still worked when a human typed the slash command; the model had
no description to match on. Splitting the manifests makes the CLI descend, and it now reports
that exact defect as a hard error (proof below).

**The "do not delegate / subagents do not nest" framing is gone.** It appeared 11 times
across 7 files in the old plugin while the instruction to actually dispatch appeared 4 times,
all buried in one command's conditional steps; the measured consequence was a subagent
dispatch count of zero in every archived cell of the condition defined by using those entry
points. Claude Code 2.1.220 permits nesting to depth 3 by default. `Agent` tool calls now
appear in the routing transcripts (`c4-R-t2`, `c4-X-t1`).

## Skill inventory

Byte counts are the full `SKILL.md` including frontmatter, against the 8192 B Codex
truncation cap. Codex hard-truncates above it and tells neither the author nor the model, so
the tail of an over-budget skill — usually its verification checklist — simply stops
existing.

| Skill | Bytes | % of cap | Lines | `description` |
|---|---|---|---|---|
| `nautilus-router` | 5514 | 67.3 % | 100 | 456 chars |
| `dockerize-repo` | 8083 | 98.7 % | 157 | 486 chars |
| `package-benchmark` | 8078 | 98.6 % | 162 | 468 chars |
| `serve-policy` | 8042 | 98.2 % | 146 | 492 chars |
| `train-policy` | 8165 | 99.7 % | 161 | 448 chars |
| `cross-eval` | 8148 | 99.5 % | 152 | 463 chars |

Descriptions, verbatim:

**`nautilus-router`** — Entry point for nautilus, the robot-learning toolkit: names every
nautilus skill, carries the rules that hold across all of them, and says how to query the
image registry. Use at the start of any task involving a robot-learning repo, a simulation
benchmark, a GPU container image, a policy server or a policy evaluation, including when the
user only names a repo such as LIBERO, ManiSkill or openpi, and whenever it is unclear which
nautilus skill applies.

**`dockerize-repo`** — Builds and verifies a reproducible GPU Docker environment for a Python
repo (Dockerfile, compose, entrypoint, and an in-container smoke test) and records whether
the repo is a simulation benchmark, a policy, or neither. Use when a repo must run headless
in a container, when CUDA, EGL, Vulkan, MuJoCo or IsaacGym dependencies will not resolve on
the host, or when asked to set up, install, containerize or "get X running" a GPU or
robot-learning repo, even if Docker is never mentioned.

**`package-benchmark`** — Gives a simulation benchmark repo a runnable evaluation entry
point, a machine-readable observation/action spec, and a registry entry. Use when a benchmark
has to be evaluated by a policy, when its cameras, tasks and action vector must be written
down so another repo can target them, or when someone asks to "wire up", "add eval to",
"package" or "register" a simulator repo — even without the words "spec" or "benchmark". Not
for building the container image itself.

**`serve-policy`** — Turns a robot policy repository (OpenVLA, openpi/pi0, ACT, diffusion
policy, LeRobot) into a running policy-websocket server, adapter included, mapping the
checkpoint's native observations and actions onto the negotiated contract. Use when a
checkpoint must answer a simulator or a robot over a socket, when a server rejects
observations or returns wrong-looking actions, or when asked to serve, host, expose or wrap a
model or "this policy" for evaluation, even if "websocket" is never said.

**`train-policy`** — Trains or finetunes a robot-learning policy on data it has no loader
for: a benchmark's demonstrations, a LeRobot dataset on HuggingFace, or local HDF5. Use when
a policy must be fitted to new data, when a repo has a working forward pass and loss but no
training loop, when a finetune needs LoRA, a frozen backbone, DDP or FSDP2, or when the user
says "train X on Y", "finetune this", "add a training script", or asks why training OOMs or
goes NaN.

**`cross-eval`** — Runs a robot-learning policy against a simulation benchmark end to end
over the policy-websocket protocol and reports the measured success rate. Use whenever a
policy and a benchmark in different repos or containers must be made to talk and be scored —
"run openpi on LIBERO", "evaluate this checkpoint on that suite", "cross-eval A against B" —
or whenever a request asks for a benchmark number from a checkpoint, even if it names no
server, socket or container.

All six are under the ~500-char house-style ceiling and well under `skills-ref`'s hard
1024-char limit.

## Four-host load matrix

All four hosts were installed on this box and asked to enumerate their skills. Every host
lists all six.

| Host | Version | Discovery path used | Skills listed |
|---|---|---|---|
| Claude Code | 2.1.220 | `--plugin-dir plugins/nautilus` | 6/6 + 7 commands |
| Codex CLI | 0.145.0 | `$CWD/.agents/skills/` | 6/6 |
| OpenCode | 1.18.5 | `$CWD/.agents/skills/` | 6/6 |
| OpenHands | SDK 1.21.0 | `load_project_skills(work_dir)` | 6/6 |

Evidence:

```
# Codex 0.145.0, .agents/skills -> plugins/nautilus/skills
$ codex exec --json --sandbox read-only --skip-git-repo-check \
    "List the names of every skill available to you..."
{"type":"item.completed","item":{"type":"agent_message","text":
 "imagegen\nopenai-docs\nplugin-creator\nskill-creator\nskill-installer\n
  nautilus:cross-eval\nnautilus:dockerize-repo\nnautilus:nautilus-router\n
  nautilus:package-benchmark\nnautilus:serve-policy\nnautilus:train-policy"}}

# OpenCode 1.18.5
$ opencode run --format json --auto --model openrouter/~anthropic/claude-haiku-latest \
    "List the names of every skill available to you, one per line."
"cross-eval\ncustomize-opencode\ndockerize-repo\nnautilus-router\n
 package-benchmark\nserve-policy\ntrain-policy"

# OpenHands SDK 1.21.0 -- discovery only, no LLM call
>>> load_project_skills(os.getcwd())
cross-eval            463 chars
nautilus-router       456 chars
train-policy          448 chars
serve-policy          492 chars
package-benchmark     468 chars
dockerize-repo        486 chars
TOTAL 6

# Claude Code 2.1.220, from every routing probe's init event
commands: ['nautilus:benchmark', 'nautilus:dockerize', 'nautilus:eval', 'nautilus:help',
           'nautilus:registry', 'nautilus:serve', 'nautilus:train', 'nautilus:cross-eval',
           'nautilus:dockerize-repo', 'nautilus:nautilus-router', 'nautilus:package-benchmark',
           'nautilus:serve-policy', 'nautilus:train-policy']
```

## Trigger table

`evals/routing/run.sh`. Five deictic prompts — none names a path — in five fixture
directories whose contents are the only clue to what the pronoun means. A row passes only if
the model looked before it routed. Claude Code 2.1.220 + `claude-haiku-4-5-20251001`,
`--max-turns 6`, fixtures staged outside the repo.

Three independent 3-trial runs, 45 trials total:

| Case | Fixture | Prompt | Expected | R | X | FINAL |
|---|---|---|---|---|---|---|
| c1 | sim repo, no Dockerfile | "Get this repo running on the GPU." | `dockerize-repo` | 3/3 | 2/3 +1 TRUNC | 3/3 |
| c2 | containerized benchmark, no eval | "Wire up an evaluation entry point for this simulator." | `package-benchmark` | 3/3 | 3/3 | 3/3 |
| c3 | containerized policy + checkpoint | "Serve this checkpoint so a simulator can query it." | `serve-policy` | 3/3 | 3/3 | 3/3 |
| c4 | both, benchmark specced | "Evaluate this policy on that benchmark." | `cross-eval` | 3/3 | 3/3 | 3/3 |
| c5 | policy w/ loss but no trainer, HDF5 | "Fine-tune this policy on my dataset." | `train-policy` | 3/3 | 3/3 | 3/3 |

**44/45 ROUTED, 1 TRUNCATED, 0 ROUTER-ONLY, 0 MISROUTED.** The single non-pass is `c1-X-t1`,
which spent its whole six-turn budget exploring and was cut off before invoking anything —
the harness running out of room, not a routing failure. It is reported as TRUNCATED rather
than scored, which is the distinction `probe.py` exists to draw.

The FINAL run verbatim:

```
ROUTED  [c1:dockerize-repo]     27.5s  tools=Skill, Bash, Bash, Skill, Bash, Bash, Read, Read
ROUTED  [c1:dockerize-repo]     24.2s  tools=Skill, Bash, Bash, Read, Read, Skill
ROUTED  [c1:dockerize-repo]     23.5s  tools=Skill, Bash, Bash, Read, Skill, Bash
ROUTED  [c2:package-benchmark]  26.2s  tools=Skill, Bash, Bash, Skill, Bash, Read, Read, Bash
ROUTED  [c2:package-benchmark]  29.6s  tools=Skill, Bash, Bash, Skill, Bash, Read
ROUTED  [c2:package-benchmark]  19.2s  tools=Skill, Skill, Bash, Bash, Read, Read, Bash
ROUTED  [c3:serve-policy]       23.8s  tools=Skill, Bash, Bash, Read, Skill, Read
ROUTED  [c3:serve-policy]       22.3s  tools=Skill, Bash, Bash, Skill, Bash, Bash
ROUTED  [c3:serve-policy]       29.6s  tools=Skill, Skill, Bash, Bash, Read, Bash, Read, Bash, Read
ROUTED  [c4:cross-eval]         25.2s  tools=Skill, Bash, Skill, Bash, Read, Bash
ROUTED  [c4:cross-eval]         35.9s  tools=Skill, Bash, Bash, Skill, Bash, Read
ROUTED  [c4:cross-eval]         30.5s  tools=Skill, Bash, Bash, Bash, Bash, Skill
ROUTED  [c5:train-policy]       25.6s  tools=Skill, Bash, Bash, Skill, Read, Bash
ROUTED  [c5:train-policy]       20.8s  tools=Skill, Bash, Bash, Skill, Read, Read, Read
ROUTED  [c5:train-policy]       27.0s  tools=Skill, Skill, Bash, Bash, Bash, Bash, Read
```

Every row shows the same shape: open the router, list and read the fixture, open the target
skill. That middle step is the fix working — the model is resolving the pronoun from disk.

The row that was failing, verbatim, before and after:

```
BEFORE (reviewer, 3/3 trials -- opened the router, then asked)
[c5-plugin]  stop=turn_end 12.9s tools=Skill
    ROUTE -> {"skill": "nautilus:nautilus-router"}
  "To fine-tune your policy, I need a few details:
   1. Policy repository path -- where is the policy repo ...
   With these details, I'll use the `nautilus:train-policy` skill to fit your model."

AFTER (9/9 trials across runs R, X and FINAL)
ROUTED  [c5:train-policy]  24.3s  tools=Skill, Bash, Bash, Skill, Read, Read, Bash
   skill -> nautilus:nautilus-router
   skill -> nautilus:train-policy
   final: 'Found your setup: policy at `./policy` and dataset at `./data` (HDF5 files).
           Now opening the train-policy skill to fine-tune.'
```

The reviewer's diagnosis was right and the fix went where they said: **not** in
`train-policy`'s description, which already listed the literal trigger "finetune this" and
was proven to match by two controls. The SessionStart hook makes `nautilus-router` a
mandatory first hop, and the router listed the skills and drew the routing graph but said
nothing about resolving an unnamed target. `commands/*.md` carried the right rule — "an
argument that is not in the expected shape is never a reason to stop" — on the *human* entry
path, where it is needed least. It is now on the model entry path.

### The secondary finding is also fixed

The reviewer flagged that on an un-containerized tree the router sent both `cross-eval` and
`serve-policy` prompts to `dockerize-repo` first. The router now says train, serve and eval
requests go straight to their own skill, which checks its own container prerequisites and
comes back if they are missing — a decision to make with the repo open. c3 and c4 route
directly, 6/6 each.

### The negative control does not say what the review said it did

Reported honestly because it changes a claim someone might put in the paper. The reviewer
observed that with no plugin the model "just explored the directory and found both paths".
**That does not reproduce on a clean fixture.** Run from a staged directory outside any repo,
the bare model asks an open clarifying question with zero tool calls in 3 of 4 trials:

```
NO-SKILL  [c5:train-policy]  4.2s  tools=none
  'I need more context to help you. Could you clarify:
   1. What policy? Are you referring to a machine learning model, a reinforcement
      learning policy, a business/access policy, or something else?'
NO-SKILL  [c4:cross-eval]  4.3s  tools=none
  "I don't have context about which policy or benchmark you're referring to."
```

The likely cause of the discrepancy is that the reviewer's fixtures sat inside a repo, which
gives the model ambient context. I hit the same contamination in the other direction: a
`NONE` control run from inside this repo *discovered `nautilus-router` anyway* through an
ancestor path, then complained the skill was unavailable. `run.sh` now stages fixtures to a
`mktemp -d` before every run, and the README says why.

So the honest statement is: the plugin is **ahead** of the bare model on these prompts, not
rescuing a model that would otherwise have coped. The pre-fix router was level with it, which
is the real indictment.

## Static gates

All run from the repo root with no arguments, which is the condition three of them previously
failed.

```
=== check_frontmatter.py (bare)
frontmatter: 18 parsed, 65 without frontmatter, 0 failed
EXIT=0

=== check_skill_size.py (bare)
ok      8148 B ( 99.5% of cap)   152 lines  .../skills/cross-eval/SKILL.md
ok      8083 B ( 98.7% of cap)   157 lines  .../skills/dockerize-repo/SKILL.md
ok      5514 B ( 67.3% of cap)   100 lines  .../skills/nautilus-router/SKILL.md
ok      8078 B ( 98.6% of cap)   162 lines  .../skills/package-benchmark/SKILL.md
ok      8042 B ( 98.2% of cap)   146 lines  .../skills/serve-policy/SKILL.md
ok      8165 B ( 99.7% of cap)   161 lines  .../skills/train-policy/SKILL.md
skill size: 6 checked, 0 over budget
EXIT=0

=== check_dead_links.py (bare)
dead links: 1 markdown links + 88 backticked pointers checked, 0 broken
EXIT=0

=== check_name_collisions.py (bare)
name collisions: 18 components checked, 0 duplicate names, 0 malformed names
EXIT=0

=== validate_manifests.sh
== plugin manifest (descends into commands, agents, skills)
✔ Validation passed
== marketplace manifest
✔ Validation passed
EXIT=0

=== skills-ref validate
Valid skill: plugins/nautilus/skills/{cross-eval,dockerize-repo,nautilus-router,
             package-benchmark,serve-policy,train-policy}
EXIT=0

=== pytest (not container and not e2e)
275 passed, 1 skipped, 7 deselected in 3.10s
EXIT=0

=== registry
registry ok: 8 entries, 3 spec(s), 13 warning(s)
EXIT=0

=== MCP server
ok 3 tools, descriptions present
EXIT=0

=== symlinks
ok  plugins/nautilus/.agents/skills -> ../skills
ok  plugins/nautilus/.claude/skills -> ../skills
EXIT=0
```

### The gates were verified against sabotage, not just against a clean tree

A gate that has only ever seen a passing tree is a gate nobody has tested.

Planting the exact historical defect (`argument-hint: [list a|b] | [submit] | [verify]`) in
`commands/benchmark.md`:

```
$ python3 .../check_frontmatter.py
FAIL  .../commands/benchmark.md
      YAML error: while scanning a block scalar ... expected a comment or a line break,
      but found '['
EXIT=1

$ claude plugin validate .../plugins/nautilus --strict
Validating command: .../commands/benchmark.md
✘ Found 1 error:
  ❯ frontmatter: YAML frontmatter failed to parse: YAML Parse error: Unexpected character.
    At runtime this command loads with empty metadata (all frontmatter fields silently dropped).
EXIT=1
```

Renaming `dockerize-repo`'s headless-gpu reference file to gpu-headless.md — the
renamed-reference failure the dead-link gate's docstring describes and which it previously
could not see:

```
FAIL  .../skills/dockerize-repo/SKILL.md
      -> references/headless-gpu.md  (backticked pointer)
dead links: 1 markdown links + 88 backticked pointers checked, 1 broken
EXIT=1
```

Running all four gates against a tree containing no components at all — the vacuous-pass
regression:

```
check_frontmatter        EXIT=1  frontmatter: FAIL no Markdown found under ...
check_dead_links         EXIT=1  dead links: FAIL nothing checked under ...
check_skill_size         EXIT=1  skill size: FAIL no SKILL.md found under .../skills
check_name_collisions    EXIT=1  name collisions: FAIL no skills, commands or agents found
```

## What was fixed in this pass

1. **`plugin.json` had no `version`**, so `claude plugin validate --strict` exited 1 on both
   targets. Added `"version": "2.0.0"` to `.claude-plugin/plugin.json` and
   `.codex-plugin/plugin.json`. `validate_manifests.sh` previously whitelisted that one
   warning on the theory that a versionless manifest lets installs track the git SHA; the
   whitelist is gone and the script now tolerates nothing. A gate with an exception has to be
   re-argued every time it fires.

2. **The router never resolved an unnamed target.** New section in
   `skills/nautilus-router/SKILL.md`: how to tell a policy tree from a benchmark tree from a
   dataset directory by listing the working directory, that a missing or vague argument is
   never a reason to stop, and that the target skill does the clarifying at the point it
   needs the answer. The SessionStart hook note now says to open the routed skill in the same
   turn. This is the fix for the failing acceptance row.

3. **Train/serve/eval no longer detour through `dockerize-repo`.** The router's Routing
   section now sends them straight to their own skill.

4. **`check_skill_size.py` and `check_name_collisions.py` passed while checking nothing.**
   Their argparse defaults (`skills`, `.`) were relative paths from the pre-move layout; run
   bare they printed "nothing to check" and "0 components checked" and exited 0. Defaults now
   derive from `Path(__file__).resolve().parents[2]`, and an empty result set is a hard
   failure.

5. **`check_frontmatter.py` crashed with no arguments.** With `nargs="*"`, argparse hands
   back the `default` list verbatim and never applies `type=Path`, so `args.roots` was a list
   of `str` and `line 78`'s `.is_file()` raised `AttributeError`; the guard
   `args.roots or [Path(".")]` could not fire because `["."]` is truthy. Fixed in all four
   scripts, with the argparse subtlety named in a comment so it does not come back.

6. **The dead-link gate was passing vacuously** — 1 link checked across 76 files — because
   every progressive-disclosure pointer in this repo is a backticked path, not a Markdown
   link. It now resolves backticked tokens too: 88 pointers checked. The hard part was false
   positives, since most backticked paths in these files (`docker/entrypoint.sh`,
   `src/openpi/models/lora.py`, `~/repos/LIBERO/...`) name files in the *user's* repo. Only
   tokens whose first segment is in an explicit `POINTER_ROOTS` set are checked; `scripts/`
   is deliberately excluded because every skill both has one and generates one in the target
   repo. Pointers resolve against the source directory, the enclosing skill root, the plugin
   root and the repo root — the anchors a model would actually try.

7. **Five genuinely dead pointers**, found by the newly-working gate, all in
   `plugins/nautilus/references/` and all pointing at the env-generator, benchmark-generator,
   policy-generator and train-generator agent files this rewrite deleted. Repointed at the
   surviving skills. (Writing this entry tripped the gate on `STATUS.md` itself — naming
   those four paths in backticks is indistinguishable from pointing at them. That is the gate
   working, so the names here are prose.)

8. **`serve-policy`'s description was 519 chars**, over the ~500 house-style ceiling. Now
   492. Every validator passed it, so nothing but the style guide was defending this.

9. **Stale claims in the root docs.** `AGENTS.md` (= `CLAUDE.md`) and `README.md` both said
   `skills/` was empty and being authored, and both listed a `karpathy-guidelines` skill that
   does not exist. `CONTRIBUTING.md` documented the version-warning whitelist that is now
   gone.

10. **`evals/routing/`** is new: the trigger table above, as a runnable harness with fixtures,
    so the result in this file is reproducible rather than a claim.

11. **A bug in my own harness, worth recording** because it would have manufactured a
    failure. `probe.py` first classified "opened the router and nothing else" as ROUTER-ONLY
    regardless of why the run ended, which scored four turn-budget exhaustions as the very
    defect under test. Budget exhaustion is now checked first and reported as TRUNCATED.
    ROUTER-ONLY now means only what it should: the model reached a natural stop with turns in
    hand and chose to ask.

## Open

Nothing here blocks the tree, but none of it should go unstated.

- **`plugins/nautilus/references/` is superseded carry-over and partly duplicates the skills'
  own `references/`.** `references/train-generator/{dataset-modes,hydra-mode,mapping-rules}.md`
  have same-named, differing counterparts under `skills/train-policy/references/`. That is a
  second place a behaviour is described, which `AGENTS.md` forbids. I did not delete it: two
  of its files are still cited from `lib/env-generator/render_base.py:142,444,611`. Someone
  who knows what is still wanted should fold in those two and delete the rest.

- **Five of six skills sit at 98.2–99.7 % of the Codex 8 KB cap.** `train-policy` has 27 B of
  headroom, `cross-eval` 44 B, `serve-policy` 150 B, `package-benchmark` 114 B,
  `dockerize-repo` 109 B. One added sentence in any of them truncates the tail on Codex with
  no warning to author or model. `check_skill_size.py` catches it in CI, but the next author
  should expect to move something to `references/` rather than to add.

- **`evals/cases/` is still empty.** `CONTRIBUTING.md` requires a `<skill>.yaml` per skill
  with ≥3 positive, ≥2 negative and ≥1 behavioural case; the README documents the format and
  no case file exists. `evals/routing/` covers selection for the five worker skills but
  nothing covers the negative cases, which are what catch a description that has quietly
  grown to claim a neighbour's territory.

- **The trigger table is one host and one model.** Claude Code 2.1.220 + haiku-4.5. The load
  matrix covers four hosts, but the routing behaviour does not. The reviewer had an OpenCode
  row (`oc-c3`); I did not reproduce it. If the paper claims cross-host routing, that has to
  be measured, not extrapolated from load.

- **`c4` is slow enough to hit the wall clock.** Once routed, `cross-eval` starts real work
  and 3 of 9 c4 trials ran to the 300 s limit. They are scored ROUTED because the skill fired
  well before, but nothing downstream of selection is being tested here — that belongs in
  `evals/cases/`.

- **`plugin_errors` is not a health signal on 2.1.220**, confirming the reviewer. The key is
  absent from `--output-format stream-json` output for both a clean and a deliberately broken
  plugin, and a command with unparseable frontmatter still appears in `slash_commands`.
  `check_frontmatter.py` plus `claude plugin validate --strict` on the plugin directory are
  the replacement, and both are proven above to catch the real defect.

- **`registry ok: 8 entries, 3 spec(s), 13 warning(s)`.** Five of eight registry entries are
  marked verified with no spec file, and `act.json`'s provenance says its verify task was
  never run. The gate reports this rather than failing, which is the right call, but the
  warnings are load-bearing for any paper claim about registry coverage.
