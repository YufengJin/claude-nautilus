---
description: "Browse, publish to, or verify the nautilus registry of verified benchmark images."
argument-hint: "list | spec <name> | submit <repo path> | verify <name>"
disable-model-invocation: true
---

# /nautilus:registry

Read the verb or verbs from `$ARGUMENTS`. With no verb, list. With a request that is none of
the four verbs, however worded, say what they are and stop — this command touches a shared
index and an image registry, so guessing at intent is worse than asking.

**list** — call the `nautilus` server's `list_benchmarks` tool and print the returned
`formatted_table` verbatim. It shows verified entries only; pass `status=null` instead when
the user also wants the ones that have a source pin but no verified image yet.

**spec** — call `get_benchmark_spec` with the name and print the returned `spec`, or its
`reason`, as one JSON block that parses to exactly that object, every list element included.

Never read `mcp/nautilus/data/` or `mcp/nautilus/specs/` to answer either; the files are the
storage format, not the interface. If the server is not connected, say so instead.

The registry indexes benchmarks. There is no policy registry — `skills/serve-policy/references/registry-submit.md`
says what publishing a policy server means.

**submit** and **verify** — these publish an image and edit shared data. Read
`skills/package-benchmark/references/registry.md`, under `${CLAUDE_PLUGIN_ROOT}`, before
doing anything, and do not run `lib/registry/registry_submit.py` or
`lib/registry/registry_verify.py` before reading it. Neither verb is done until
`lib/ci/validate_registry.py` exits 0.
