---
description: "Run a policy against a simulation benchmark end to end and report the measured success rate."
argument-hint: "<policy repo path> <benchmark repo path>"
disable-model-invocation: true
---

# /nautilus:eval

Evaluate the policy against the benchmark named in `$ARGUMENTS`: load the `cross-eval` skill
and work it through to its result file. It finds both trees on disk, clones none and
prepares them itself, so a missing or oddly shaped argument is never a reason to refuse the
command.
