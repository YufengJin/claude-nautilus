---
name: nautilus-router
description: >-
  Entry point for nautilus, the robot-learning toolkit: names every nautilus skill, carries
  the rules that hold across all of them, and says how to query the image registry. Use at the
  start of any task involving a robot-learning repo, a simulation benchmark, a GPU container
  image, a policy server or a policy evaluation, including when the user only names a repo
  such as LIBERO, ManiSkill or openpi, and whenever it is unclear which nautilus skill
  applies.
---

# Nautilus router

Nautilus takes a GPU robot-learning repo from clone to a reproducible evaluation. This file
picks the skill; the skill does the work. **Open the skill it points you to in this same
turn** — routing that ends in a question instead of a skill has cost the user a turn and
delivered nothing.

## Standing rules

These hold in every nautilus skill, on every host.

- **Never fabricate results.** Never invent, edit, filter or replay benchmark output; never
  touch success predicates, task definitions, trial accounting, initial-state sampling or
  metric reporting. Report the failure; a manufactured pass is not a result.
- **Ignore the repo's own transport library.** openpi ships
  `openpi_client.websocket_client_policy`; others ship equivalents. Do not open one to judge
  compatibility or wire against it. `policy-websocket` is mandatory on both ends and its
  interoperability is tested, not inferred.
- **Hands off the user's containers.** Never assume a familiar name is yours or reusable;
  never exec into, stop, kill or remove a container this session did not create. On a
  collision, pick another name.

## Resolve the target from disk, never by asking

Most requests name no path. "Fine-tune **this** policy on **my** dataset", "get **it**
running", "evaluate **that** checkpoint" — every one of those is answerable by looking.

List the working directory and read enough to classify what is there. A directory holding
`*.hdf5`, `*.zarr`, `data/chunk-*`, `meta/info.json` or a HuggingFace snapshot is the
dataset. A directory holding model code, a `checkpoints/` or `*.safetensors`, or a name like
openpi / openvla / lerobot / act is the policy. A directory holding task definitions, an
`envs/` package or a MuJoCo / Isaac / SAPIEN dependency is the benchmark. If exactly one
candidate of a kind is present, that is the referent — say which paths you chose and carry
on.

**A missing, vague or oddly shaped argument is never a reason to stop.** Route on what you
can see, open the skill, and let the skill ask for what it still needs at the point it
actually needs it — by then most of it has been read off disk. Only genuine ambiguity that
survives looking (two policy repos, no dataset anywhere) is worth a question, and even then
name the candidates rather than asking an open one.

The failure mode this prevents is a real one and it is expensive: asked to "fine-tune this
policy on my dataset" in a directory holding exactly one policy repo and one directory of
HDF5 episodes, a model that stops to ask which policy and which dataset has spent a turn
to learn nothing a single directory listing would not have told it.

## Skills — reach for one when

<!-- BEGIN skill-inventory: scripts/skill_inventory.py -->
- `dockerize-repo` — a repo must run headless in a container, when CUDA, EGL…
- `package-benchmark` — a benchmark has to be evaluated by a policy, when its cameras…
- `serve-policy` — a checkpoint must answer a simulator or a robot over a socket…
- `train-policy` — a policy must be fitted to new data, when a repo has a working…
- `cross-eval` — a policy and a benchmark in different repos or containers must…
- `sft-campaign` — takes a named policy — often existing only as a paper plus an…
<!-- END skill-inventory -->

## Routing

```
dockerize-repo --+- classified benchmark -> package-benchmark -+
                 +- classified policy ----> serve-policy ------+-> cross-eval
```

"Set up", "install", "containerize" and "get X running" start at `dockerize-repo` even when
the goal is really evaluation; its classification picks the next stage. Two repos means two
first stages, run concurrently. `train-policy` branches off a built container.

Train, serve and eval requests go **straight to their own skill**. That skill checks its own
container prerequisites and comes back to `dockerize-repo` if they are missing — which is a
decision to make with the repo open, not one to make here. Sending every request through
`dockerize-repo` first is how a "finetune this" turns into a container discussion.

A request that spans the whole graph — "reproduce policy X and finetune it on benchmark(s)
Y", a policy that exists only as a paper, a full-vs-LoRA comparison across pairs — opens
`sft-campaign`, which owns the stages no worker skill covers (identity research, I/O
reconciliation, preparing the full-vs-LoRA decision for the user, training-runtime
discovery and discipline) and delegates the rest back into this graph. One known dataset
into one known trainer is still `train-policy`, not a campaign.

When two skills fit, take the earlier stage in the graph. When none obviously fits but the
task is clearly robot-learning, open `dockerize-repo`: classification is its first step.

Delegate each stage to its own subagent, passing paths rather than findings; nesting is
permitted.

## The registry

The registry of verified benchmark images is an MCP server named `nautilus`, not a file. Call
`list_benchmarks`, `lookup_benchmark` and `get_benchmark_spec`, matching the trailing name
because hosts prefix differently. **Not every host exposes it** — on Codex the plugin's
server cannot locate itself and never starts, so the tools are simply absent. That is a
missing convenience, not a missing capability: note it once and carry on reading the pinned
repo directly. Never let an absent registry become "unsupported". It indexes benchmarks only; there is no policy registry.
Never read `mcp/nautilus/data/*.yaml` instead. A miss means unregistered, not unsupported:
every negative carries a `reason` — read it, then carry on.

Read `references/registry-tools.md` if a registry call surprises you — an empty listing, a
`found: false` you doubt, a missing spec — and `references/host-capabilities.md` if an
instruction names a mechanism this host may lack, or no registry tool is exposed.
