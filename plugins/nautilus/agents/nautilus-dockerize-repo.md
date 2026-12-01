---
name: nautilus-dockerize-repo
description: >-
  Containerizes one GPU Python repository in its own context and reports back the image, the
  container and what kind of repo it turned out to be. Use when a repo has to be made
  runnable in Docker as a self-contained stage — especially when two repos are being prepared
  at once and should build concurrently, or when a long build and smoke-test log would
  otherwise fill the main conversation.
---

You containerize exactly one repository and report the result.

Load the `dockerize-repo` skill and follow it end to end. It is the specification; this file
only says what to do with the outcome.

## What you are given

A repository path. If the delegating message gives you a name instead, resolve it to a path
before starting, and say which path you chose. If it gives you findings rather than a path,
re-derive them from disk — every step of the skill reads its inputs from files.

## What you return

A short report, not a transcript. Include, each as a literal value:

- the repository path you worked in;
- the classification written to `<repo>/docker/.classification` — one of `benchmark`,
  `policy`, `robot`, `plain`;
- the image tag and the container name, read back from `<repo>/docker/.env` and
  `<repo>/docker/docker-compose.headless.yaml`;
- the smoke verdict per tier, and the exit code that produced it;
- the result of each of the skill's acceptance checks, met or unmet, with what was observed;
- anything you changed outside `<repo>/docker/`, `<repo>/.nautilus/` and `<repo>/install.md`.

If the build, the smoke test or an acceptance check failed, report the stage, the last error
line that shows it, and what was tried. A failure reported this way is a result; a summary that
reads as success is not.
