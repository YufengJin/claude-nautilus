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

End-to-end publish + register flow. **Pre-flight gathers everything automatically; the user is asked exactly once** (category + notes + final confirm). On confirm, the pipeline tags + pushes the docker image, edits the compose files in the source repo, commits + pushes to the repo's default branch, and appends the registry entry. Hard-fail with a precise state report on any error.

### Step 0 — Pre-flight (auto, no prompts unless cwd ambiguous)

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

# P0-3 fix: GitHub username (for registry user_id field, reviewer ping) is
# DIFFERENT from Docker Hub username (for image tag). Parse from remote URL
# rather than conflating with $docker_user.
github_user=$(echo "$remote_url" \
  | sed -E -e 's|^git@github\.com:||' -e 's|^https?://github\.com/||' -e 's|/.*$||' -e 's|\.git$||')
```

Capture: `default_branch`, `current_branch`, `remote_url`, `dirty`, `unpushed`, `remote_sha`, `github_user`. Compute `commit_short=${remote_sha:0:7}`.

**Hard-fail conditions** (terminate, print message, do NOT proceed to Step 1):
- `dirty > 0` → `"Working tree has $dirty uncommitted change(s). Commit or stash first, then re-run."`
- `unpushed > 0` → `"Local '$default_branch' is $unpushed commit(s) ahead of origin/$default_branch. Run 'git push origin $default_branch' first."`
- `remote_sha` empty → `"Cannot reach $remote_url $default_branch via git ls-remote. Check network/auth/branch name."`

#### 0.3 Docker pre-flight

```bash
docker_user=$(docker info 2>/dev/null | awk '/Username/ {print $2}')
```

- `docker_user` empty → terminate: `"Not logged in to Docker Hub. Run 'docker login' and re-run /nautilus:benchmark submit."`

Source compose for image detection: `<repo>/docker/docker-compose.headless.yaml`. Extract the default image ref:

```bash
local_image=$(grep -E "^\s*image:" "<repo>/docker/docker-compose.headless.yaml" | head -1 \
  | sed -E 's/^\s*image:\s*//' \
  | sed -E 's/^\$\{IMAGE:-(.*)\}$/\1/')
```

(The two `sed` strip the YAML key prefix, then unwrap a `${IMAGE:-...}` default if present. If the literal does not match the `${IMAGE:-...}` pattern, the value is taken as-is.)

```bash
docker images "$local_image" --format "{{.ID}} {{.Size}}" | head -1
```

- Empty → terminate: `"Local image '$local_image' not found. Run 'docker compose -f <repo>/docker/docker-compose.headless.yaml build' first."`

Capture: `local_image`, `image_id` (12-char), `local_size`.

Compute target name + tag:
- `name=$(basename "<repo>" | tr '[:upper:]' '[:lower:]')`  (e.g. `LIBERO` → `libero`, `loco-mujoco` stays as-is)
- `target_image="$docker_user/$name:latest"`

Confirm `name` matches registry regex `[a-z][a-z0-9-]*`. If not (rare — folder name with underscores, dots, etc.), terminate and ask user to rename folder or supply `--name` (future enhancement).

#### 0.4 Registry pre-check

Call MCP `mcp__plugin_nautilus_nautilus__lookup_benchmark` with `{name_or_url: <name>}`. If `found=true` → terminate: `"Registry already contains entry '<name>' (status=<status>). To refresh image_id/size run /nautilus:benchmark verify <name>. To re-submit with new metadata, edit mcp/nautilus/data/benchmarks.yaml manually first."`

#### 0.5 ~~List compose files to edit~~ — DELETED (P0-0 fix)

Submit no longer edits compose files; this section is intentionally a no-op kept as a marker so future readers don't expect a Step 3 compose-update phase. See "Step 3 — Execute pipeline" below for the reduced 3-step flow.

### Step 1 — Consolidated report (print, no prompt)

Print this block verbatim with values substituted. Use `[WARNING]` markers for non-fatal notes (e.g. branch mismatch):

```
Submit benchmark from <repo>

