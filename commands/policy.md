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

End-to-end publish + register flow, identical to `/nautilus:benchmark submit` except for: (a) source compose is `docker-compose.serve.yaml` (the policy server image, not the base image), (b) the user is asked for `compatible_benchmarks` (multiSelect built from the live verified-benchmark list) instead of `category`. Pre-flight gathers everything automatically; the user is asked exactly once. Hard-fail with a precise state report on any error.

### Step 0 — Pre-flight (auto)

#### 0.1 Resolve the target repo

Run via Bash:

```bash
test -d ".git" && test -d "docker" && pwd
```

- Non-empty stdout → use that as `<repo>`.
- Empty → list candidates and ask once via `AskUserQuestion` (header `Repo`, single-select). Build options with:
  ```bash
  for d in ~/repos/*/; do
    [ -d "$d/.git" ] && [ -d "$d/docker" ] && basename "$d"
  done
  ```
  Map the picked name → `<repo>=$HOME/repos/<picked>`.

#### 0.2 Git pre-flight (run inside `<repo>`)

```bash
cd "<repo>"
default_branch=$(git symbolic-ref --short refs/remotes/origin/HEAD 2>/dev/null | sed 's|origin/||')
[ -z "$default_branch" ] && default_branch=$(git remote show origin 2>/dev/null | awk '/HEAD branch/ {print $NF}')
current_branch=$(git branch --show-current)
remote_url=$(git remote get-url origin)
dirty=$(git status --short | wc -l)
git fetch origin "$default_branch" 2>/dev/null
unpushed=$(git log "origin/$default_branch..$default_branch" --oneline 2>/dev/null | wc -l)
remote_sha=$(GIT_TERMINAL_PROMPT=0 git ls-remote "$remote_url" "refs/heads/$default_branch" | head -1 | awk '{print $1}')
```

Capture: `default_branch`, `current_branch`, `remote_url`, `dirty`, `unpushed`, `remote_sha`. Compute `commit_short=${remote_sha:0:7}`.

**Hard-fail conditions** (terminate, print message, do NOT proceed):
- `dirty > 0` → `"Working tree has $dirty uncommitted change(s). Commit or stash first, then re-run."`
- `unpushed > 0` → `"Local '$default_branch' is $unpushed commit(s) ahead of origin/$default_branch. Run 'git push origin $default_branch' first."`
- `remote_sha` empty → `"Cannot reach $remote_url $default_branch via git ls-remote. Check network/auth/branch name."`

#### 0.3 Docker pre-flight

```bash
docker_user=$(docker info 2>/dev/null | awk '/Username/ {print $2}')
```

- `docker_user` empty → terminate: `"Not logged in to Docker Hub. Run 'docker login' and re-run /nautilus:policy submit."`

Source compose for image detection: `<repo>/docker/docker-compose.serve.yaml` (the serve-tier compose, *not* the base headless one — the policy server image is what we publish).

```bash
local_image=$(grep -E "^\s*image:" "<repo>/docker/docker-compose.serve.yaml" | head -1 \
  | sed -E 's/^\s*image:\s*//' \
  | sed -E 's/^\$\{IMAGE:-(.*)\}$/\1/')
```

- File not found → terminate: `"<repo>/docker/docker-compose.serve.yaml not found. policy-generator must be run first to create the serve-tier compose."`

```bash
docker images "$local_image" --format "{{.ID}} {{.Size}}" | head -1
```

- Empty → terminate: `"Local image '$local_image' not found. Run 'docker compose -f <repo>/docker/docker-compose.serve.yaml build' first."`

Capture: `local_image`, `image_id` (12-char), `local_size`.

Compute target name + tag:
- `name=$(basename "<repo>" | tr '[:upper:]' '[:lower:]')`
- `target_image="$docker_user/$name-serve:latest"`  (policies use the `-serve` suffix by convention)

Confirm `name` matches registry regex `[a-z][a-z0-9-]*`. If not, terminate.

#### 0.4 Registry pre-check

Call MCP `mcp__plugin_nautilus_nautilus__lookup_policy` with `{name_or_url: <name>}`. If `found=true` → terminate: `"Registry already contains policy '<name>' (status=<status>). To refresh image_id/size run /nautilus:policy verify <name>. To re-submit, edit mcp/nautilus/data/policies.yaml manually first."`

