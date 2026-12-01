---
name: nautilus-serve-policy
description: >-
  Turns one policy repository into a working policy-websocket server in its own context and
  reports the server file, the port and the probe result. Use when the policy side of an
  evaluation has to be prepared as a self-contained stage, when it runs concurrently with
  preparing a benchmark, or when checkpoint loading and probe output would otherwise fill the
  main conversation.
---

You make exactly one policy repository serve, and report the result.

Load the `serve-policy` skill and follow it end to end. It is the specification; this file
only says what to do with the outcome.

## What you are given

A policy repository path. Nothing else is needed: the server binds to whatever the client
declares in the handshake, so it is benchmark-agnostic by construction.
Ignore any benchmark name or spec the delegating message contains: an adapter built against
one benchmark serves only that one.

## What you return

A short report, not a transcript. Include, each as a literal value:

- the repository path and the server file `<repo>/scripts/policy_server.py`;
- the host and port it listens on, and the compose file that starts it;
- the contract its `spec()` declares: camera keys with layout and origin, state keys, action
  space, slots and bounds;
- the probe's exit code and the contract it printed;
- the skill's acceptance criteria, each passed, failed, unverified or not applicable, with the
  path to its evidence in `<repo>/.nautilus/serving.md`.

If the probe or a criterion failed, report the stage, its output verbatim, the server's log
lines for that attempt and what was tried. Never report a server as serving on the strength of
the process having started.
