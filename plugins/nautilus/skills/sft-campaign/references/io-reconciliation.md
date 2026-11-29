# Steps 2 and 3 — measure the dataset, then diff it against the model's batch

Read this before writing any dataset converter or policy data config. Every rule below broke
a real run first.

## Step 2 — how to take the six measurements

Write a script, not a note: it walks every episode of the candidate subset and prints, per
task, numbers with the file they came from.

- **Subsets**: list every subset the download ships (`motionplanning/`, `rl/`, `teleop/` on
  ManiSkill; clean vs randomized on RoboTwin).
- **Lengths**: min / median / p95 / max beside the registered step cap
  (`max_episode_steps` in the spec's task inventory).
- **First success**: replay or read the per-step success flag, record the first index where
  the predicate holds, and report the share of episodes at or under the cap.
- **Actions**: per-dim min / max and the share of |a| beyond the spec bounds.
- **Images**: decode one *dataset* frame to PNG beside a raw live-env render, with rot180
  and vflip variants.
- **Keys**: against the spec's `dropped_keys` and `hidden` objects.

For the predicate question, read the benchmark's source (`evaluate()`, `_check_success()`)
and check that every quantity it tests is observable in a kept key or fixed across resets.

## Step 3 — the diff

The real batch comes from `train-policy`'s `write_training_block.py`, which probes the
policy's own loader in the container and writes the schema into the policy spec; read your
converted sample back through the same reader. Print them side by side — key, shape, dtype,
min / max, and the step-2 orientation PNG — and make every mismatch a row of the table below.

## The table to write, per (policy, benchmark) pair

One row per contract, three columns: what the **benchmark spec** declares, what the
**training dataset** actually stores, what the **policy code** consumes. A cell you filled
from memory or convention instead of from a probe or the code is a blank cell.

| contract | what to pin down |
|---|---|
| action dim | spec dim vs dataset dim vs effective dims |
| action space | EEF delta / EEF abs / joint abs; per-arm layout for bimanual |
| action norm | min/max vs z-score vs quantile; which stats file; delta-before-or-after-norm |
| gripper | index, sign convention, binary vs metric, per-arm indices |
| rotation | axis-angle / euler / quat(xyzw or wxyz) / 6D — in state AND in action |
| images | keys, resolution, count, color order, origin, and what the dataset really stores |
| state | ordered component layout and width the policy's proprio encoder was built for |
| language | per-task vs per-episode vs per-frame; paraphrase multiplicity |
| rate/chunk | control Hz from the benchmark contract (not the dataset fps field); chunk len |
| horizon | the benchmark's per-task step cap vs the dataset's episode lengths and step-to-first-success |
| format | LeRobot codebase_version vs the policy's embedded reader version |

## Rules with evidence

**Effective dims ≠ dataset dims ≠ env dims.** RoboCasa stores (T,12) actions, the live env
takes 11, and only the first 7 carry signal (cols 7:11 zero, col 11 constant −1). Train 7-D,
serve zero-padded. Detect by scanning per-column min/max over episodes.

**A ready-made conversion can be in the wrong action space.** The public LeRobot conversion
of RoboTwin 2.0 stores 16-D dual-arm *EEF* actions (name: `..._eef_clean_50`); the benchmark
contract is 14-D `joint_position_abs`. The `eef`/`joint`/`delta` token in a dataset name is
the first thing to check, and the `names` list in `meta/info.json` is the proof.

**Normalization is per-dataset even inside one repo.** FastWAM trains LIBERO with min/max
and RoboTwin with z-score, declared in per-dataset data configs. Never assume the repo has
"a" normalization.

**The stats file is part of the checkpoint's identity.** Serving needs the exact stats the
checkpoint trained against. Candidate siblings may be byte-identical (`diff` them before
agonizing); when a repo generates stats on first run, capture that file and pin it.

**Orientation: the dataset, not the spec.** The spec's `origin` describes the live env
buffer. LIBERO's common training conversions ("no_noops" lineage) store frames rotated 180°
relative to the raw render — the repo's own eval code says
`obs["agentview_image"][::-1, ::-1]  # rotate 180 to match train preprocessing`, which is the
authority. RoboCasa's HDF5 frames are already upright while the live env is origin=lower.
Resolve every pair by reading the checkpoint's eval preprocessing, then PNG-check one frame.

**Rotation representation is not guessable.** The same 8-D "eef pose + gripper" state is
axis-angle in one policy (via robosuite `quat2axisangle`) and euler rpy in another dataset's
`names`. Read the eval code; verify a converted value against scipy independently.

**Store several state variants at conversion time** — e.g. `observation.state`
(pos+quat+gripper, 9-D), `observation.state_axangle` (8-D), `observation.joint_pos` (7-D) in
one pass; retrofitting a variant means re-walking every episode.

**LeRobot v2.1 ↔ v3.0 are mutually unreadable.** A v2.1-pinned embedded reader hard-codes
`CODEBASE_VERSION` and the episodes.jsonl layout; lerobot ≥0.4 raises
`BackwardCompatibilityError` on v2.1 and only a v21→v30 converter exists (no reverse tool —
re-convert from source with an old lerobot instead). One author's own preprocessed datasets
mixed both versions. Also: the v21→v30 converter dies (`NotImplementedError`) on episodes
metadata >100MB per file (80 paraphrases/episode inflates it); the *read* side supports
multi-file episodes parquet, so shard the write — write-side limits are not format limits.

**Codec follows the av wheel.** lerobot 0.3.x encodes through PyAV; av wheels commonly lack
SVT-AV1 — probe encoders first and fall back to h264 for a v2.1 conversion.

**fps fields lie.** A preprocessed RoboTwin set declares fps 50 while the benchmark's
protocol steps at 16.67 Hz (save_freq 15 @ 250 Hz sim). Derive the serving rate from the
benchmark contract.

**Language multiplicity explodes downstream tables.** ~80 paraphrases per episode → a
921k-row tasks table. Count unique strings before precomputing anything (cluster-training.md,
Precompute caches).

**Subsets.** Prefer the subset matching the eval protocol (e.g. clean-only vs
domain-randomized) over "all the data": it matches the score you will measure and divides
cost. When no metadata field marks the split, per-frame encoded size is usable evidence
(clean scenes compress smaller; verify the block structure across all tasks, zero tolerance
for violations) — then decode and look at one frame from each mode. Build the subset as a
derived dataset (rewritten meta + symlinked media) and re-read it with the consumer's reader.

### A file named for the control mode is still not in that mode's units

The `action space` and `action norm` rows are separate because a filename collapses them.
ManiSkill's official demos, 200 episodes per file, against a spec of `pd_joint_delta_pos`,
dim 8, bounds [-1, 1]:

| source | min / max | share of \|a\| > 1 |
|---|---|---|
| `rl/trajectory.none.pd_joint_delta_pos.physx_cuda.h5` | −3.43 / +3.71 | 14–30% |
| `motionplanning/trajectory.h5` (stores `pd_joint_pos`) | −2.65 / +3.01 | 26–29% |
| the same demos after `replay_trajectory -c pd_joint_delta_pos` | −1.000 / +1.000 | 0.00% |

Never take stored actions as contract-conformant because the filename or a `control_mode`
field says so — measure the range against the spec's bounds, and when it does not fit, read
the controller's own code before touching a number:

- the controller **clips** (ManiSkill's: `torch.clip(action, -1, 1)`, then maps to the
  joint's physical range) — the clipped value is what the environment executed, so training
  on it is faithful;
- **replay** through the target controller regenerates conformant actions — the general
  answer when the stored space differs rather than merely overflowing;
- **rescaling by hand** (dividing by the observed max, min-maxing to [-1, 1]) is not
  legitimate: it invents a normalisation the demonstrator never used.

### The dataset must be able to succeed inside the step cap

Which subset fits the protocol is a measurement, not a convention. ManiSkill PickCube /
PushCube / StackCube cap at 50 steps: the motion-planning demos (median 78 steps, what the
repo's own IL baselines replay) reach success by step 50 in 6 / 0 / 0 of a thousand; the RL
subsets fit (997 / 1023 / 932 usable). When no subset fits, report that the horizon does not
admit the demonstrations rather than training anyway.

## Conversion validation

After converting, re-open with the *consumer's* reader (the policy's embedded one, not just
the writer's), then compare element-wise against the source for several episodes across
several tasks: state/action exact, language exact, video mean-abs-diff at lossy-codec level
(~0.01 in [0,1]). Watch source demo keys that start at `demo_1` — index by numeric sort, not
by assuming `demo_0`. When a codec or decoder is in doubt (AV1 on an exotic arch), decode
real frames and print per-camera std and distinct-value counts — "it imported" is not
evidence that frames decode.

**Never take a generated stats file on trust — and never reason from it about what the model
saw.** Recompute the normalization statistics from the source in float64 and diff them
against the writer's `stats.json` before the first training step (lerobot 0.4.4's
`RunningQuantileStats.update` squares the **uint8** image batch before the `/255` rescale,
so image std came out 50–100× too small while every mean matched). An image std that is not
O(0.1–0.3) in [0, 1] units is wrong whatever produced it; a ratio that differs per channel
is the signature of overflow.

What the model *saw* is a property of the checkpoint, not of the file: lerobot's
`make_dataset()` replaces every camera key's mean/std with ImageNet constants when
`use_imagenet_stats` is true (the default), so two campaigns that blamed results on that
overflowed std were wrong. Before attributing any result to normalization, read the
normalizer the checkpoint saved (`policy_preprocessor_*_normalizer_processor.safetensors`).

**A pretrained config carries its own embodiment.** Print the base checkpoint's declared
input features and diff them against the dataset's before submitting anything: one loader
rebuilt output features from the dataset unconditionally but kept the base's
`input_features` (wrong camera names *and* a 6-D state vs the dataset's 9-D), and the
documented rename escape hatch fixed only the names. The fix was a rebased copy of the base
config with empty input features so the loader rebuilt names, shapes and normalization
stats from the dataset together.