Source repo
  github:    <remote_url>
  github_user: <github_user> (for registry user_id field)
  branch:    <default_branch>
  commit:    <commit_short> (✓ pushed to origin)
  status:    ✓ working tree clean

Docker image
  local:     <local_image>  (id=<image_id>, size=<local_size>)
  target:    <target_image>
  docker_user: <docker_user> (Hub login — separate from github_user)
  hub:       ✓ logged in as <docker_user>

Registry entry
  name:      <name> (auto-derived from folder)
  category:  ? (will ask)
  notes:     ? (will ask)
```

**P0-0 fix note**: this flow no longer edits the benchmark repo's `docker/docker-compose*.yaml`. The compose default stays at `${IMAGE:-<slug>:local}` (per template); pulling the verified image is opt-in via `IMAGE=<target_image> docker compose -f docker/docker-compose.headless.yaml up -d`. Rationale: meta-bug L1-0 (env-generator.md:286) — overwriting the compose default leaks the maintainer prefix and breaks reproducibility.

### Step 2 — Single AskUserQuestion call (3 questions)

```
Q1: Category (header "Category", single-select)
    - il, rl, mixed

Q2: Notes (header "Notes", single-select)
    - "(none)" with description "Empty notes"
    - Optionally 1–2 example notes from similar entries (call list_benchmarks to spot patterns)
    User may pick "Other" to type custom text.

Q3: Confirm (header "Confirm", single-select)
    - "Confirm and run all 5 steps" — proceed
    - "Cancel" — abort
```

If `Q3 == Cancel` or `AskUserQuestion` returns null → print `Cancelled. No changes made.` and stop.

### Step 3 — Execute pipeline (3 steps, fail-stop, narrate each step)

**P0-0 fix**: pipeline reduced from 5 steps to 3. Removed (formerly Step 3+4) compose-file edit + benchmark-repo commit — those violated meta-bug L1-0 by leaking the maintainer prefix into the upstream compose default. The compose stays at `${IMAGE:-<slug>:local}`; pulling the verified image is opt-in via `IMAGE=<target_image>` env var.

For each step, print `[N/3] <description>` then run via Bash. On success print `✓ <result>`. On failure go to Step 4.

```
[1/3] docker tag <local_image> <target_image>
      → docker tag "<local_image>" "<target_image>"
      ✓ tagged

[2/3] docker push <target_image>     ← may take minutes; foreground so user sees progress
      → docker push "<target_image>"
      → image_digest=$(docker manifest inspect --verbose "<target_image>" \
          | jq -r 'if type == "array" then .[0].Descriptor.digest else .Descriptor.digest end')
      ✓ pushed, digest=<image_digest>

[3/3] write registry entry
      → python3 "${CLAUDE_PLUGIN_ROOT}/scripts/registry/registry_submit.py" \
          --kind benchmark \
          --name "<name>" \
          --user-id "<github_user>" \
          --docker-user "<docker_user>" \
          --github "<remote_url>" \
          --branch "<default_branch>" \
          --commit "<commit_short>" \
          --image-digest "<image_digest>" \
          --category "<Q1>" \
          --notes "<Q2>"
      ✓ appended as unverified

      Note: --image is NOT passed; registry_submit.py auto-constructs
      <docker_user>/<name>:latest. P0-3 fix.

      Note: --commit uses <commit_short> from Step 0.2 (current HEAD,
      already pushed to origin). The submit pipeline no longer creates
      a new commit in the benchmark repo. P0-0 fix.

Final hint:
      "Submitted '<name>'. The benchmark image is on Docker Hub as <target_image>;
       to pull and run it, users execute:
         IMAGE=<target_image> docker compose -f docker/docker-compose.headless.yaml up -d
       Run /nautilus:benchmark verify <name> after `docker pull <target_image>` to graduate
       it to verified, then commit mcp/nautilus/data/benchmarks.yaml in the nautilus repo."
```

### Step 4 — Failure handling

When any step fails, do NOT auto-rollback. Print:

```
✗ Step <N>/3 failed: <step description>
<stderr verbatim>

