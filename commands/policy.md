---
description: Browse, contribute to, or reproduce from the policy registry. Use when the user types /nautilus:policy or asks "list policies", "show registered policies", "submit a policy", "verify policy <name>", "reproduce <name>", or passes a GitHub URL to reproduce a policy from source. Dispatches list / submit / verify / reproduce sub-actions; calls MCP tools, shared CLI scripts, or env-generator + policy-generator depending on the verb.
argument-hint: [list verified|unverified|all] | [submit] | [verify <name>] | <name> | <url>
---

# /nautilus:policy — Policy Registry

The user has invoked `/nautilus:policy` with optional sub-command arguments. **Parse the arguments and route to one of the actions below.** Do not execute multiple actions in one invocation.

## Dispatch table

| User input | Route to |
|---|---|
| `/nautilus:policy` (no args) | **list verified** |
| `/nautilus:policy list` | **list verified** |
| `/nautilus:policy list verified` | **list verified** |
| `/nautilus:policy list unverified` | **list unverified** |
| `/nautilus:policy list all` | **list all** |
| `/nautilus:policy submit` | **submit** |
| `/nautilus:policy verify` (no name) | **verify** (prompt for which entry) |
| `/nautilus:policy verify <name>` | **verify** with that name |
| `/nautilus:policy <url>` (arg starts with `http://`, `https://`, `git@`, or `github.com/`) | **reproduce** (URL form) |
| `/nautilus:policy <name>` (arg is a single bare token, not a URL, not a recognized verb) | **reproduce** (name shortcut — resolves to the registered URL via `lookup_policy`) |

Anything else: tell the user the six sub-commands and stop.

---

## Action: list

1. Call `mcp__plugin_nautilus_nautilus__list_policies` with the appropriate `status` argument:
   - `list` / `list verified`: no args (defaults to `status="verified"`).
   - `list unverified`: `{status: "unverified"}`.
   - `list all`: `{status: null}`.
2. Print the returned `formatted_table` field **verbatim**. Do not paraphrase.

For a single policy by name or github URL: call `mcp__plugin_nautilus_nautilus__lookup_policy` with `{name_or_url}`.
For policy spec details: call `mcp__plugin_nautilus_nautilus__get_policy_spec` with `{name}`.
To filter by which benchmark a policy can talk to: call `list_policies` with `{compatible_benchmark: "<name>"}`.

---

## Action: submit

The `compatible_benchmarks` field needs to be populated from the live verified benchmark list, so the order matters: **fetch verified benchmarks first**, then run two `AskUserQuestion` calls.

### Step 1 — fetch the verified-benchmark menu

Call `mcp__plugin_nautilus_nautilus__list_benchmarks` (no args). For each entry in the response's `benchmarks` list, build an option for question Q5 (below) with `label = b.name` and `description = f"{b.category} | {b.github}"`.

### Questions, call 1 (4 free-text fields)

For each field, present 1–2 example options plus the auto-included "Other" choice (where the user types a custom value). Headers max 12 chars.

1. **Name** (header `Name`) — short canonical name (lowercase, hyphens or letters only). Conventionally the docker tag suffix is `<user>/<name>-serve:latest`.
2. **GitHub user** (header `GitHub user`) — the submitter's GitHub username. Stored as `user_id`.
3. **GitHub URL** (header `GitHub URL`) — full URL of the policy source repo.
4. **Docker image** (header `Image`) — image tag, conventionally `<user>/<name>-serve:latest`.

### Questions, call 2 (compatible_benchmarks + notes)

5. **Compatible benchmarks** (header `Benchmarks`, **multiSelect: true**) — options built dynamically in Step 1. The user should select every benchmark this policy is intended to work against. Empty selection is allowed but discouraged.
6. **Notes** (header `Notes`) — short free-text note. Empty allowed; offer "(none)" as one option.

### After collecting answers

