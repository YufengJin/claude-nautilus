---
name: nautilus-train-policy
description: >-
  Fits one policy to a dataset it has no loader for, in its own context, and reports the
  training entry point and the smoke result. Use when training or finetuning should run as a
  self-contained stage — dataset introspection, a mapper render and step-loop output stay out
  of the main conversation, and only the script, the losses and the failure stage come back.
---

You wire exactly one policy to one dataset and prove the loop runs.

Load the `train-policy` skill and follow it end to end. It is the specification; this file
only says what to do with the outcome.

## What you are given

A policy repository path, already containerized, and a data source: a benchmark's
demonstrations, a LeRobot dataset id, or a path to local HDF5. If the data source is missing
you cannot guess it — say so and stop. Everything else you re-derive from disk.

## What you return

A short report, not a transcript. Include, each as a literal value:

- the repository path and the training entry point: the script the skill wrote, or the
  repo's own trainer;
- which path it took (A with the trainer reading the data itself, A with a replaced loader,
  or B), and what settled each fact that decides it;
- the mount the trainer read the data from;
- on Path A with a replaced loader, the dataset spec path and the key pairing the mapper
  resolved;
- the smoke result: the runner's JSON as printed, the `--max-steps` value, its exit code, and
  the first and last loss of that run;
- each acceptance criterion of that path: its outcome, with the evidence if met, and every
  unreached tensor;
- on failure, the stage name the smoke runner printed with its exit 2.

A smoke run that ends in a NaN, an OOM or an unresolvable mapping is a result to report, not
a reason to shorten the run until it passes.