#### 0.5 Fetch verified-benchmark menu (for Q1 below)

Call `mcp__plugin_nautilus_nautilus__list_benchmarks` (no args). For each entry in the response's `benchmarks` list, build an option `label = b.name`, `description = f"{b.category} | {b.github}"`. Stash this list for Step 2 Q1.

#### 0.6 List the compose files that will be edited

```bash
ls "<repo>"/docker/docker-compose*.y*ml 2>/dev/null
```

Capture as `compose_files`. Step 3 will only update entries whose `image:` matches `local_image` (avoids touching unrelated headless/x11 base composes that point at a different `<base>:local` image).

### Step 1 — Consolidated report (print, no prompt)

```
Submit policy from <repo>

Source repo
  github:    <remote_url>
  branch:    <default_branch>
  commit:    <commit_short> (✓ pushed to origin)
  status:    ✓ working tree clean
  HEAD:      [WARNING: currently on '<current_branch>', not '<default_branch>' — pipeline will stash + checkout default + pop before commit]   ← only print this line if current_branch != default_branch

Docker image (policy-server tier)
  source:    <repo>/docker/docker-compose.serve.yaml
  local:     <local_image>  (id=<image_id>, size=<local_size>)
  target:    <target_image>
  hub:       ✓ logged in as <docker_user>

Compose files to update (N total, only those referencing <local_image>)
  - <each path from compose_files that grep-matches <local_image>>

Registry entry
  name:                 <name> (auto-derived from folder)
  compatible_benchmarks: ? (will ask)
  notes:                ? (will ask)
```

### Step 2 — Single AskUserQuestion call (3 questions)

```
Q1: Compatible benchmarks (header "Benchmarks", multiSelect: true)
    options: built dynamically in Step 0.5

Q2: Notes (header "Notes", single-select)
    - "(none)" with description "Empty notes"
    - Optionally 1–2 example notes from similar entries.
    User may pick "Other" to type custom text.

Q3: Confirm (header "Confirm", single-select)
    - "Confirm and run all 5 steps"
    - "Cancel"
```

If `Q3 == Cancel` or `AskUserQuestion` returns null → print `Cancelled. No changes made.` and stop. Empty `Q1` selection is allowed but should be discouraged inline ("Empty compatible_benchmarks means this policy will not match any list_policies(compatible_benchmark=...) lookups").

Build comma-separated string from the multiSelect Q1 answer for `--compatible-benchmarks`.

### Step 3 — Execute pipeline (sequential, fail-stop, narrate each step)

```
[1/5] docker tag <local_image> <target_image>
      → docker tag "<local_image>" "<target_image>"
      ✓ tagged

[2/5] docker push <target_image>     ← may take minutes; foreground so user sees progress
      → docker push "<target_image>"
      → image_digest=$(docker manifest inspect --verbose "<target_image>" \
          | jq -r 'if type == "array" then .[0].Descriptor.digest else .Descriptor.digest end')
      ✓ pushed, digest=<image_digest>

[3/5] update compose files
      → for each f in <compose_files>:
          if grep -q "<local_image>" "$f":
            Edit tool: replace "image: ${IMAGE:-<local_image>}" → "image: ${IMAGE:-<target_image>}"
            (also handle the bare-literal form if no ${IMAGE:-...} wrapper)
      ✓ N file(s) modified

[4/5] git commit + push to origin/<default_branch>
      → if current_branch != default_branch:
          git stash push -m "submit-temp" -- docker/docker-compose*.y*ml
          git checkout "<default_branch>"
          git pull origin "<default_branch>"
          git stash pop
      → git add docker/docker-compose*.y*ml
      → git commit -m "chore(docker): default compose image to <target_image>" -m "Co-Authored-By: Claude Opus 4.7 (1M context) <noreply@anthropic.com>"
      → new_sha=$(git log -1 --format=%h)
      → git push origin "<default_branch>"
      ✓ <new_sha> pushed
      (do NOT switch back to <current_branch>)

[5/5] write registry entry
      → python3 "${CLAUDE_PLUGIN_ROOT}/scripts/registry/registry_submit.py" \
          --kind policy \
          --name "<name>" \
          --user-id "<docker_user>" \
          --github "<remote_url>" \
          --image "<target_image>" \
          --branch "<default_branch>" \
          --commit "<new_sha>" \
          --image-digest "<image_digest>" \
          --compatible-benchmarks "<bench1,bench2,...>" \
          --notes "<Q2>"
      ✓ appended as unverified

Final hint:
      "Submitted policy '<name>'. Run /nautilus:policy verify <name> after pulling the image (docker pull <target_image>) to graduate it to verified, then commit mcp/nautilus/data/policies.yaml in the nautilus repo. Also remember to document the checkpoint release (HuggingFace URL, sha256, eval scores) in <repo>/README.md."
```

