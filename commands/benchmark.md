---
description: Browse, contribute to, or reproduce from the benchmark registry. Use when the user types /nautilus:benchmark or asks "list benchmarks", "show verified benchmarks", "submit a benchmark", "verify benchmark <name>", "reproduce <name>", or passes a GitHub URL to reproduce a benchmark from source. Dispatches list / submit / verify / reproduce sub-actions; calls MCP tools, shared CLI scripts, or env-generator + benchmark-generator depending on the verb.
argument-hint: [list verified|unverified|all] | [submit] | [verify <name>] | <name> | <url>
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
| `/nautilus:benchmark <url>` (arg starts with `http://`, `https://`, `git@`, or `github.com/`) | **reproduce** (URL form) |
| `/nautilus:benchmark <name>` (arg is a single bare token, not a URL, not a recognized verb) | **reproduce** (name shortcut — resolves to the registered URL via `lookup_benchmark`) |

Anything else: tell the user the six sub-commands and stop.

---

## Action: list

1. Call `mcp__plugin_nautilus_nautilus__list_benchmarks` with the appropriate `status` argument:
   - `list` / `list verified`: no args (defaults to `status="verified"`).
   - `list unverified`: `{status: "unverified"}`.
   - `list all`: `{status: null}`.
2. Print the returned `formatted_table` field **verbatim**. Do not paraphrase.

For a single benchmark by name or github URL (fork-tolerant fuzzy match): call `mcp__plugin_nautilus_nautilus__lookup_benchmark` with `{name_or_url}`.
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

---

## Action: reproduce

Triggered when the argument is either a **URL** (starts with `http://`, `https://`, `git@`, or `github.com/`) or a **bare name** that is not a recognized verb. Runs the full reproduce pipeline by dispatching `env-generator` (which short-circuits on a verified-registry hit) and routes to `benchmark-generator` only when the repo is a fresh, benchmark-classified rebuild.

### Step 0 — Resolve name to URL + confirm with user (name-shortcut form only)

If the argument does NOT start with `http://`, `https://`, `git@`, or `github.com/`, treat it as a registry name:

1. Call `mcp__plugin_nautilus_nautilus__lookup_benchmark({name_or_url: <arg>})`.
2. If `found=false`, print: "No benchmark named `<arg>` in the registry. Run `/nautilus:benchmark list` to see available entries, or pass a full GitHub URL to reproduce a new benchmark from source." Stop. Do not dispatch any subagent.
3. If `found=true`, **confirm with the user via `AskUserQuestion`** before doing anything else. Use a single multi-choice question:
   - Header: `Confirm benchmark` (≤12 chars)
   - Question text must include the matched entry's `name`, `github`, `image`, and `size` so the user can sanity-check this is the entry they meant.
   - Options:
     - `Yes, reproduce` — description: "Clone repo, pull image, bring up container"
     - `Cancel` — description: "Stop without doing anything"
4. If the user picks `Yes, reproduce`, set `url = response.benchmark.github` and proceed to Step 1. **Remember that the user has confirmed at Step 0** — Step 3 row 1 must skip its own confirmation gate to avoid double-asking.
5. If the user picks `Cancel` or `AskUserQuestion` returns null, print `Cancelled. No changes made.` and stop.

If the argument IS a URL, skip Step 0 entirely. The URL-form confirmation lives in Step 3 row 1 instead.

### Step 1 — Resolve the repo path

1. Derive the repo name: take the URL basename, strip a trailing `.git`. Example: `https://github.com/Lifelong-Robot-Learning/LIBERO.git` → `LIBERO`.
2. If `./<name>/.git/` already exists locally, treat as already-cloned and use the absolute path of `./<name>/` as `repo_path`. Do NOT re-clone.
3. Otherwise run `git clone <url> <name>` from the current working directory.
4. If `git clone` exits non-zero (network, auth, 404, etc.), surface stderr verbatim and stop. Do not dispatch any subagent.

### Step 2 — Dispatch env-generator

Dispatch the `env-generator` subagent with `repo_path=<absolute path from Step 1>`.

