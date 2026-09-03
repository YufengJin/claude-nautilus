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

Five steps, each ending in something you can show: a recorded decision, a table of measured
numbers, a diff of two real samples, a training receipt, a match check against the live
benchmark — then a score. The campaign owns those and delegates the rest: containers to
`dockerize-repo`, dataloader wiring to `train-policy`, serving to `serve-policy`, scoring to
`cross-eval`. Keep a problems log from the first command; every failure becomes a rule with
its evidence. When a rule here and a measurement disagree, the measurement wins.

## Step 1 — the user's decisions, first, once

Two decisions belong to the user and cost nothing to ask: **full-parameter or LoRA**, and
**where training runs** — machine, scheduler, quota, lease, storage, what not to touch. Ask
both in one message covering every (policy, benchmark) pair. If the request or a standing
rule already says, do not ask: record the choice and whose it was. Prepare the decision
inputs in `references/finetune-decision.md` only when the user asks for a recommendation.
Then check whether the repo ships the chosen mode natively (a `use_lora` flag, a freeze
list) before opening the injection recipe — an injection you own is a last resort.

**The name is not the repo.** Establish what the policy is — paper, official repo, license,
framework, released checkpoints — and write one line per pair naming its coverage tier:
*released checkpoint* (serve and eval, never retrain), *recipe without weights* (finetune
from their base), *no support* (you author the data config). The tiers differ by an order
of magnitude of work. `references/identity-and-coverage.md` has the tier table and the
hidden dependencies to hunt now rather than at submit time.

Artifact: `campaign.md` — decisions with their owner, compute rules, a tier per pair.

## Step 2 — look at the dataset: six numbers and one question

Measure, per task, before converting anything:

1. episodes, and which subset — a download often ships several (motion-planning, RL, teleop);
2. episode-length distribution against the benchmark's registered step cap;
3. the step at which each demo first satisfies the success predicate, not its length;
4. per-dimension action min/max against the spec's bounds — a file named for a control mode
   is not thereby in that mode's units;
5. image keys, resolution, count and orientation — decode one frame to PNG and look;
6. the observation keys present, against the spec's `dropped_keys`.

Then ask one question of the numbers: **can a policy that sees only these observations, at
this pace, satisfy this benchmark's success predicate inside its step cap?** A goal that
lives in a dropped key or a hidden object makes the task unscoreable through this interface;
demos that first succeed past the cap cannot be imitated into the graded window, whatever
the loss says (measured: 72% → 4% from the cap alone). Either answer is a finding to
report, not a reason to train anyway.

Artifact: the measurement table — numbers and file paths, per task.

## Step 3 — diff the dataset against the model's own training batch

Pull one real batch from the policy's *own* training loader (train-policy's probe does this
in the container) and one sample of your converted data, and diff them: keys, shapes,
dtypes, value ranges, orientation, rotation representation, normalization and its stats
file, gripper sign, language, control rate and chunk, dataset format version. The
three-way table in `references/io-reconciliation.md` records that diff — one row per
contract, spec vs dataset vs policy — and a cell filled from memory is a blank cell.

The targeted change is whatever the diff says: a converter, a data config, an adapter. Two
conversions are legitimate — replay through the target controller, or clip exactly as the
controller clips — and hand-rescaling to the bounds is not. Store several state variants at
conversion time; scalars are free next to video. Validate by re-reading the converted data
with the *consumer's* reader and comparing element-wise against the source.

Artifact: the diff table and a validated conversion.

## Step 4 — train, and hold the turn

Every GPU-touching stage — replay, rendering, training, eval — runs under the user's lease
on a shared machine, held by a process detached from the tool call (`setsid nohup flock … -c
'docker wait <ctr>' &`) so it dies with the job, not with the call's timeout or the session. Smoke on the same execution path as the real run, with every periodic
interval shrunk so each hook fires once; watch the first few hundred steps for a
*decreasing* loss before walking away; monitor progress, failure signatures and terminal
states, so silence cannot pass for health. `references/cluster-training.md` carries
substrate discovery, the prologue, the -9 killer, resume chains and the shared-GPU rules.

**The campaign never yields during a wait — and prose alone has not held that line.**
Four sessions, three wordings of this paragraph, ended the turn "while training runs" with a
status report; none of them evaluated anything. So the wait is registered, not promised: the
moment a job you must see through starts (training, a queued job, an evaluation), write one
line to `.nautilus/hold-turn` in the working directory — what is awaited and how you will
know it is done (the bash guard writes it too when it sees `flock`, `docker wait`, `sbatch`,
a detached `docker run`). While that file exists the harness refuses to end the turn. Wait in
the foreground — one blocking command with the longest timeout the host allows, re-issued
until the condition holds; never a background task, which the guard refuses. Delete the file
only when a success rate exists or input only the user can give is missing; that deletion is
what ends the turn. Hosts without hooks get the same rule as prose, and it binds there too.

Artifact: the training receipt — steps, first and last loss, checkpoint path, adapter keys
counted if LoRA.

## Step 5 — prove eval matches training, then score

Before any episode is counted, three checks against the *served* checkpoint
(`references/eval-match.md`): one live observation from the benchmark through the serving
preprocessor beside one training sample — shape, dtype, range, orientation, keys, the exact
language string; one served action against the environment's dim and bounds, padding
server-side the dims the data never moves; and an open-loop probe — training frames in,
recorded actions compared, MAE against a zero predictor. A transposed image, an inverted
gripper or the wrong stats cannot pass all three. Then `serve-policy` and `cross-eval` per
pair. Scores come only from the eval client's results file, protocol deltas noted beside
them; never adjust anything toward a number.

## Delegation

Step 1 and the question in step 2 need the user. Everything after a recorded decision can
run in its own context as the `nautilus-sft-campaign` subagent: it reads `campaign.md`, stops
and names any decision it finds missing, and returns scores with their receipts. Delegate
when the main conversation must stay usable during the hours of training; it costs about
4× the tokens of running the skill in one context (measured: $159 vs $37 on comparable
campaigns — each nested worker re-reads the skills and hands findings back as text), so a
headless or batch run should work the skill directly.

## Verification

- [ ] `campaign.md` records mode and compute rules with their owner, and a tier per pair.
- [ ] Six measurements and the predicate question answered per task, with numbers.
- [ ] Diff table per pair; conversion re-read with the consumer's reader, element-wise.
- [ ] Smoke on the prod path; monitor covers failure and completion; the turn was held.
- [ ] All three eval-match checks recorded before the first scored episode.
- [ ] Scores from the client's results file; every failure in the problems log with its rule.
