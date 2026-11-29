---
description: "Give a simulation benchmark a runnable evaluation entry point and a machine-readable observation/action spec."
argument-hint: "<benchmark repo path>"
disable-model-invocation: true
---
# /nautilus:benchmark

Package the simulation benchmark named in `$ARGUMENTS` so a policy can be scored against it.
Resolve `$ARGUMENTS` from disk as `nautilus-router` says; an argument that is not in the
expected shape is never a reason to stop.

Then load the `package-benchmark` skill and work it end to end against that path.

This assumes the repo already has a working container image. If it does not, run
`/nautilus:dockerize` on it first — that is what decides the repo is a benchmark at all.
