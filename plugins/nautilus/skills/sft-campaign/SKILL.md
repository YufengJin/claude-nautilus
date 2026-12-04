---
name: sft-campaign
description: >-
  Takes a named policy — often existing only as a paper plus an unfamiliar repo — through
  reproduction and supervised finetuning onto one or more benchmarks, full-parameter or LoRA
  as the user decides. Use when asked to "reproduce X and finetune it on Y/Z" or "SFT this
  policy on that benchmark", to train and score a policy on several benchmarks, or when a
  finetune spans checkpoint research, dataset conversion and cluster training — not for
  wiring one known dataloader, which is train-policy's job.
---

# SFT any policy on any benchmark

Five steps, each ending in something you can show: a recorded decision, a table of measured
numbers, a diff of two real samples, a training receipt, a match check against the live
benchmark — then a score. The campaign owns those and delegates the rest: containers to
`dockerize-repo`, dataloader wiring to `train-policy`, serving to `serve-policy`, scoring to
`cross-eval`. Keep a problems log, `problems.md`, from the first command: each failure with
its stage and evidence, what was tried, the outcome, and the rule it yields. Where a name, document or
convention disagrees with a measurement, the measurement wins. Each reference below states
acceptance criteria; every one that applies to the pair must hold before it is scored.

## Step 1 — the user's decisions, first, once

Two decisions belong to the user and cost nothing to ask: **full-parameter or LoRA**, and
**where training runs** — machine, scheduler, quota, lease, storage, what not to touch. Ask
both in one message covering every (policy, benchmark) pair. If the request or a standing
rule already says, do not ask: record the choice and whose it was. Prepare the decision
inputs in `references/finetune-decision.md` only when the user asks for a recommendation.
Then check whether the repo ships the chosen mode natively (a `use_lora` flag, a freeze
list); follow that reference's injection steps only when it does not. Whatever the mode,
its sample-budget section applies.

**The name is not the repo.** Establish what the policy is — paper, official repo, license,
framework, released checkpoints — and write one line per pair naming its coverage tier:
*released checkpoint* (serve and eval; retrain only if asked), *recipe without weights*
(finetune from their base), *no support* (you author the data config).
`references/identity-and-coverage.md` has the tier table and the dependency inventory to
complete before any job is submitted.

Artifact: `.nautilus/campaign/campaign.md` in the request's directory, `problems.md` beside
it — decisions with their owner, compute rules, a tier per pair.

## Step 2 — look at the dataset: six numbers and one question

For each benchmark, first apply *The source pin* in `nautilus-router`; its outcome goes in
`campaign.md`. Then measure, per task, before converting anything:

1. episodes, and which subset — a download often ships several (motion-planning, RL, teleop);
2. episode-length distribution against the benchmark's registered step cap;
3. the step at which each demo first satisfies the success predicate, not its length;
4. per-dimension action min/max against the spec's bounds — a filename or a `control_mode`
   field is not a measurement;
5. image keys, resolution, count and orientation — decode one frame to PNG and look;
6. the observation keys present, against the spec's `dropped_keys`.

Then ask one question of the numbers: **can a policy that sees only these observations, at
this pace, satisfy this benchmark's success predicate inside its step cap?** Yes requires
every quantity the predicate tests to be observable through the interface and the demos to
first succeed within the cap. No is a finding to report, not a reason to train anyway.

Artifact: the measurement table — numbers and file paths, per task.

## Step 3 — diff the dataset against the model's own training batch

Pull one real batch from the policy's *own* training loader (train-policy's probe does this
in the container) and one sample of your converted data, and diff them: keys, shapes,
dtypes, value ranges, orientation, rotation representation, normalization and its stats
file, gripper sign, language, control rate and chunk, dataset format version. The
three-way table in `references/io-reconciliation.md` records that diff — one row per
contract, spec vs dataset vs policy — and a cell filled from memory is a blank cell. That
reference also says how to take step 2's measurements.

The targeted change is whatever the diff says: a converter, a data config, an adapter. Two
action conversions are legitimate — replay through the target controller, or clip exactly
as the controller clips — and hand-rescaling to the bounds is not. Store several state
variants at conversion time; scalars are free next to video. Validate by re-reading the
converted data with the *consumer's* reader and comparing element-wise against the source.

Artifact: the diff table and a validated conversion.

## Step 4 — train, and see it through

Every GPU-touching stage — replay, rendering, training, eval — runs under the user's lease
on a shared machine, held by a process detached from the tool call (`setsid nohup flock … -c
'docker wait <ctr>' &`) so it lasts exactly as long as the job. Smoke on the same execution
path as the real run, with every periodic interval shrunk so each hook fires once; watch the
first few hundred steps for a *decreasing* loss before walking away; monitor progress,
failure signatures and terminal states, so silence cannot pass for health.
`references/cluster-training.md` carries substrate discovery, resume chains, the smoke
contract, monitoring and the shared-GPU rules.

**Decide at launch whether this turn needs the result.** If the turn is pointless without
it — a smoke of a few minutes, an eval of a quarter hour — wait in the foreground: one
command that blocks until the completion marker exists, with the longest timeout the host
allows, not a loop of short checks. Where hooks exist, register that wait first, and the
turn cannot end until you release it:

    python3 "${CLAUDE_PLUGIN_ROOT}/hooks/hold.py" add "<what> | done when: <file or condition>"
    python3 "${CLAUDE_PLUGIN_ROOT}/hooks/hold.py" done <n|all>

A job measured in hours is not held: report the start evidence, the log path, the completion
marker and the next step, and let a later session or subagent pick it up from the receipts.
Either way the stage must finish on disk with nobody watching.

Artifact: the training receipt — first and last step, first and last loss beside the loss
floor, checkpoint path, adapter keys counted if LoRA.

## Step 5 — prove eval matches training, then score

Before any episode is counted, three checks against the *served* checkpoint
(`references/eval-match.md`): one live observation from the benchmark through the serving
preprocessor beside one training sample — shape, dtype, range, orientation, keys, the exact
language string; one served action against the environment's dim and bounds; and an
open-loop probe — training frames in, recorded actions compared, MAE against a zero
predictor. A failed check stops the pair before scoring. Then `serve-policy` and
`cross-eval` per pair. A pair's score is the `success_rate` of its `cross-eval-result.json`
when that says `passed`, protocol deltas noted beside it; otherwise it has none, whatever
another file says. Never adjust anything toward a number.

## Delegation

Step 1 and the question in step 2 need the user. Everything after a recorded decision can
run in its own context as the `nautilus-sft-campaign` subagent: it reads `campaign.md`, stops
and names any decision it finds missing, and returns scores with their receipts. Delegate
when the main conversation must stay usable during the hours of training; at about 4× the
tokens, a headless or batch run works the skill directly.

## Verification

- [ ] `campaign.md` records mode and compute rules with their owner, and a tier per pair.
- [ ] Six measurements and the predicate question answered per task, with numbers.
- [ ] Diff table per pair; conversion re-read with the consumer's reader, element-wise.
- [ ] Smoke on the prod path; monitor covers failure and completion; a running job was
      either seen through or handed on with its log path and completion marker.
- [ ] All three eval-match checks recorded before the first scored episode.
- [ ] Every applicable reference criterion and each delegated stage's acceptance
      recorded pass or fail with evidence; each stage's record path in `campaign.md`.
- [ ] Scores from `cross-eval-result.json`, or none with its status; every failure in the problems log with its rule.
