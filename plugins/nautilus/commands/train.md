---
description: "Train or finetune a policy on data it has no loader for: benchmark demonstrations, a LeRobot dataset, or local HDF5."
argument-hint: "<policy repo path> [benchmark <name> | lerobot <hf repo id> | hdf5 <path>]"
disable-model-invocation: true
---
# /nautilus:train

Train the policy named in `$ARGUMENTS` on the dataset named in `$ARGUMENTS`. Resolve
`$ARGUMENTS` from disk as `nautilus-router` says; an argument that is not in the expected
shape is never a reason to stop.

If no dataset is named and none is on disk, ask for the data source alone, without
re-asking for the repo.

Then load the `train-policy` skill and work it end to end.

This assumes the policy repo already has a working container image; if it does not, run
`/nautilus:dockerize` on it first.
