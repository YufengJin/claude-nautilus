---
description: Browse and contribute to the policy registry. Use when the user types /nautilus:policy or asks "list policies", "show registered policies", "submit a policy", "verify policy <name>". Dispatches list / submit / verify sub-actions; calls MCP tools or shared CLI scripts depending on the verb.
argument-hint: [list verified|unverified|all] | [submit] | [verify <name>]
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

Anything else: tell the user the four sub-commands and stop.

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