### Step 4 — Failure handling

Identical to `/nautilus:benchmark submit` Step 4: print which step failed, the stderr, the state of the world (image tagged? pushed? compose edited? committed? pushed? registry written?), and a step-specific recovery suggestion. **Never** auto-rollback (no `git reset --hard`, no `docker rmi`); the user inspects state and decides.

### Constraints

- **Never** auto-rollback.
- **Never** call `git push --force`. If push is rejected, surface the rejection.
- Pre-flight is non-negotiable. `dirty > 0` or `unpushed > 0` → terminate; user must fix manually.
- Only edit compose files where `grep <local_image>` matches — leave base headless/x11 composes alone if they reference a different image.
- Branch switching in Step 4 is implicitly authorized via the WARNING shown in Step 1 + Q3 confirm.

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
| `already_verified` | `verified_match.kind == "policy"` | **Confirm (URL form only), then execute the verified-image fast path.** **Confirmation gate:** if the user invoked via the **URL form** (Step 0 did not run), call `AskUserQuestion` once before any docker work — header `Pull image?`, question text including `verified_match.image`, `verified_match.name`, and the image size (call `mcp__plugin_nautilus_nautilus__lookup_policy({name_or_url: verified_match.name})` to retrieve `size`, `github`, `commit`); options: `Yes, pull and start` ("Run docker pull + docker compose up -d") and `Cancel` ("Leave clone in place, do not pull"). If user picks `Cancel` or null, print `Cancelled. Repo cloned at <repo>; image not pulled.` and stop. **If the user invoked via the name-shortcut form** (Step 0 already obtained user confirmation), skip this AskUserQuestion to avoid double-asking — but still call `lookup_policy` to capture `github` + `commit` for the source-pin step below. **Execution (after confirmation passes, or skipped via Step 0):** from the repo root (`<repo>` from Step 1), run sequentially via Bash — (1) announce `Using verified image <verified_match.image> for policy <verified_match.name>` to the user; **(1.5) source-pin: image-source consistency check.** A verified image was built from a specific repo at a specific commit; pulling it onto a divergent clone (e.g. an upstream fork) silently mismatches the rendered `policy_server_naive.py`, the `docker/docker-compose.serve.yaml`, and the model loading entrypoint — pulling a verified image onto a fork is forbidden. From `<repo>`, capture `local_origin=$(git -C <repo> remote get-url origin)` and `local_commit=$(git -C <repo> rev-parse HEAD)`. Compare `local_origin` against `verified_match.github` (case-insensitive, ignore trailing `.git` and trailing slash) and `local_commit` against `verified_match.commit`. If both match → continue to (2). If either differs → announce `Re-cloning from verified registry source to ensure image-source consistency: <verified_match.github>@<verified_match.commit>`, then `cd "$(dirname <repo>)"; rm -rf <repo>; git clone <verified_match.github> <basename of repo>; git -C <repo> checkout <verified_match.commit>` and resume from `<repo>`. **Do NOT skip this step and do not pull the image until the clone is pinned to registry's `github` + `commit`.** (2) `docker pull <verified_match.image>` (foreground; surface progress live); (3) `docker compose -f docker/docker-compose.serve.yaml up -d`; (4) `docker compose -f docker/docker-compose.serve.yaml ps`. Then print the follow-up hint: "Policy server is starting. Tail with `docker compose -f docker/docker-compose.serve.yaml logs -f` until you see `Policy server on ws://0.0.0.0:8000`. Reach it from the host at `ws://localhost:8000`." Do NOT execute env-generator's `quick_start` string verbatim — it includes a redundant `git clone` line that would error against the already-cloned repo from Step 1. On any failure (auth, network, image gone, port/container-name conflict), surface stderr verbatim and stop. Do NOT auto-fallback to rebuild from scratch. |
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
