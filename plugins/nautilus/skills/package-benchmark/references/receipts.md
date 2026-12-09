# The two receipts

Read this at step 7. Both files go at the **repo root**, never under `docker/`, both in
English regardless of the conversation's language (CI, other maintainers and the next agent
read them), and both are overwritten on every re-run — they are snapshots of a build, not
append-only logs.

| File | Question | Reader |
|---|---|---|
| `history.md` | What did this run decide, and does it hold up? | someone auditing the packaging |
| `benchmark.md` | What is this benchmark and how do I run it? | someone choosing a task or writing an eval |

Installation commands never go in `history.md`, nor classifier evidence in `benchmark.md`.
Both files are written whether or not the run passed.

## `history.md`

1. **Header** — benchmark name, repo commit, the source-pin outcome, the
   image tag, timestamp, the plugin's own commit, and the context that ran the
   stage (`subagent` or `main`).
2. **Classification** — the main criterion with the file and line that decided it, the
   eight-row auxiliary table with per-row evidence, the total, the verdict, and any user
   override marked as such.
3. **Generated files** — one row per file with `created` / `edited` / `unchanged`, so a re-run
   is diffable. Include the Dockerfile lines as `edited`.
4. **Spec** — the path, the validator's exit status and `cross-task check:` line, and any
   validator warnings, which were accepted on purpose. Then every acceptance check, in the
   skill and its references, with its result and evidence.
5. **Smoke** — a row per tier (L3_RL: per algorithm) with the exit code, the verdict, and the
   last five lines of output in a fenced block. **A failed tier goes in**, with what was
   tried, and so does one that did not run.
6. **Residual risk** — three to six sentences: what works and what does not. Manual asset
   downloads, unpinned upstream dependencies and skipped tiers belong here.

## `benchmark.md`

1. **About** — two to four sentences on what the benchmark measures and who uses it, with the
   upstream paper or project page.
2. **At a glance** — simulator and version, category, licence, control rate, number of tasks.
3. **Task inventory** — every task identifier usable with the eval script, with a
   one-line description and a group where the benchmark has groups. Enumerate it at
   generation time from the package rather than transcribing the README, and give the command
   that reproduces the list. **Do not truncate.** The task list is the defining feature of a
   benchmark; above roughly fifty entries, group them into subsections and show every entry
   under its group, but never write "and others".
4. **Observations and actions** — the human-readable form of the spec: each camera with its
   resolution, colour and origin; the state layout; the action space, dimension, units and
   bounds; the gripper convention. Regenerate this section from
   `.nautilus/benchmark-spec.json` so the two cannot disagree.
5. **Reward** — dense, sparse, success-only or none, and what a success means.
6. **How to run it** — the copy-pasteable sequence: bring the container up, start a policy
   server, run the eval, where the results land. For RL, the training command instead.
7. **Known limitations** — anything a re-user must know that is not visible in the
   Dockerfile: manual dataset downloads, non-standard mounts, upstream version pins.

`benchmark.md` is written for RL benchmarks too. Every benchmark has tasks, an action space
and a recommended flow; only the worked example in section 6 differs.
