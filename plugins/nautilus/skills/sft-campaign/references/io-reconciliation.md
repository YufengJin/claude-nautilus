# Steps 2 and 3 — measure the dataset, then diff it against the model's batch

Read this before writing any dataset converter or policy data config. Every rule below broke
a real run first; the evidence lines name the campaign that produced them.

## Step 2 — six measurements and one question, per task

Write a script, not a note. It walks every episode of the candidate subset and prints, per
task, numbers with the file they came from:

1. **Episodes and subset.** Count per file; list every subset the download ships
   (`motionplanning/`, `rl/`, `teleop/` on ManiSkill; clean vs randomized on RoboTwin).
2. **Episode lengths** — min / median / p95 / max — next to the benchmark's registered
   step cap (`max_episode_steps` in the spec's task inventory).
3. **Step to first success**: replay or read the per-step success flag and record the first
   index where the predicate holds; a demo can idle after success, so length is not it.
   Report the share of episodes whose first success is at or under the cap.
4. **Action range per dimension** — min / max and the share of |a| beyond the spec bounds.
5. **Images**: keys, shape, dtype, count; decode one frame from the *dataset* to PNG and put
   it beside a raw render from the live env, with rot180 and vflip variants.
6. **Observation keys present**, against the spec's `dropped_keys` and `hidden` objects.

Then the question the numbers answer: can a policy that sees only these observations, at
this pace, satisfy the success predicate inside the cap? Read the predicate in the
benchmark's source (`evaluate()`, `_check_success()`) and check that every quantity it
tests is either observable in a kept key or fixed across resets. A goal randomized per reset
and reachable only through a dropped key is "unscoreable through this interface"; a demo set
whose first-success step exceeds the cap is "cannot be imitated into the graded window".
Both are findings; neither is a reason to convert and train anyway.

## Step 3 — diff two real samples, then change only what the diff names

Take one real batch from the policy's **own** training loader — `train-policy`'s
`write_training_block.py` probes it in the container and writes the schema into the policy
spec — and one sample of your converted dataset read back through the same reader. Print
them side by side: key, shape, dtype, min / max, and for images the orientation PNG from
step 2. Every mismatch becomes a row of the table below, and the fix is whatever that row
names: a converter, a data config, an adapter. A row you can fill only from memory or
convention is a blank row.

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

**Store several state variants at conversion time.** Scalars cost nothing next to video.
The campaign stored `observation.state` (pos+quat+gripper, 9-D), `observation.state_axangle`
(8-D), `observation.joint_pos` (7-D) in one pass; both policies then bound to the dataset
without a second conversion. Retrofitting a variant means re-walking every episode.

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
921k-row tasks table → tokenizer/embedding caches sized in TB if taken at face value. Count
unique strings before precomputing anything (see cluster-training.md).

**Mixed subsets without metadata flags.** When clean and domain-randomized episodes share a
dataset with no field distinguishing them, per-frame encoded size is reliable side evidence
(clean scenes compress far smaller; the campaign saw a clean bimodal split, 0 violations
across 50 task blocks) — but always decode and eyeball a frame from each mode before
trusting it.

### A file named for the control mode is still not in that mode's units

The `action space` and `action norm` rows are separate for a reason, and a dataset filename
collapses them. Measured on ManiSkill's official demos, 2026-09-02, 200 episodes per file:

| source | min / max | share of \|a\| > 1 |
|---|---|---|
| `rl/trajectory.none.pd_joint_delta_pos.physx_cuda.h5` | −3.43 / +3.71 | 14–30% |
| `motionplanning/trajectory.h5` (stores `pd_joint_pos`) | −2.65 / +3.01 | 26–29% |
| the same demos after `replay_trajectory -c pd_joint_delta_pos` | −1.000 / +1.000 | 0.00% |

The spec declares the action space `pd_joint_delta_pos`, dim 8, bounds [-1, 1]. The file whose
name matches that control mode holds values up to 3.7 — recorded from an env whose controller
was not normalising — so the stored numbers are deltas in joint units, not the normalised
action the eval contract accepts. Feeding them to a policy trains it to emit targets the
environment silently clips.

Replaying through the *target* controller is what converts them; the 0.00% row is that same
data after replay. So: never take stored actions as contract-conformant because the filename
or a `control_mode` field says so — measure the range against the spec's bounds, and when it
does not fit, go to the controller's own code before touching a number. Two outcomes are
legitimate there and one is not:

- the controller **clips** (ManiSkill's does: `torch.clip(action, -1, 1)`, then maps to the
  joint's physical range) — then the clipped value is what the environment actually executed,
  and training on it is faithful to the demonstration;
- **replay** through the target controller regenerates conformant actions, which is the
  general answer when the stored space differs rather than merely overflowing;
- **rescaling by hand** — dividing by the observed max, min-maxing to [-1, 1] — is not. It
  invents a normalisation the demonstrator never used and the environment does not expect.

### The dataset must be able to succeed inside the benchmark's step cap

A demonstration set can match every other row of this table — right action space, right
cameras, right rate — and still be untrainable toward the score, because its episodes run
longer than the horizon the benchmark grades within. Measure two numbers per task before
converting anything: the registration's `max_episode_steps`, and the **step at which the
demonstration first satisfies the success predicate** (not the episode length — a demo may
idle after success).

Worked case, ManiSkill 2026-09-02. Both `motionplanning/` and `rl/` demos ship for
PickCube / PushCube / StackCube, whose caps are 50 steps. The motion-planning demos median
78 steps and reach success by step 50 in **6 / 0 / 0** episodes out of a thousand; the RL
subsets fit the cap (997 / 1023 / 932 usable). Two agents converted the same download: the
one that measured switched subsets; the one that checked only the control mode replayed
1,000 motion-planning episodes per task and trained on data whose pace cannot finish inside
the graded window — a clean loss curve over demonstrations the evaluator would truncate.

The cost was then measured end to end on the same checkpoint, same server, same contract,
50 episodes per cell: **PushCube-v1 scored 72.0% at a 100-step cap and 4.0% at the
registered 50-step cap** — an 18x collapse produced by nothing but the horizon, on demos
averaging 69.4 steps. A policy can imitate its demonstrations faithfully and still score
near zero because the demonstrations do not fit the window they are graded in.

The name is not evidence: "motionplanning" reads like the canonical IL source and is what
the repo's own scripts replay for imitation baselines, but which subset fits the protocol is
a measurement, not a convention. When no subset fits, that is a finding to report — say the
horizon does not admit the demonstrations rather than training anyway and reporting whatever
score comes out.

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
against the writer's `stats.json` before the first training step. Measured 2026-09-03:
lerobot 0.4.4's `RunningQuantileStats.update` squares the **uint8** image batch before the
`/255` rescale, so the squares wrap modulo 256 and `mean_of_squares - mean**2` collapses to
~0 — per-channel image std came out 50–100× too small (`0.0028` where `0.22` is right) while
every mean and every float feature matched to 1e-5. An image std that is not O(0.1–0.3) in
[0, 1] units is wrong whatever produced it; a ratio that differs per channel is the signature
of overflow.

But what the model *saw* is a property of the checkpoint, not of the file. The same day, a
campaign inferred from that file that its ACT backbone had trained on tensors in
[-274, +393], and a second inferred that a 4% Diffusion Policy score came from the same
cause — both wrong: lerobot's `make_dataset()` replaces every camera key's mean/std with
ImageNet constants when `use_imagenet_stats` is true, which is the default, so neither run
ever applied the overflowed std to a pixel. The proof was in the checkpoints all along:
`policy_preprocessor_*_normalizer_processor.safetensors` held `[0.485, 0.456, 0.406]` /
`[0.229, 0.224, 0.225]`. Before attributing any result to normalization, read the
normalizer the checkpoint saved; the stats file is upstream of overrides you have not read.

**A pretrained config carries its own embodiment.** Print the base checkpoint's declared
input features and diff them against the dataset's before submitting anything: one loader
rebuilt output features from the dataset unconditionally but kept the base's
`input_features` (wrong camera names *and* a 6-D state vs the dataset's 9-D), and the
documented rename escape hatch fixed only the names. The fix was a rebased copy of the base
config with empty input features so the loader rebuilt names, shapes and normalization
stats from the dataset together.
