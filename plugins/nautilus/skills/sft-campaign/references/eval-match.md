# Eval-match gate — prove the served checkpoint sees what it trained on

Read this at step 5, after training and before the first scored episode. Training can
converge cleanly onto a dataset and still score near zero because the *serving* path shows
the policy something else: a frame the other way up, a state in a different order, an
instruction it never saw, an action the environment clips. Three checks catch that class,
and all three run against the same server that will produce the score.

## The three checks

**1. One live observation beside one training sample.** Instantiate the benchmark with an
eval seed, take the observation at reset, and push it through the serving preprocessor —
the training transform instantiated with `is_train=False`, not a rewrite. Print, for each
key: shape, dtype, min / max, next to the same key from a training sample after the training
transform. Write both frames to PNG side by side with rot180 and vflip variants, and look.
Print the exact language string the client will send beside the strings in the training
task table. **Push the live observation through the policy's normalization too**, not only
the client's geometry (flip, resize, transpose), and report the per-key shift between the
normalized live tensor and the normalized training sample in units of the training std —
using the normalizer tensors the checkpoint saved, not the dataset's stats file (lerobot
overrides image stats with ImageNet constants by default, and the file does not know that).
A shift of a few sigma on an image key means the serving distribution is off even when the
frames look identical and the open-loop probe passes. A passing probe on training frames
proves the binding, not the closed-loop behaviour: a Diffusion Policy passed check 3 with a
79× margin and scored 4% (2026-09-03); its normalizer was fine, so the cause lay elsewhere —
which is exactly what the checks are for: they narrow the search, they do not end it.

**2. One served action against the contract.** Request one chunk. Assert its dim equals the
environment's, every value sits inside the spec's bounds, and the gripper column follows the
spec's sign. Dims the training data never moves are padded server-side with zeros, and the
padded layout is declared in the contract — eval clients truncate oversized chunks but never
pad short ones.

**3. Open-loop probe.** Send 20–40 training frames per task (image at t, state at t, the
task's instruction) through the websocket contract and compare the returned chunk with the
recorded `actions[t:t+chunk]`. Report row-0 MAE, chunk MAE, per-dimension correlation, and
the MAE of a zero predictor on the same frames. Expect several-fold better than zero with
every dimension correlated; anything else is a binding error to find, not a policy
weakness to score.

## What the gate proves, and what it does not

Measured 2026-09-02, DM-0.5 LoRA on ManiSkill: row-0 MAE 0.030–0.062 against a zero
predictor's 0.226–0.228, per-dim correlation 0.65–1.00, on all three tasks — and the same
checkpoint then scored 72% and 60% on two of them. A transposed image, an inverted gripper,
a mis-bound state or the wrong normalization quantiles could not have produced those
numbers.

The third task passed all three checks and scored 6%. Its goal was a hidden, per-reset
random target whose position lived in a dropped key: the gate proves the policy sees *what
it trained on*, not that what it trained on suffices — that is step 2's question, and it
has to be asked before training, not diagnosed after.

## Serving-side reconstruction rules

**Serve the environment's action dim, not the checkpoint's.** A 7-D-action checkpoint
against an 11-D mobile-manipulation env (arm 7 + base 3 + torso 1): the eval client
truncates oversized chunks (`[:env_dim]`) but never pads short ones, and its
dim-mismatch escape hatch is documented as a transport smoke, "never to produce a score".
Pad server-side — zeros for exactly the dims the training data never moves — declaring the
padded dim and extended layout in the contract. A wrapper class around the unmodified
7-D policy keeps the original server file untouched.

**Per-dataset norm stats need a serve-time key.** Training that selects normalization by
data path (one stats file per suite) leaves the server with no data path at inference.
Rebuild a key derivable from observations — exact task-language match against the training
task table (verify no cross-suite duplicates first), or a suite hint in the reset metadata —
and fail loudly (`INFER_FAILED`) on a miss instead of guessing.

**Reuse the training transform class, don't re-write preprocessing.** Instantiate the
training config's transform with `is_train=False` and cross-check it against whatever
sidecar the trainer wrote (`inference_config.json`); when the sidecar is partial, the
training config is the authority.

**Orientation by three-way PNG comparison.** Decode one frame from the training dataset,
render the same scene's raw frame, apply rot180 and vflip variants, and eyeball which one
matches — five minutes, more reliable than code comments.

**Embedding caches don't transfer across GPU architectures.** The same bf16 text encoder
produced cos≈0.985 embeddings on a different GPU generation vs the training cluster's cache;
the CPU path matched at cos≈0.9996. Reuse the training cache; when computing missing
entries, validate one already-cached string first and prefer the CPU path.

**Enumerate the eval episodes' language up front.** Per-episode generated instructions can
contain strings the training set never saw (the campaign: 17 unique strings across 60
episodes, 3 unseen). Instantiate the benchmark with the eval seeds, collect the strings,
check cache coverage, and precompute the gaps before the eval starts.
