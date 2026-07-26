---
description: "Run a policy against a simulation benchmark end to end and report the measured success rate."
argument-hint: "<policy repo path> <benchmark repo path>"
disable-model-invocation: true
---

# /nautilus:eval

Evaluate the policy against the benchmark named in `$ARGUMENTS`.

`$ARGUMENTS` may hold two paths, two names, or one sentence naming both sides — take out
whichever side you can identify. The `cross-eval` skill locates both trees itself by
searching the workspace and stops with a report if it cannot, so a missing or oddly shaped
argument is never a reason to refuse the command.

Then load the `cross-eval` skill and work it through to its result file.

It prepares the two sides by delegating to the `nautilus-serve-policy` and
`nautilus-package-benchmark` subagents, which is what keeps two long build logs out of this
conversation. Let it.
