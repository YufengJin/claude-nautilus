---
description: "Browse, publish to, or verify the nautilus registry of verified benchmark images."
argument-hint: "list | submit <repo path> | verify <name>"
disable-model-invocation: true
---

# /nautilus:registry

Read the verb from `$ARGUMENTS`. With no verb, list. With anything unrecognised,
say what the three verbs are and stop — this command touches a shared index and an image
registry, so guessing at intent is worse than asking.

**list** — call the `nautilus` server's `list_benchmarks` tool and print the returned
`formatted_table` verbatim. It shows verified entries only; pass `status=null` as well when
the user wants the ones that have a source pin and a spec but no published image yet. Never
read `mcp/nautilus/data/benchmarks.yaml` to answer this; the file is the storage format, not
the interface. If the server is not connected, say so rather than falling back to the file.

The registry indexes benchmarks. There is no policy registry — `skills/serve-policy/references/registry-submit.md`
says what publishing a policy server means now.

**submit** and **verify** — these publish an image and edit shared data. Read
`skills/package-benchmark/references/registry.md`, under `${CLAUDE_PLUGIN_ROOT}`, before
doing anything, and do not run `lib/registry/registry_submit.py` or
`lib/registry/registry_verify.py` before reading it. Run `lib/ci/validate_registry.py`
afterwards: it fails on a claim the entry cannot honour, which is the whole point of the
review the submission is headed for.