`env-generator` runs its own Step 0 — Registry pre-flight (`lookup_benchmark` + `lookup_policy` against the repo's git origin URL and dir name). If it finds a verified match, it asks the user via `AskUserQuestion` whether to (a) use the verified image or (b) rebuild from scratch. It then either short-circuits with `classification = "already_verified"` + a `quick_start` bash snippet, or runs the full 9-step pipeline and returns one of `{benchmark, policy, robot, plain}`.

You **do not** repeat this lookup yourself — env-generator owns the short-circuit.

### Step 3 — Route on env-generator's output

User intent for this slash command is **benchmark**. Match against env-generator's classification:

| `classification` | Additional condition | Action |
|---|---|---|
| `already_verified` | `verified_match.kind == "benchmark"` | **Confirm (URL form only), then execute the verified-image fast path.** **Confirmation gate:** if the user invoked via the **URL form** (Step 0 did not run), call `AskUserQuestion` once before any docker work — header `Pull image?`, question text including `verified_match.image`, `verified_match.name`, and the image size (call `mcp__plugin_nautilus_nautilus__lookup_benchmark({name_or_url: verified_match.name})` to retrieve `size`); options: `Yes, pull and start` ("Run docker pull + docker compose up -d") and `Cancel` ("Leave clone in place, do not pull"). If user picks `Cancel` or null, print `Cancelled. Repo cloned at <repo>; image not pulled.` and stop. **If the user invoked via the name-shortcut form** (Step 0 already obtained user confirmation), skip this AskUserQuestion to avoid double-asking. **Execution (after confirmation passes, or skipped via Step 0):** from the repo root (`<repo>` from Step 1), run sequentially via Bash — (1) announce `Using verified image <verified_match.image> for benchmark <verified_match.name>` to the user; (2) `docker pull <verified_match.image>` (foreground; surface progress live); (3) `docker compose -f docker/docker-compose.headless.yaml up -d`; (4) `docker compose -f docker/docker-compose.headless.yaml ps`. Then print the follow-up hint: "Container is up. Tail logs with `docker compose -f docker/docker-compose.headless.yaml logs -f`. Enter it with `docker compose -f docker/docker-compose.headless.yaml exec <service> bash` (service name visible above)." Do NOT execute env-generator's `quick_start` string verbatim — it includes a redundant `git clone` line that would error against the already-cloned repo from Step 1. On any failure (auth, network, image gone, port/container-name conflict), surface stderr verbatim and stop. Do NOT auto-fallback to rebuild from scratch. |
| `already_verified` | `verified_match.kind == "policy"` | Warn: "This URL matches a verified **policy** entry (`<name>`), not a benchmark. Run `/nautilus:policy <url>` instead." Stop. |
| `benchmark` | — | Dispatch `benchmark-generator` with `repo_path=<abs>`, `base_classification="benchmark"`, plus `quirks_resolved` and `is_isaacgym` lifted from env-generator's output JSON (so the subagent doesn't re-probe the env layer). Print its returned JSON report. Then suggest `/nautilus:benchmark submit` if the user wants to publish the entry. |
| `policy` | — | Warn: "env-generator classified this repo as a **policy**, not a benchmark. Run `/nautilus:policy <url>` instead. Base `docker/` has been generated; you can keep it or delete `<repo>/docker/` to start over." Stop. Do NOT dispatch benchmark-generator. |
| `robot` | — | Warn: "env-generator classified this repo as a **robot integration**. Try `/nautilus:robot` (currently a stub — hardware passthrough is manual)." Stop. |
| `plain` | — | Print: "env-generator could not classify this repo as a benchmark. Base `docker/` has been generated; see `<repo>/install.md` and `<repo>/history.md` for what works." Stop. |

If env-generator returned a non-empty `errors[]`, surface it verbatim before the routing decision and let the user decide whether to retry.

### Constraints

- **Do NOT bypass env-generator** — even if you think you can pre-check the URL with `lookup_benchmark`, env-generator's Step 0 is the single source of truth for the verified-vs-rebuild decision (it owns the `AskUserQuestion`).
- **Do NOT dispatch `benchmark-generator` on a `policy` / `robot` / `plain` classification.** The downstream subagents would fail their own Step 0 prerequisite checks anyway, but the slash command should produce a clean human-readable message before that happens.
- **Do NOT re-clone if `./<name>/.git/` already exists.** Reuse the existing checkout — the user may have local changes.
