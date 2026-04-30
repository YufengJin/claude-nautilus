---
description: Browse and contribute to the benchmark registry. Use when the user types /nautilus:benchmark or asks "list benchmarks", "show verified benchmarks", "submit a benchmark", "verify benchmark <name>". Dispatches list / submit / verify sub-actions; calls MCP tools or shared CLI scripts depending on the verb.
argument-hint: [list verified|unverified|all] | [submit] | [verify <name>]
---

# /nautilus:benchmark — Benchmark Registry

The user has invoked `/nautilus:benchmark` with optional sub-command arguments. **Parse the arguments and route to one of the actions below.** Do not execute multiple actions in one invocation.

## Dispatch table

| User input | Route to |
|---|---|
| `/nautilus:benchmark` (no args) | **list verified** |
| `/nautilus:benchmark list` | **list verified** |
| `/nautilus:benchmark list verified` | **list verified** |
| `/nautilus:benchmark list unverified` | **list unverified** |
| `/nautilus:benchmark list all` | **list all** |
| `/nautilus:benchmark submit` | **submit** |
| `/nautilus:benchmark verify` (no name) | **verify** (prompt for which entry) |
| `/nautilus:benchmark verify <name>` | **verify** with that name |

Anything else: tell the user the four sub-commands and stop.

---

## Action: list

1. Call `mcp__plugin_nautilus_nautilus__list_benchmarks` with the appropriate `status` argument:
   - `list` / `list verified`: no args (defaults to `status="verified"`).
   - `list unverified`: `{status: "unverified"}`.
   - `list all`: `{status: null}`.
2. Print the returned `formatted_table` field **verbatim**. Do not paraphrase.

For a single benchmark by name: call `mcp__plugin_nautilus_nautilus__lookup_benchmark` with `{name}`.
For obs/action layout of a verified benchmark: call `mcp__plugin_nautilus_nautilus__get_benchmark_spec` with `{name}`.

---

## Action: submit

Collect the required fields via two `AskUserQuestion` calls (the tool caps at 4 questions per call), then invoke the shared CLI script.

### Questions, call 1 (4 free-text fields)

For each field, present 1–2 example options plus the auto-included "Other" choice (where the user types a custom value). Headers max 12 chars.

1. **Name** (header `Name`) — short canonical name (lowercase, hyphens or letters only). Becomes the registry key and conventionally the docker tag suffix `<user>/<name>:latest`.
2. **GitHub user** (header `GitHub user`) — the submitter's GitHub username. Stored as `user_id` so reviewers can ping the author.
3. **GitHub URL** (header `GitHub URL`) — full URL of the benchmark source repo.
4. **Docker image** (header `Image`) — image tag, conventionally `<user>/<name>:latest`. Must be docker-pullable when verify runs.

### Questions, call 2 (category + notes)

5. **Category** (header `Category`, single-select) — three options:
   - `il` — Imitation learning
   - `rl` — Reinforcement learning
   - `mixed` — Both pipelines supported
6. **Notes** (header `Notes`) — short free-text note (e.g. "IsaacGym Python 3.8, sibling mount"). Empty allowed; offer "(none)" as one option.

### After collecting answers

Run via Bash:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/registry/registry_submit.py" \
  --kind benchmark \
  --name "<a1>" \
  --user-id "<a2>" \
  --github "<a3>" \
  --image "<a4>" \
  --category "<a5>" \
  --notes "<a6>"
```

Print the script's stdout verbatim — it includes the `git checkout -b ... / git add / git commit / git push / gh pr create` block the user must run themselves. **Do NOT run any git commands yourself.**

---

## Action: verify

If the user did not supply a `<name>`, first call `mcp__plugin_nautilus_nautilus__list_benchmarks` with `{status: "unverified"}` and use `AskUserQuestion` to let the user pick one of the unverified entries. If there are zero unverified entries, tell the user and stop.

Then run via Bash:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/registry/registry_verify.py" \
  --kind benchmark \
  --name "<name>"
```

The script will run `docker image inspect` to fill `image_id` and `size`. If it fails (image not pulled locally), it prints a `docker pull` hint and exits non-zero — surface that error and tell the user to either `docker pull <tag>` first or re-run with `--no-docker --image-id ... --size ...`.

Print the script's stdout verbatim. **Do NOT run `git add`/`git commit` yourself** — print the suggested commands and let the user execute them.
