# The two receipts

Read this at step 7. Both files go at the **repo root**, never under `docker/`, both in
English regardless of the conversation's language, and both are overwritten on every re-run —
they are snapshots of a build, not append-only logs.

They answer different questions for different readers, which is the whole reason there are
two of them. An earlier version wrote one kitchen-sink file and nobody could find anything in
it.

| File | Question | Reader |
|---|---|---|
| `history.md` | What did this run decide, and does it hold up? | someone auditing the packaging |
| `benchmark.md` | What is this benchmark and how do I run it? | someone choosing a task or writing an eval |

If installation commands end up in `history.md`, or classifier evidence in `benchmark.md`,
the split has been lost — reassign rather than merging them back.

## `history.md`

1. **Header** — benchmark name, repo commit (or `no .git` and the source-pin warning), the
   image tag, timestamp, and the plugin's own commit.
2. **Classification** — the main criterion with the file and line that decided it, the
   eight-row auxiliary table with per-row evidence, the total, the verdict, and any user
   override marked as such.
3. **Generated files** — one row per file with `created` / `edited` / `unchanged`, so a re-run
   is diffable. Include the two Dockerfile lines as `edited`.
4. **Spec** — the path, the validator's exit status, and the second task the cross-check used.
   If the validator emitted warnings, list them; they were accepted on purpose.
5. **Smoke** — a row per tier with the exit code, the verdict, and the last five lines of
   output in a fenced block. **A failed tier goes in.** Silent omission is worse than a
   visible failure, and a reader who cannot tell whether L3 ran cannot use the image.
6. **Residual risk** — three to six sentences: what works, what does not, what a re-user will
   hit first. Manual asset downloads, unpinned upstream dependencies and skipped tiers belong
   here.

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

## Rationalizations these two files attract

| Rationalization | Reality |
|---|---|
| "The smoke tests passed, so `history.md` adds nothing." | It is the only record of the classifier's evidence and of the spec cross-check. Skipping it makes the packaging unauditable regardless of the outcome. |
| "The README already covers this." | The README is upstream's document about the research. These are this build's documents, and they are regenerated when the build changes. |
| "Eighty tasks is too long a table." | The inventory is the benchmark. Group and paginate; never elide. |
| "`benchmark.md` is an IL concept." | Tasks, actions and a recommended flow exist for RL too. |
| "The user is reading this in Chinese, so I will write it in Chinese." | These files are consumed by CI, by other maintainers and by the next agent. English, always, whatever the conversation language. |
| "The run failed, so there is nothing to write down." | A failure is the most valuable thing to write down. Record which tier, with its output. |
