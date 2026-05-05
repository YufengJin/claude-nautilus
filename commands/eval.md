---
description: Cross-evaluate a policy against a benchmark end-to-end. Clones both repos into a workspace, runs env-generator on both sides in parallel (and benchmark-generator + policy-generator if either repo needs to be built from scratch), then renders the cross-eval obs/action adapter (`policy_server_<bench>.py`) on the policy side only, brings up both containers (host network), and runs a 1-episode smoke. Use when the user asks "run policy X on benchmark Y", "cross-eval A against B", or types /nautilus:eval policy=A benchmark=B [port=N].
argument-hint: policy=<name-or-url> benchmark=<name-or-url> [port=<n>]
---

# /nautilus:eval — Cross-evaluation Orchestrator

Layer-3 end-to-end evaluation: clones both repos, builds both containers, renders an obs/action adapter inside the policy repo, runs a 1-episode smoke against the benchmark. **Subagents do not nest** (CLAUDE.md hard constraint #4) — this slash command body runs on the main thread and orchestrates env-generator + benchmark-generator + policy-generator dispatches plus deterministic CLI scripts.

## Notation

- **Inside ```bash``` blocks**: identifiers like `${policy_slug}`, `${bench_slug}`, `${policy_repo}`, `${bench_repo}`, `$port` are real shell variables defined in earlier steps. Use them verbatim.
- **In prose / Agent prompt strings / user-facing messages**: `<policy_slug>`, `<bench_slug>`, `<bench_repo>` etc. are placeholder notation — substitute the actual value when emitting.

## Action

### Step 0 — Parse arguments

Expected form: `policy=<name-or-url> benchmark=<name-or-url> [port=<n>]`. `policy` and `benchmark` are required; `port` is optional and defaults to `8000`. If a required arg is missing, print the syntax and stop:

```
Usage: /nautilus:eval policy=<name-or-url> benchmark=<name-or-url> [port=<n>]
Examples:
  /nautilus:eval policy=openvla-oft benchmark=libero
  /nautilus:eval policy=https://github.com/.../openvla.git benchmark=libero
  /nautilus:eval policy=openvla benchmark=libero port=8001  # use 8001 instead of 8000
```

A token is treated as a URL if it starts with `http://`, `https://`, `git@`, or `github.com/`; otherwise it is a registry name. `port` must be an integer in `1..65535`; if it parses as anything else, print the syntax and stop.

After Step 0 you have: `policy_arg`, `bench_arg`, `port` (default 8000).

### Step 1 — Resolve names → URLs

For each side:

- **URL form** → use as-is. Derive slug from URL basename, strip `.git`.
- **Name form** → call `mcp__plugin_nautilus_nautilus__lookup_policy({name_or_url: <name>})` (for the policy side) or `mcp__plugin_nautilus_nautilus__lookup_benchmark` (for the benchmark side). If `found=false`, print:
  ```
  No <kind> named '<name>' in registry. Pass a full GitHub URL or run /nautilus:<kind> list to see verified entries.
  ```
  and stop. If `found=true`, use `result.<kind>.github` as the URL and `result.<kind>.name` as the slug. Note whether the entry has a verified docker image (`result.<kind>.image` + `status == "verified"`) — env-generator's Step 0 will reuse it via its registry pre-flight short-circuit.

After Step 1 you have:
- `policy_url`, `policy_slug`, `policy_verified_image?`
- `bench_url`, `bench_slug`, `bench_verified_image?`

### Step 2 — Workspace prompt

Call `AskUserQuestion` once with two clear options:

- Header: `Workspace`
- Question: `Where should I clone the policy and benchmark repos?` (include the absolute pwd in the prose)
- Options:
  1. `Use current folder` — description: "Clone both into the current working directory"
  2. `Specify another folder` — description: "I'll provide an absolute path"

If the user picks `Specify another folder`, ask a follow-up free-text question:
- Header: `Folder path`
- Question: `Absolute path to the workspace folder?`
- Options: provide one example option (e.g. `/home/yjin/eval-workspace`); user types their own path.

Record `workspace = <chosen absolute path>`. Run `mkdir -p "$workspace"` to ensure it exists.

### Step 3 — Clone (if needed)

For each side:

```bash
cd "$workspace"
if [ ! -d "<slug>/.git" ]; then
    git clone <url> <slug>
fi
```

If `git clone` fails (network, auth, 404), surface stderr verbatim and stop. Do not proceed.

After Step 3 you have:
- `policy_repo = $workspace/<policy_slug>`
- `bench_repo = $workspace/<bench_slug>`

### Step 4 — Symmetric env-gen on both sides (with fast-path skip)

For each side independently, decide whether env-generator needs to dispatch or whether a fast-path lets us skip it. Both sides' decisions are independent and can be evaluated in parallel.

#### 4-policy fast-path check

Before dispatch, check whether the policy is already prepared:

- **Registry hit**: `mcp__plugin_nautilus_nautilus__lookup_policy({name_or_url: <policy_arg>})` returns `found=true` with `status="verified"` → set `policy_short_circuit=True`, capture `verified_image`, do NOT dispatch env-gen.
- Otherwise → dispatch env-gen on `policy_repo` (see below).

#### 4-bench fast-path check

Before dispatch, check whether the bench is already prepared:

- **Registry hit**: `mcp__plugin_nautilus_nautilus__lookup_benchmark({name_or_url: <bench_arg>})` returns `found=true` with `status="verified"` → set `bench_short_circuit=True`, `bench_spec_source="${CLAUDE_PLUGIN_ROOT}/mcp/nautilus/specs/benchmarks/<name>.json"`, background-pull `<result.benchmark.image>`, do NOT dispatch env-gen.
- **Local pre-prepared**: `<bench_repo>/.nautilus/benchmark-spec.json` + `<bench_repo>/docker/Dockerfile` + `<bench_repo>/docker/docker-compose.headless.yaml` all exist → set `bench_short_circuit=True`, `bench_spec_source="<bench_repo>/.nautilus/benchmark-spec.json"`, do NOT dispatch env-gen.
- Otherwise → dispatch env-gen on `bench_repo` (see below).

#### Dispatch env-gen on remaining side(s)

For whichever side(s) did NOT short-circuit, dispatch env-generator. **If both sides need it, send a single message with two `Agent` calls in parallel** (each subagent has isolated context, different `repo_path`, no shared state):

```
Agent(subagent_type="nautilus:env-generator", description="env-gen for <policy_slug>",
      prompt="repo_path=<policy_repo>. user intent: policy. ...")
Agent(subagent_type="nautilus:env-generator", description="env-gen for <bench_slug>",
      prompt="repo_path=<bench_repo>. user intent: benchmark. ...")
```

env-generator's own Step 0 — Registry pre-flight — runs inside each subagent independently; the two AskUserQuestion prompts may interleave, which is OK (each subagent owns its decision).

After env-gen returns, route on each side's classification:

| Side | Classification | Action |
|------|----------------|--------|
| policy | `already_verified` (kind=policy) | docker pull verified image; skip Step 5-policy |
| policy | `policy` | proceed to Step 5 dispatch policy-generator |
| policy | `benchmark` / `robot` / `plain` | classification mismatch — print error + abort |
| bench | `already_verified` (kind=benchmark) | docker pull verified image; skip Step 5-bench |
| bench | `benchmark` | proceed to Step 5 dispatch benchmark-generator |
| bench | `policy` / `robot` / `plain` | classification mismatch — print error + abort |

If env-gen returned `errors[]` non-empty on either side, surface verbatim and stop before Step 5.

### Step 5 — Specialized generators (parallel where applicable)

For each side that did NOT short-circuit AND whose env-gen returned the matching specialized classification (policy → `policy`, bench → `benchmark`), dispatch the corresponding specialized subagent. **If both sides need it, send a single message with both `Agent` calls in parallel**:

```
Agent(subagent_type="nautilus:policy-generator", description="policy-gen for <policy_slug>",
      prompt="repo_path=<policy_repo>. base_classification=policy. ...")
Agent(subagent_type="nautilus:benchmark-generator", description="bench-gen for <bench_slug>",
      prompt="repo_path=<bench_repo>. base_classification=benchmark. quirks_resolved=<from env-gen output>. is_isaacgym=<from env-gen output>. ...")
```

After both return:
- `<policy_repo>/.nautilus/policy-spec.json` exists (from policy-gen Phase 1+2)
- `<policy_repo>/scripts/policy_server_naive.py` exists (from policy-gen Phase 3)
- `<bench_repo>/.nautilus/benchmark-spec.json` exists (from bench-gen)
- Both Docker images built, smoke-tested

Set `bench_spec_source = <bench_repo>/.nautilus/benchmark-spec.json` (overrides any earlier value from the Step 4 fast-path if env-gen+bench-gen actually ran). Same for `policy_spec_source` if applicable.

**Spec source is uniform from here on.** Regardless of whether `bench_spec_source` came from Step 4 fast-path (MCP-registered, `${CLAUDE_PLUGIN_ROOT}/mcp/nautilus/specs/benchmarks/<name>.json`) or Step 5 just-produced (`<bench_repo>/.nautilus/benchmark-spec.json`), it always points to a real benchmark-spec JSON file. The RL check below reads that file uniformly — do not branch on the source.

**If the bench spec turns out to be RL-only** (i.e. has no `obs_spec` keys with `kind=image_*`), cross-eval cannot render a per-bench obs/action adapter:

> Benchmark `<bench_slug>` exposes a `gym.Env` interface without a stable obs/action spec. The naive policy server (`policy_server_naive.py`) stays usable — you can connect to it manually from any RL training loop. Aborting cross-eval.

and stop.

**End of Step 5: both repos are independently prepared (dockerized + spec captured).** Step 6 onwards is where the cross-eval-specific glue is generated, and from this point on the **policy-side-only constraint** applies: every cross-eval-specific artifact (per-bench adapter, compose override, eval logs) lives in `<policy_repo>` — `<bench_repo>` MUST not receive any further file writes.

### Step 6 — Render cross-eval adapter (POLICY-SIDE-ONLY from here)

**This is where the policy-side-only constraint engages.** Earlier steps (Step 4 env-gen, Step 5 bench-gen) legitimately wrote into `<bench_repo>` to dockerize and spec-capture it; from Step 6 onwards no file may be added to `<bench_repo>`. Snapshot bench_repo's git-visible state right NOW so Step 9 can audit "no new git-visible files since the cross-eval adapter step":

```bash
cd "$bench_repo"
# git's view (tracked + untracked-respecting-gitignore) is O(small) regardless
# of repo size — full-tree sha256sum would O(repo_size) and pointless when bench
# ships large datasets / checkpoints under .gitignored paths.
BENCH_STATUS_BEFORE=$(git status --porcelain --untracked-files=all 2>/dev/null)
```

Stash `BENCH_STATUS_BEFORE` for Step 9 audit.

```bash
# 6a — Render policy_server_<bench>.py (per-bench obs/action adapter, written under POLICY repo)
# $bench_spec_source comes from Step 4 fast-path or Step 5 bench-gen output.
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/policy-generator/render_policy_server.py" \
    --model-spec "${policy_repo}/.nautilus/policy-spec.json" \
    --repo "${policy_repo}" \
    --single-benchmark "${bench_slug}" \
    --benchmark-spec-file "${bench_spec_source}"

# 6b — Render docker-compose.serve.<bench>.yaml (compose-only; Dockerfile already patched)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/policy-generator/extend_base_for_serve.py" \
    "${policy_repo}" \
    --compose-only \
    --server-script "policy_server_${bench_slug}.py" \
    --compose-name "docker-compose.serve.${bench_slug}.yaml"

# 6c — Syntax-check the rendered adapter
python3 -m py_compile "${policy_repo}/scripts/policy_server_${bench_slug}.py"
```

If 6a fails with `FileNotFoundError`, the benchmark spec is missing — re-check Step 5 reported the spec was captured. If 6c fails, read the renderer output, fix the spec, re-run from 6a.

### Step 7 — Bring up both containers (with port prep)

Both compose files use `network_mode: host`, so policy server binds `0.0.0.0:<port>` directly on the host and the benchmark client reaches it via `localhost:<port>`. Two issues this step must handle:

- **Naive serve container** from policy-generator Phase 6 may still be running on host port 8000 (it stays up after smoke succeeds). Tear it down first so the per-bench cross-eval serve can claim the port.
- **External port owners** (some unrelated user process) may also hold the port. After the naive teardown, probe the port; if still busy, fail loudly with an actionable message — do NOT auto-fallback to a different port (the user can re-run with `port=<other>`).

The container name rendered by `extend_base_for_serve.py` is `<policy_slug>_serve_<bench_slug>` (with `_serve_` in the middle — that is the actual string to grep for in `docker logs`).

```bash
# Step 7a — Tear down naive serve (idempotent; no-op if not running) + probe port
cd "${policy_repo}"
docker compose -f docker/docker-compose.serve.yaml down 2>/dev/null || true
python3 -c "import socket; s=socket.socket(); s.bind(('localhost', ${port})); s.close()" 2>/dev/null \
    || { echo "ERROR: port ${port} still busy after naive serve tear-down. Free it (lsof -i :${port}) or re-run /nautilus:eval with port=<other>."; exit 1; }

# Step 7b — Build + bring up per-bench serve container with PORT override
docker compose -f docker/docker-compose.serve.${bench_slug}.yaml build
PORT=${port} docker compose -f docker/docker-compose.serve.${bench_slug}.yaml up -d

# Step 7c — Wait for boot. Container naming convention (mirrors extend_base_for_serve.py:_slug):
#   POLICY_SERVE_CONTAINER = "${policy_slug_us}_serve_${bench_slug_us}"
# where *_us = same slug with hyphens replaced by underscores.
policy_slug_us=$(echo "${policy_slug}" | tr '-' '_')
bench_slug_us=$(echo "${bench_slug}"  | tr '-' '_')
POLICY_SERVE_CONTAINER="${policy_slug_us}_serve_${bench_slug_us}"
for i in $(seq 1 30); do
    docker logs --since 2s "${POLICY_SERVE_CONTAINER}" 2>&1 \
        | grep -q "Policy server" && break
    sleep 2
done
docker logs --tail 5 "${POLICY_SERVE_CONTAINER}" 2>&1 | grep -q "Policy server" \
    || { echo "ERROR: policy serve container '${POLICY_SERVE_CONTAINER}' did not log 'Policy server' in 60s."; \
         docker logs --tail 50 "${POLICY_SERVE_CONTAINER}"; exit 1; }

# Step 7c.5 — Render cross-eval mount override on POLICY side (bench repo untouched)
TS=$(date +%Y%m%d_%H%M%S)
LOGS_HOST="${policy_repo}/cross-eval-logs/${bench_slug}/${TS}"
mkdir -p "${LOGS_HOST}"
BENCH_COMPOSE="${bench_repo}/docker/docker-compose.headless.yaml"

# Validate bench compose: cross-eval expects exactly 1 service with a safe yaml-key name.
SERVICE_COUNT=$(docker compose -f "${BENCH_COMPOSE}" config --services 2>/dev/null | wc -l)
[ "${SERVICE_COUNT}" -eq 1 ] \
    || { echo "ERROR: bench compose has ${SERVICE_COUNT} services, cross-eval expects exactly 1"; exit 1; }
BENCH_SERVICE=$(docker compose -f "${BENCH_COMPOSE}" config --services 2>/dev/null | head -1)
echo "${BENCH_SERVICE}" | grep -qE '^[a-zA-Z][a-zA-Z0-9_-]*$' \
    || { echo "ERROR: bench service name '${BENCH_SERVICE}' is not a safe yaml key (expected ^[a-zA-Z][a-zA-Z0-9_-]*$)"; exit 1; }

OVERRIDE_FILE="${policy_repo}/docker/cross-eval-mount.${bench_slug}.yaml"
cat > "${OVERRIDE_FILE}" <<EOF
# Generated by /nautilus:eval — overlay added when bringing up ${bench_slug} for cross-eval.
# Adds (a) cross-eval-logs mount → policy repo, (b) PYTHONDONTWRITEBYTECODE=1 to keep .pyc
# out of the bench repo. This file lives in policy_repo, NEVER in bench_repo.
services:
  ${BENCH_SERVICE}:
    environment:
      - PYTHONDONTWRITEBYTECODE=1
    volumes:
      - "${LOGS_HOST}:/cross-eval-logs"
EOF

# Step 7d — Bring up benchmark headless container WITH the override (idempotent)
# If the bench container is already up without the extra mount, the new -f overlay
# requires a recreate — `down` then `up -d`.
cd "${bench_repo}"
docker compose -f docker/docker-compose.headless.yaml \
               -f "${OVERRIDE_FILE}" \
               down 2>/dev/null || true
docker compose -f docker/docker-compose.headless.yaml \
               -f "${OVERRIDE_FILE}" \
               up -d
```

`${policy_slug_us}` is `${policy_slug}` with hyphens replaced by underscores (mirrors `_slug` in `extend_base_for_serve.py`); same for `${bench_slug_us}`. Defined inline in Step 7c above.

The override file lives in `<policy_repo>/docker/cross-eval-mount.<bench_slug>.yaml`. Bench repo gets no new files. The bench container, however, now has `/cross-eval-logs` bound to `<policy_repo>/cross-eval-logs/<bench>/<ts>/` and runs with `PYTHONDONTWRITEBYTECODE=1` so no `__pycache__` lands in `<bench_repo>` either.

### Step 8 — 1-episode smoke (logs land in policy repo, not bench repo)

Run from inside the benchmark container so its `run_eval.py` reaches `localhost:<port>`. Pass `--log_dir /cross-eval-logs` so output writes to the bind mount set up in Step 7c.5 (mapped to `<policy_repo>/cross-eval-logs/<bench>/<ts>/` on host). Use the same two `-f` compose files (bench compose + override) as Step 7d so the mount is in scope.

```bash
cd "${bench_repo}"
START=$(date +%s)
docker compose -f docker/docker-compose.headless.yaml \
               -f "${OVERRIDE_FILE}" \
               exec -T "${BENCH_SERVICE}" \
    python scripts/run_eval.py \
        --policy_server_addr "localhost:${port}" \
        --log_dir /cross-eval-logs \
        --num_trials_per_task 1 \
    > /tmp/eval-stdout.log 2>&1
EXIT_CODE=$?
ELAPSED=$(( $(date +%s) - START ))
tail -20 /tmp/eval-stdout.log
```

`run_eval.py`'s exact flag set is benchmark-specific (e.g. LIBERO uses `--num_trials_per_task` not `--n-episodes`). Inspect the rendered `bench_repo/scripts/run_eval.py --help` output if unsure; the orchestrator should NOT hard-code a flag set that doesn't exist in the bench's run_eval.py.

Capture for the receipt:
- `EXIT_CODE` (0 = eval ran cleanly, non-zero = run-time error)
- Episode success / return — parse from stdout (benchmark-generator's `run_eval.py` prints both per its IL template contract)
- Elapsed wall time
- Last 20 lines of stdout
- Eval logs path on host: `$LOGS_HOST` (= `<policy_repo>/cross-eval-logs/<bench>/<ts>/`)

If `EXIT_CODE != 0`:
- Read full `/tmp/eval-stdout.log` + `docker logs $POLICY_SERVE_CONTAINER` to diagnose
- Common failure modes: handshake mismatch (action_dim wrong), obs key missing (model_native vs benchmark obs schema mismatch in spec), gripper convention not inverted, image upside-down flip missing
- Surface diagnostic + stop. Do not auto-retry — the user may want to inspect the rendered adapter.

### Step 9 — Bench-side audit + write receipt

Audit that the bench repo gained no new git-visible files **since the Step 6 baseline snapshot** (env-gen + bench-gen output from Steps 4-5 is legitimate and was captured in the baseline; only post-baseline writes count as a violation):

```bash
cd "${bench_repo}"
BENCH_STATUS_AFTER=$(git status --porcelain --untracked-files=all 2>/dev/null)

BENCH_STATUS_DIFF=$([ "${BENCH_STATUS_BEFORE}" = "${BENCH_STATUS_AFTER}" ] \
    && echo "ok" || echo "FAIL: git status changed since adapter step")

# Specific known-bad markers (O(small) targeted checks; no full-tree scan)
BENCH_UNTRACKED_EVAL_LOGS=$(test -d eval_logs && echo "FAIL: eval_logs exists in bench_repo" || echo "ok")
BENCH_PYC=$(find . -path ./.git -prune -o -name __pycache__ -newer "${OVERRIDE_FILE}" -print 2>/dev/null | head -3)
```

Expected: `BENCH_STATUS_DIFF` == "ok", `BENCH_UNTRACKED_EVAL_LOGS` == "ok", `BENCH_PYC` empty. Stash all three into the receipt.

If audit fails, that means cross-eval adapter / log-mount / `PYTHONDONTWRITEBYTECODE=1` setup leaked into bench_repo — surface in receipt with ⚠️ but do NOT abort (eval already ran; user needs to know about the leak).

Then render `${CLAUDE_PLUGIN_ROOT}/templates/cross-eval/cross-eval-report.md.template` to `${workspace}/cross-eval-${policy_slug}--${bench_slug}-${TS}.md`. English-only by contract (CLAUDE.md hard constraint #1). Fill placeholders from the captured Step 1–8 data plus the audit results.

**Path placeholder rule:** every path placeholder (`{{POLICY_REPO_PATH}}`, `{{BENCHMARK_REPO_PATH}}`, `{{WORKSPACE_PATH}}`, `{{EVAL_LOGS_HOST_PATH}}`, `{{OVERRIDE_FILE_PATH}}`) MUST be filled with the verbatim absolute path captured in the corresponding shell variable (`$policy_repo`, `$bench_repo`, `$workspace`, `$LOGS_HOST`, `$OVERRIDE_FILE`). Do NOT shorten with the Unicode horizontal ellipsis `…` (U+2026), do NOT shorten with ASCII `...`, do NOT replace any path prefix with `~`, do NOT swap to a relative form like `../openvla`. The Reproduce bash block is meant to be copy-pasteable and gets executed verbatim by the user — any abbreviation breaks `cd` and `-f <override>`. The same rule applies to the Inputs table and the Adapter / Audit sections: long paths are fine, abbreviated paths are a bug. (The only fields where compression is acceptable are opaque digests like `sha256:<hex>` shortened mid-string in prose — never paths.)

Print the receipt path to the user as the final output of the slash command.

## Constraints

- **Do NOT nest-dispatch subagents.** Subagents in Steps 4 and 5 are dispatched from this slash command body running on the main thread. The dispatched subagents must not call back into env/policy/benchmark-generator (CLAUDE.md hard constraint #4).
- **Do NOT skip Step 6c py_compile.** A syntactically broken adapter wastes a docker build cycle.
- **Do NOT modify base `docker/Dockerfile` in Step 6.** `--compose-only` skips the patch (already applied by policy-generator Phase 4 in Step 5).
- **Do NOT auto-retry on Step 8 failure.** Surface stderr + stop; the user may want to read the rendered adapter before re-running.
- **Do NOT write into `mcp/nautilus/data/policies.yaml` or `benchmarks.yaml`.** Registry mutation is `/nautilus:policy submit` / `/nautilus:benchmark submit` only (CLAUDE.md hard constraint #3).
- **Do NOT proceed if env-generator returned a classification mismatch** (e.g. policy URL classified as `benchmark`). Print the mismatch + the suggested correct slash command (`/nautilus:benchmark <url>` etc.).
- **RL benchmarks have no obs/action spec** — abort gracefully at end of Step 5 with the explanatory message; do NOT attempt to render an adapter from MCP-registered RL benchmark specs.
- **Do NOT delete or overwrite `policy_server_naive.py` during cross-eval.** The per-bench adapter is a sibling file (`scripts/policy_server_<bench>.py`); the naive server stays so the user can re-evaluate against a different benchmark or run benchmark-agnostic. Step 6a renders to a distinct path; never `rm` or `mv` the naive file.
- **Do NOT auto-fallback to a different port when `port=<n>` is busy.** Step 7a's port probe failure must surface a clear message + `lsof -i :$port` hint. The user is in control: free the port or re-run with a different `port=<other>`.
- **Do NOT tear down ANY container after Step 8 succeeds.** Both the cross-eval policy serve and the benchmark headless containers are left running so the user can inspect logs / re-run / iterate. The user runs `docker compose down` themselves when done.
- **Policy-side-only applies from Step 6 onwards, NOT to Step 4-5.** Earlier steps (env-gen on bench, bench-gen) may legitimately write into `<bench_repo>` to dockerize and spec-capture it — that's exactly what those subagents are for. The constraint kicks in at the cross-eval adapter step: from Step 6 to Step 9, every cross-eval-specific artifact (per-bench adapter `policy_server_<bench>.py`, per-bench compose override `docker-compose.serve.<bench>.yaml`, the cross-eval-mount overlay, eval log directory) MUST live in `<policy_repo>`. Step 6 takes a baseline snapshot of `<bench_repo>` and Step 9 diffs against it; any change is an audit failure.
- **Do NOT collapse the two sides' decisions in Step 4 or Step 5.** Each side's fast-path / dispatch / classification is independent: policy-side may short-circuit (registry hit) while bench-side runs full env-gen + bench-gen, or vice versa. Drive each side by its own check — do NOT cargo-cult one side's verdict onto the other.
