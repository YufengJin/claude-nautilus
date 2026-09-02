---
name: sft-campaign
description: >-
  Takes a named policy — often existing only as a paper plus an unfamiliar repo — through
  reproduction and supervised finetuning onto one or more benchmarks, deciding full-parameter
  vs LoRA per pair. Use for "reproduce X and finetune it on Y/Z", "SFT this policy on that
  benchmark", or when a finetune spans checkpoint research, dataset conversion and cluster
  training — not for wiring one known dataloader, which is train-policy's job.
---

# SFT any policy on any benchmark

A campaign, not a single wiring job. This skill owns the stages no other skill covers —
establishing what the policy *is*, reconciling three I/O contracts, choosing full vs LoRA,
and keeping cluster training alive — and delegates the rest: containers to `dockerize-repo`,
dataloader wiring to `train-policy`, serving to `serve-policy`, scoring to `cross-eval`.
Keep a problems log from the first command; every failure becomes a rule with its evidence.

## Stage 0 — identity and coverage, before any clone

**The name is not the repo.** A "policy" may be a post-training method over someone else's
backbone (two sub-repos with mutually incompatible CUDA pins in one paper repo), and papers
share names across fields. Research first: paper, official repo, license, framework, and the
released-checkpoint inventory. Then write the coverage matrix — for each (policy, benchmark):

| tier | meaning | work |
|---|---|---|
| released checkpoint | official weights for this benchmark | serve + eval only; never retrain |
| recipe, no weights | configs exist, checkpoint doesn't | finetune from their base |
| no support | benchmark absent from the repo | author data config + conversion yourself |

The tiers differ by an order of magnitude of work; scope the campaign off this table.

Hunt hidden dependencies now, not at submit time: auxiliary models the method needs at train
time (alignment/distillation heads whose checkpoints are not in the repo), gated tokenizers
(a same-base `onnx-community/` or `mlx-community/` derivative usually ships them ungated —
only weights are truly gated), and base checkpoints that embed a `global_step` (a weight-only
resume then exits "already trained"; strip the counter into a `_step0` copy). A policy
shipped inside a multi-policy repo usually installs as an optional extra
(`pip install repo[thatpolicy]`); the bare package imports and then fails deeper in.

## Stage 1 — three-way I/O reconciliation

The core artifact: one table per (benchmark spec ↔ training dataset ↔ policy input) triple,
written before any conversion or config. Columns that have each broken a real run:

- **Action**: dim, effective dims (dataset 12-D / env 11-D / 7 with signal happens), space
  (EEF delta vs absolute joint — a "ready-made" LeRobot conversion of the same benchmark can
  be in the *wrong space* for the eval contract; the `eef`/`joint` in its name is the first
  clue), normalization (min/max vs z-score *per dataset within one repo*), gripper sign and
  metric range.
- **Rotation**: axis-angle vs euler vs quat vs 6D — read it off the checkpoint's own eval
  code, not off conventions. Store several state variants at conversion time (quat + axis-
  angle + joints); scalars are free next to video, and different policies want different ones.
- **Images**: keys, resolution, camera count, and orientation. The benchmark spec's `origin`
  describes the live env; the *dataset* may already be flipped or 180°-rotated. The only
  authority for what the checkpoint expects is its own eval preprocessing.
- **Format**: LeRobot v2.1 and v3.0 are mutually unreadable, and one author's datasets can
  mix both. Check the policy's *embedded* reader version before choosing conversion tooling.
- **Rate & chunk**: dataset `fps` fields lie; derive control rate from the benchmark contract.
- **Horizon**: step cap vs the demos' step-to-first-success — 78-step demos cannot be
  imitated into a 50-step window, whatever the loss says. Measure before converting.

Read `references/io-reconciliation.md` before writing any converter — it carries the worked
examples and the full column checklist.

## Stage 2 — full-param vs LoRA: prepare the inputs, the user decides

Which finetuning mode to use is the user's call, not the skill's. Your job is to make that
call cheap and informed: fill in, per pair, what the repo ships (most academic repos are
full-param only; LoRA is an injection you would own), the data scale, the compute the user
actually has (stage 3 establishes it), the VRAM/storage cost of each mode, and the measured
evidence in `references/finetune-decision.md`. Then put the choice to the user with a
recommendation — one question covering all pairs at once, not one per pair. Proceed without
asking only when the user has already stated a preference (in this request or as a standing
rule); record whose decision it was either way. The reference also carries the injection
recipe and the checks (adapter keys in every checkpoint, EMA merge before serving) that
apply once LoRA is chosen.

## Stage 3 — establish the training runtime, then hold the discipline

Where training runs is not the skill's assumption to make. Some users train on the local
GPU box, some on a cluster; the cluster may be Slurm, Kubernetes, or something bespoke.
**First ask the user for their compute rules** — which machine(s), scheduler and partition,
walltime and quota limits, storage layout (what is fast, what is shared, what is quotaed),
whether compute nodes have internet, submission etiquette. **If they have none to give,
discover it**: probe for schedulers (`sbatch`/`squeue`, `kubectl`, …), read login banners
and site docs, check GPU inventory and mounts, and write down what you found as the rules
for the rest of the campaign.

A shared workstation is a substrate too: the scheduler is whatever lease its users agreed
on, and *every* GPU-touching stage — replay and rendering, not just training — goes under it.
The discipline that holds on every substrate: smoke on the **same execution path** as the
real run (a 1-GPU smoke does not test the multi-GPU launcher); checkpoint interval chosen
by recompute tolerance, not disk; exitcode -9/SIGKILL means host RAM, not CUDA (many-core
boxes want `MALLOC_ARENA_MAX=2` from day one); count unique keys × item size before
precomputing any embedding cache; monitor progress *and* failure signatures *and*
terminal states — silence must not look like health. Walltime-limited schedulers add
resume chains and their traps (the scheduler copies the submitted script; a base checkpoint
carrying a step counter makes a weight-only resume exit "complete"). `references/cluster-training.md`
carries the probe list, the universal discipline, and the Slurm-specific shapes.

**The campaign never yields during a wait.** Three sessions died identically: they ended the
turn "while training runs", handing the wait to a background watcher — and when the watcher
ended, so did the session. No convergence check, no eval, no score. A queued or running job
is not a stopping point. Hold the turn with a *foreground* wait loop over the scheduler and
the newest log, and end it only when a success rate exists, input only the user can give is
missing, or the user says stop.

## Stage 4 — serve and score

`serve-policy` then `cross-eval`, per pair. Feed the stage-1 table into the serve adapter:
orientation, rotation representation, norm stats (which stats file the checkpoint expects is
part of *its* identity — dataset-stats siblings can be byte-identical, diff before agonizing),
execute/merge semantics. Serve the *environment's* action dim: pad dims the training data
never moves with zeros server-side — eval clients truncate oversized chunks but never pad
short ones, and a client's dim-mismatch escape hatch smoke-tests transport, not a score.
Note protocol deltas against the paper (episode counts, noise
seeding) next to the number. Never adjust anything toward the published figure.

## Verification

- [ ] Coverage matrix written before cloning; tier stated per pair.
- [ ] I/O reconciliation table exists per pair; conversion validated by re-reading a sample
      and comparing element-wise against the source.
- [ ] Full/LoRA choice recorded with its reason; LoRA checkpoints show adapter keys.
- [ ] Every training chain smoked on the prod path; monitor covers failure and completion.
- [ ] Scores come from the eval client's results file, with protocol deltas noted.
- [ ] The problems log has an entry — problem, root cause, fix, generalized rule — for every
      failure hit; nothing was fixed silently.