Build a comma-separated string from the multiSelect Q5 answer and run via Bash:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/registry/registry_submit.py" \
  --kind policy \
  --name "<a1>" \
  --user-id "<a2>" \
  --github "<a3>" \
  --image "<a4>" \
  --compatible-benchmarks "<bench1,bench2,...>" \
  --notes "<a6>"
```

Print the script's stdout verbatim — it includes a `[reminder]` block telling the policy author to document checkpoint releases (HuggingFace URL, sha256, eval scores) in their repo README. The user must commit/push/open-PR themselves; **do NOT run any git commands yourself.**

---

## Action: verify

If the user did not supply a `<name>`, first call `mcp__plugin_nautilus_nautilus__list_policies` with `{status: "unverified"}` and use `AskUserQuestion` to let the user pick one. If there are zero unverified entries, tell the user and stop.

Then run via Bash:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/registry/registry_verify.py" \
  --kind policy \
  --name "<name>"
```

The script will run `docker image inspect` to fill `image_id` and `size`. If it fails, surface the error and tell the user to either `docker pull <tag>` first or re-run with `--no-docker --image-id ... --size ...`.

Print the script's stdout verbatim. The output ends with a `[checklist]` block reminding the maintainer to confirm the repo README documents the checkpoint release. **Do NOT run `git add`/`git commit` yourself** — print the suggested commands and stop.

---

## Action: reproduce

Triggered when the argument is either a **URL** (starts with `http://`, `https://`, `git@`, or `github.com/`) or a **bare name** that is not a recognized verb. Runs the full reproduce pipeline by dispatching `env-generator` (which short-circuits on a verified-registry hit) and routes to `policy-generator` only when the repo is a fresh, policy-classified rebuild.

### Step 0 — Resolve name to URL + confirm with user (name-shortcut form only)

If the argument does NOT start with `http://`, `https://`, `git@`, or `github.com/`, treat it as a registry name:

1. Call `mcp__plugin_nautilus_nautilus__lookup_policy({name_or_url: <arg>})`.
2. If `found=false`, print: "No policy named `<arg>` in the registry. Run `/nautilus:policy list` to see available entries, or pass a full GitHub URL to reproduce a new policy from source." Stop. Do not dispatch any subagent.
3. If `found=true`, **confirm with the user via `AskUserQuestion`** before doing anything else. Use a single multi-choice question:
   - Header: `Confirm policy` (≤12 chars)
   - Question text must include the matched entry's `name`, `github`, `image`, and `size` so the user can sanity-check this is the entry they meant.
   - Options:
     - `Yes, reproduce` — description: "Clone repo, pull image, bring up policy server"
     - `Cancel` — description: "Stop without doing anything"
4. If the user picks `Yes, reproduce`, set `url = response.policy.github` and proceed to Step 1. **Remember that the user has confirmed at Step 0** — Step 3 row 1 must skip its own confirmation gate to avoid double-asking.
5. If the user picks `Cancel` or `AskUserQuestion` returns null, print `Cancelled. No changes made.` and stop.

If the argument IS a URL, skip Step 0 entirely. The URL-form confirmation lives in Step 3 row 1 instead.

### Step 1 — Resolve the repo path

1. Derive the repo name: take the URL basename, strip a trailing `.git`. Example: `https://github.com/openvla/openvla.git` → `openvla`.
2. If `./<name>/.git/` already exists locally, treat as already-cloned and use the absolute path of `./<name>/` as `repo_path`. Do NOT re-clone.
3. Otherwise run `git clone <url> <name>` from the current working directory.
4. If `git clone` exits non-zero (network, auth, 404, etc.), surface stderr verbatim and stop. Do not dispatch any subagent.

### Step 2 — Dispatch env-generator

Dispatch the `env-generator` subagent with `repo_path=<absolute path from Step 1>`.

