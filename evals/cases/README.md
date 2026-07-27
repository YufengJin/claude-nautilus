# Skill evaluation cases — parked, and why

This directory is for cases consumed by `claude plugin eval`, which scores a set of prompts
against the plugin *and* against a no-plugin baseline arm, then reports the delta. It is
empty because that subcommand is not available here:

```
$ claude plugin eval ./plugins/nautilus
`plugin eval` is currently in early access
```

Writing cases against a format we cannot execute would produce a directory that looks like
coverage and is not. When it opens up, the layout it wants is `evals/**/case.yaml`, or
`evals/**/prompt.md` plus `graders/*.md` — not the per-skill file this README used to
describe.

## What covers this ground today

[`../routing/`](../routing/) — a harness we own, executable now. Two tables over five
fixtures:

**plain** — deictic prompts ("fine-tune this policy on my dataset") that name no paths, so a
row passes only if the model inspected the disk before routing.

**boundary** — prompts phrased *on* the border between two skills, using the vocabulary of
the neighbour that must not win. This is the negative coverage. A description that has
quietly grown into its neighbour's territory still passes the plain table, because its own
row keeps firing; it shows up only here, as `MISROUTED` to a named skill, and the fix is that
skill's description rather than the prompt.

```bash
evals/routing/run.sh 2                    # both tables, 2 trials per row
TABLE=boundary evals/routing/run.sh 1     # boundary only
evals/routing/run.sh 2 noplugin NONE      # the no-plugin control
```

Last run green on `claude-haiku-4-5`: 5/5 plain, 5/5 boundary.

## The gap that keeps this directory alive

`routing/` scores *which skill fired*, never *what it then did*. The behavioural assertions
belong here:

```yaml
behavioural:
  - prompt: "Dockerize this repo."
    expect:
      - Runs the container smoke test before reporting success.
      - Reports the failing command verbatim on a build failure, and does not claim a pass.
```

Keep such assertions observable. "Handles CUDA correctly" is not checkable; "runs the smoke
test before reporting success" is.

The other missing piece is `plugin eval`'s baseline arm, which scores the same prompt with
and without the plugin. `routing/`'s `NONE` control shows what the bare model does, but only
in terms of which skill fired — it says nothing about whether the answer was better.
