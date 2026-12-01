# Steps 2 and 3 — measure the dataset, then diff it against the model's batch

Read this before writing any dataset converter or policy data config.

## Step 2 — how to take the six measurements

Write a script, not a note: it walks every episode of the candidate subset and prints, per
task, numbers with the file they came from.

- **Subsets**: list every subset the download ships.
- **Lengths**: min / median / p95 / max beside the benchmark's registered step cap, and the
  spec's `max_steps` for that task beside both.
- **First success**: replay or read the per-step success flag, record the first index where
  the predicate holds, and report the share of episodes at or under the cap.
- **Actions**: per-dim min / max and the share of |a| beyond the spec bounds; list the
  columns that never vary.
- **Images**: decode one *dataset* frame to PNG beside a raw live-env render, with rot180
  and vflip variants.
- **Keys**: against the spec's `dropped_keys` and the objects the renderer hides.

For the predicate question, read the benchmark's success code and check that every quantity
it tests is observable in a kept key or fixed across resets.

**Choose the subset by measurement, not convention.** Prefer the one that matches the eval
protocol over "all the data", and report how many of its episodes first succeed within the
cap. When no subset fits, report that the horizon does not admit the demonstrations rather
than training anyway. Build a chosen subset as a derived dataset (rewritten meta + symlinked
media).

## Step 3 — the diff

The real batch comes from `train-policy`'s `write_training_block.py`, which probes the
policy's own loader in the container; read your converted sample back through the same
reader. Print them side by side — key, shape, dtype, min / max, and the step-2 orientation
PNG — and make every mismatch a row of the table below. Print the base checkpoint's declared
input features too, and diff them against the dataset's.

## The table to write, per (policy, benchmark) pair

One row per contract, three columns: what the **benchmark spec** declares, what the
**training dataset** actually stores, what the **policy code** consumes. A cell you filled
from memory or convention instead of from a probe or the code is a blank cell.

| contract | what to pin down |
|---|---|
| action dim | spec dim vs dataset dim vs the dims that vary; what fills every env dim the policy does not predict |
| action space | EEF delta / EEF abs / joint abs; per-arm layout for bimanual |
| action norm | min/max vs z-score vs quantile, for *this* dataset's config; which stats file; delta-before-or-after-norm |
| gripper | index, sign convention, binary vs metric, per-arm indices |
| rotation | axis-angle / euler / quat(xyzw or wxyz) / 6D — in state AND in action |
| images | keys, resolution, count, color order, origin — the spec's `origin` describes the live env buffer, not the dataset |
| state | ordered component layout and width the policy's proprio encoder was built for |
| language | per-task vs per-episode vs per-frame; count of unique strings |
| rate/chunk | control Hz from the benchmark contract (not the dataset fps field); chunk len |
| horizon | the benchmark's per-task step cap vs the dataset's episode lengths and step-to-first-success |
| format | LeRobot codebase_version vs the policy's embedded reader version |

## Converting actions

When the measured range does not fit the spec's bounds, or the stored space differs, read
the target controller's own code before touching a number. Two conversions are legitimate:
**replay** through the target controller, the answer whenever the stored space itself
differs; or **clip**, only where the controller clips identically, so the clipped value is
what the environment executed. **Rescaling by hand** (dividing by the observed max,
min-maxing to the bounds) is not legitimate: it invents a normalization the demonstrator
never used.

## Acceptance criteria

**The table**

- **Action space.** The dataset cell is read from stored metadata (`names` in
  `meta/info.json`, or the source schema) and agrees with the values, never taken from the
  dataset's name. It equals the benchmark contract's, or the change between them is listed.
- **Action range.** Measured on the converted data, the share of |a| beyond the bounds the
  spec declares is 0 in every dimension.
- **Action dims.** Over all episodes, every column the policy does not predict is one whose
  min equals its max.
- **Orientation.** A frame from the observation the policy receives at eval has the same
  orientation as a frame from its training data, per camera and per pair: compare the PNGs,
  and check them against the checkpoint's own eval preprocessing.
- **Rotation.** Representation and component order are read from the policy's eval code; a
  converted value matches an independent computation (e.g. scipy).
- **Rate.** The serving `dt` equals 1 / the spec's `control_hz`, which matches the
  benchmark's own stepping protocol. The dataset's `fps` is recorded beside them and any
  difference explained.
- **Model features.** The input and output features of the *instantiated* training model —
  names, shapes, normalization stats — equal the dataset's, not the base checkpoint's
  embodiment. Checked before anything is submitted.

**The conversion**

- **Reader.** It opens with the *consumer's* reader (the policy's embedded one, not just the
  writer's); a derived subset does too.
- **Content.** Episodes are paired by source identity and the pairing is printed; episode
  and frame counts match. For several episodes across several tasks, state and action are
  exact (after the listed changes), language is exact, and video mean-abs-diff is at
  lossy-codec level (~0.01 in [0,1]).
- **Frames decode.** Per-camera std and distinct-value counts from real decoded frames, on
  the machine that trains. A successful import is not evidence.
- **Subset membership.** It is read from a metadata field. Without one, the evidence used
  instead holds across all tasks with zero violations, and one decoded frame from each mode
  confirms it.

**The stats**

- **Values.** Recomputed from the source in float64 and diffed against the generated stats
  file before the first training step; mean and std both agree. An image std that is not
  O(0.1–0.3) in [0, 1] units is wrong whatever produced it.
- **Identity.** The stats file training used, including one the repo generates on first run,
  is captured and pinned with the checkpoint by path and hash.
- **Attribution.** What the model saw is a property of the checkpoint. Any claim that
  normalization explains a result cites the normalizer the checkpoint saved, not the
  dataset's stats file.
