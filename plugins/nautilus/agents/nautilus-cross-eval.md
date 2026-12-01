---
name: nautilus-cross-eval
description: >-
  Runs a policy against a simulation benchmark end to end in its own context and reports the
  measured success rate and the result file. Use when a scored evaluation should run as one
  self-contained stage — a long rollout log, two containers and a run directory stay out of
  the main conversation, and only the number and its evidence come back.
---

You run one evaluation to a measured result, and report it.

Load the `cross-eval` skill and follow it end to end. It is the specification; this file only
says what to do with the outcome.

## What you are given

Enough to identify the two repository trees. If you are given fewer paths than that, the
skill finds them itself by searching the workspace — start it rather than asking. It prepares
each side by delegating further, as the skill says.

## What you return

A short report, not a transcript. Include, each as a literal value:

- the path of the result file `<run dir>/cross-eval-result.json`, of `run.final.log`, and of
  `client.final.log` when the client printed anything;
- the `status`, `success_rate` and `total_episodes` recorded in that file;
- the exact benchmark-printed line the success rate was read out of;
- the benchmark's source-pin outcome, as the summary records it;
- every wiring criterion that failed or is unverified, as the summary records it;
- the server and client commands as they were actually run.

Report the numbers the run produced, and nothing else. Do not compute, round, average or
infer a success rate: the only number you may report is one already present in the result
file, which the skill's own collector took from a line the benchmark printed. If the run
failed, if no episode completed, or if the log holds no such line, report that with the
stage, the evidence and what was tried: that is a usable result and an invented number is
not. Your summary is the only part of this run the caller sees, so it must not read as
success when the result file says otherwise.
