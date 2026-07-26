---
description: "Train or finetune a policy on data it has no loader for: benchmark demonstrations, a LeRobot dataset, or local HDF5."
argument-hint: "<policy repo path> [benchmark <name> | lerobot <hf repo id> | hdf5 <path>]"
disable-model-invocation: true
---

# /nautilus:train

Train the policy named in `$ARGUMENTS` on the dataset named in `$ARGUMENTS`.

Two things have to come out of the argument: which repository holds the policy, and where
the training data comes from. Either may arrive as a bare path, a name, or a phrase inside a
sentence. If the data source is missing, ask for it — that one cannot be guessed. If only
the data source is missing, do not re-ask for the repo. An argument that is not in the
expected shape is never a reason to stop.

Then load the `train-policy` skill and work it end to end.

This assumes the policy repo already has a working container image; if it does not, run
`/nautilus:dockerize` on it first.