State so far:
  - image tagged?            <yes if N>=2 else no>
  - image pushed to hub?     <yes if N>=3 else no>
  - registry entry written?  <yes if N>3 else no>

Recover:
  <step-specific instruction>:
    - Step 1 fail: usually local image missing → docker compose ... build, then re-run
    - Step 2 fail: docker push auth/network → docker login or check connectivity, then re-run (idempotent)
    - Step 3 fail: registry name conflict → see error message; this should not happen since pre-check covered it.
                   Other Step 3 failures usually mean missing required arg; surface stderr verbatim.
```

### Constraints

- **Never** auto-rollback (no `git reset --hard`, no `docker rmi`). User decides recovery.
- **Never** call `git push --force`. (Submit no longer pushes to the benchmark repo at all — P0-0 fix removed Step 4 git commit/push.)
- **Never** bypass the pre-flight checks. If `dirty > 0` or `unpushed > 0`, terminate and tell user to fix manually.
- **Never** edit `<repo>/docker/docker-compose*.yaml` or any other file in the benchmark repo. Submit's job is publish (tag + push) + register; modifying source files is meta-bug L1-0.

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
| `already_verified` | `verified_match.kind == "benchmark"` | **Confirm (URL form only), then execute the verified-image fast path.** **Confirmation gate:** if the user invoked via the **URL form** (Step 0 did not run), call `AskUserQuestion` once before any docker work — header `Pull image?`, question text including `verified_match.image`, `verified_match.name`, and the image size (call `mcp__plugin_nautilus_nautilus__lookup_benchmark({name_or_url: verified_match.name})` to retrieve `size`, `github`, `commit`); options: `Yes, pull and start` ("Run docker pull + docker compose up -d") and `Cancel` ("Leave clone in place, do not pull"). If user picks `Cancel` or null, print `Cancelled. Repo cloned at <repo>; image not pulled.` and stop. **If the user invoked via the name-shortcut form** (Step 0 already obtained user confirmation), skip this AskUserQuestion to avoid double-asking — but still call `lookup_benchmark` to capture `github` + `commit` for the source-pin step below. **Execution (after confirmation passes, or skipped via Step 0):** from the repo root (`<repo>` from Step 1), run sequentially via Bash — (1) announce `Using verified image <verified_match.image> for benchmark <verified_match.name>` to the user; **(1.5) source-pin: image-source consistency check.** A verified image was built from a specific repo at a specific commit; pulling it onto a divergent clone (e.g. an upstream fork) silently mismatches BDDL paths, entrypoints, and the rendered `docker/docker-compose.headless.yaml` — pulling a verified image onto a fork is forbidden. From `<repo>`, capture `local_origin=$(git -C <repo> remote get-url origin)` and `local_commit=$(git -C <repo> rev-parse HEAD)`. Compare `local_origin` against `verified_match.github` (case-insensitive, ignore trailing `.git` and trailing slash) and `local_commit` against `verified_match.commit`. If both match → continue to (2). If either differs → announce `Re-cloning from verified registry source to ensure image-source consistency: <verified_match.github>@<verified_match.commit>`, then `cd "$(dirname <repo>)"; rm -rf <repo>; git clone <verified_match.github> <basename of repo>; git -C <repo> checkout <verified_match.commit>` and resume from `<repo>`. **Do NOT skip this step and do not pull the image until the clone is pinned to registry's `github` + `commit`.** (2) `docker pull <verified_match.image>` (foreground; surface progress live); (3) `docker compose -f docker/docker-compose.headless.yaml up -d`; (4) `docker compose -f docker/docker-compose.headless.yaml ps`. Then print the follow-up hint: "Container is up. Tail logs with `docker compose -f docker/docker-compose.headless.yaml logs -f`. Enter it with `docker compose -f docker/docker-compose.headless.yaml exec <service> bash` (service name visible above)." Do NOT execute env-generator's `quick_start` string verbatim — it includes a redundant `git clone` line that would error against the already-cloned repo from Step 1. On any failure (auth, network, image gone, port/container-name conflict), surface stderr verbatim and stop. Do NOT auto-fallback to rebuild from scratch. |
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
