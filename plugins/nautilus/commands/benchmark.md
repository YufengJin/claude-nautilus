---
description: "Give a simulation benchmark a runnable evaluation entry point and a machine-readable observation/action spec."
argument-hint: "<benchmark repo path>"
disable-model-invocation: true
---

# /nautilus:benchmark

Package the simulation benchmark named in `$ARGUMENTS` so a policy can be scored against it.

Resolve the path first. `$ARGUMENTS` may be a bare path, a benchmark name such as `LIBERO`
or `ManiSkill`, or a sentence with the path inside it. If nothing resolves, look through the
working directory for a tree that defines simulator tasks and use that; if several match,
list them and ask which. An argument that is not in the expected shape is never a reason to
stop.

Then load the `package-benchmark` skill and work it end to end against that path.

This assumes the repo already has a working container image. If it does not, run
`/nautilus:dockerize` on it first — that is what decides the repo is a benchmark at all.

For registry listing, submission or verification, use `/nautilus:registry`.