`env-generator` runs its own Step 0 — Registry pre-flight (`lookup_benchmark` + `lookup_policy` against the repo's git origin URL and dir name). If it finds a verified match, it asks the user via `AskUserQuestion` whether to (a) use the verified image or (b) rebuild from scratch. It then either short-circuits with `classification = "already_verified"` + a `quick_start` bash snippet, or runs the full 9-step pipeline and returns one of `{benchmark, policy, robot, plain}`.

You **do not** repeat this lookup yourself — env-generator owns the short-circuit.

### Step 3 — Route on env-generator's output

User intent for this slash command is **policy**. Match against env-generator's classification:

| `classification` | Additional condition | Action |
|---|---|---|
| `already_verified` | `verified_match.kind == "policy"` | **Confirm (URL form only), then execute the verified-image fast path.** **Confirmation gate:** if the user invoked via the **URL form** (Step 0 did not run), call `AskUserQuestion` once before any docker work — header `Pull image?`, question text including `verified_match.image`, `verified_match.name`, and the image size (call `mcp__plugin_nautilus_nautilus__lookup_policy({name_or_url: verified_match.name})` to retrieve `size`); options: `Yes, pull and start` ("Run docker pull + docker compose up -d") and `Cancel` ("Leave clone in place, do not pull"). If user picks `Cancel` or null, print `Cancelled. Repo cloned at <repo>; image not pulled.` and stop. **If the user invoked via the name-shortcut form** (Step 0 already obtained user confirmation), skip this AskUserQuestion to avoid double-asking. **Execution (after confirmation passes, or skipped via Step 0):** from the repo root (`<repo>` from Step 1), run sequentially via Bash — (1) announce `Using verified image <verified_match.image> for policy <verified_match.name>` to the user; (2) `docker pull <verified_match.image>` (foreground; surface progress live); (3) `docker compose -f docker/docker-compose.serve.yaml up -d`; (4) `docker compose -f docker/docker-compose.serve.yaml ps`. Then print the follow-up hint: "Policy server is starting. Tail with `docker compose -f docker/docker-compose.serve.yaml logs -f` until you see `Policy server on ws://0.0.0.0:8000`. Reach it from the host at `ws://localhost:8000`." Do NOT execute env-generator's `quick_start` string verbatim — it includes a redundant `git clone` line that would error against the already-cloned repo from Step 1. On any failure (auth, network, image gone, port/container-name conflict), surface stderr verbatim and stop. Do NOT auto-fallback to rebuild from scratch. |
| `already_verified` | `verified_match.kind == "benchmark"` | Warn: "This URL matches a verified **benchmark** entry (`<name>`), not a policy. Run `/nautilus:benchmark <url>` instead." Stop. |
| `policy` | — | Dispatch `policy-generator` with `repo_path=<abs>`, `base_classification="policy"`. Print its returned JSON report. Then suggest `/nautilus:policy submit` if the user wants to publish the entry. |
| `benchmark` | — | Warn: "env-generator classified this repo as a **benchmark**, not a policy. Run `/nautilus:benchmark <url>` instead. Base `docker/` has been generated; you can keep it or delete `<repo>/docker/` to start over." Stop. Do NOT dispatch policy-generator. |
| `robot` | — | Warn: "env-generator classified this repo as a **robot integration**. Try `/nautilus:robot` (currently a stub — hardware passthrough is manual)." Stop. |
| `plain` | — | Print: "env-generator could not classify this repo as a policy. Base `docker/` has been generated; see `<repo>/install.md` and `<repo>/history.md` for what works." Stop. |

If env-generator returned a non-empty `errors[]`, surface it verbatim before the routing decision and let the user decide whether to retry.

### Constraints

- **Do NOT bypass env-generator** — even if you think you can pre-check the URL with `lookup_policy`, env-generator's Step 0 is the single source of truth for the verified-vs-rebuild decision (it owns the `AskUserQuestion`).
- **Do NOT dispatch `policy-generator` on a `benchmark` / `robot` / `plain` classification.** The downstream subagents would fail their own Step 0 prerequisite checks anyway (policy-generator specifically `grep -q '^policy$' docker/.classification`), but the slash command should produce a clean human-readable message before that happens.
- **Do NOT re-clone if `./<name>/.git/` already exists.** Reuse the existing checkout — the user may have local changes.
