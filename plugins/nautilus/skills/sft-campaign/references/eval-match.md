# Eval-match gate — prove the served checkpoint sees what it trained on

Read this at step 5, after training and before the first scored episode. The gate protects
the score from a serving path that shows the policy something other than its training data.
All three checks run against the same server that will produce the score.

## The three checks

**1. One live observation beside one training sample.** Instantiate the benchmark with an
eval seed, take the observation at reset, and push it through the serving preprocessor —
the training transform instantiated with `is_train=False`, not a rewrite.

- Per key, print shape, dtype, min / max next to the same key from a training sample after
  the training transform. Keys, shapes and dtypes are equal; ranges share one scale.
- Write both frames to PNG side by side, with rot180 and vflip variants of each, and look:
  the unmodified pair has the same orientation and colours, for every camera.
- Print the exact language string the client will send beside the strings in the training
  task table.
- Push the live observation through the policy's normalization too, not only the client's
  geometry, using the normalizer tensors the checkpoint saved — not the dataset's stats
  file. Report the per-key shift between the normalized live tensor and the normalized
  training sample in units of the training std. A shift of a few sigma on an image key
  fails the check even when the frames look identical and check 3 passes.

**2. One served action against the contract.** Request one chunk. Its dim equals the
environment's, every value sits inside the spec's bounds, and the gripper column follows the
spec's sign.

**3. Open-loop probe.** Send 20–40 training frames per task (image at t, state at t, the
task's instruction) through the websocket contract and compare the returned chunk with the
recorded `actions[t:t+chunk]`. Report row-0 MAE, chunk MAE, per-dimension correlation, and
the MAE of a zero predictor on the same frames. Pass: several-fold better than zero with
every dimension correlated (a dimension the data never moves is compared by value instead).
Anything else is a binding error to find, not a policy weakness to score.

The gate proves the binding. It proves neither closed-loop behaviour nor that the training
data suffices; the latter is step 2's question, asked before training.

## Serving contract

**Serve the environment's action dim, not the checkpoint's.** The generated eval client
truncates rows to the environment's dim and never pads. `--allow-action-dim-mismatch` is a
transport smoke, never a score. When the checkpoint's dim is smaller, pad server-side: zeros
for exactly the dims the training data never moves, with the padded dim and extended layout
declared in the contract.

**Preprocessing is the training transform class.** Cross-check the instantiated transform
against whatever sidecar the trainer wrote; where the sidecar is partial, the training
config is the authority.

**Enumerate the eval episodes' language up front.** Instantiate the benchmark with every
eval seed and collect the instruction strings before the eval starts.

## Acceptance criteria

- The three checks pass and their numbers, PNGs and open-loop output are on disk.
- **Stats identity.** The stats file or tensors the server loads are byte-identical to the
  ones this checkpoint trained against; the receipt holds the path and hash.
- **Per-dataset stats.** When training selected stats by dataset, the server selects them by
  a key derived from what it receives (the observation or the reset metadata). The key is
  unambiguous over the whole training task table, resolves for every eval task to the stats
  that task trained with, and a miss raises `INFER_FAILED` — never a default.
- **Language coverage.** Each collected string is marked seen or unseen in training, with
  counts; unseen strings are a protocol delta. If the policy reads cached embeddings, every
  string has an entry before the eval starts.
- **Embedding identity.** Entries from the training cache are reused. Before any new entry
  is computed, the same code on the same device reproduces an already-cached string at
  cosine ≥ 0.999.
- **Protocol.** In `results.json`, `action_dim_mismatch_allowed` is false and every
  episode's `max_steps` is the step cap used in step 2, or the difference is a protocol
  delta beside the score.
