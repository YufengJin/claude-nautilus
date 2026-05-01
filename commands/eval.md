---
description: Cross-evaluate a policy against a benchmark end-to-end. Clones both repos into a workspace, runs env-generator + benchmark-generator + policy-generator (naive) in parallel, renders an obs/action adapter (`policy_server_<bench>.py`) in the policy repo, brings up both containers (host network), and runs a 1-episode smoke. Use when the user asks "run policy X on benchmark Y", "cross-eval A against B", or types /nautilus:eval policy=A benchmark=B [port=N].
argument-hint: policy=<name-or-url> benchmark=<name-or-url> [port=<n>]
---

# /nautilus:eval — Cross-evaluation Orchestrator

Layer-3 end-to-end evaluation: clones both repos, builds both containers, renders an obs/action adapter inside the policy repo, runs a 1-episode smoke against the benchmark. **Subagents do not nest** (CLAUDE.md hard constraint #4) — this slash command body runs on the main thread and orchestrates env-generator + benchmark-generator + policy-generator dispatches plus deterministic CLI scripts.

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

### Step 4 — Parallel env-generator x2

**Single message, two Agent calls** (the main agent fires both env-generator subagents in parallel — both have isolated context, different `repo_path`, no shared state):

```
Agent(subagent_type="nautilus:env-generator", description="env-gen for <policy_slug>",
      prompt="repo_path=<policy_repo>. ...")
Agent(subagent_type="nautilus:env-generator", description="env-gen for <bench_slug>",
      prompt="repo_path=<bench_repo>. ...")
```

env-generator's own Step 0 — Registry pre-flight — kicks in for each: if a verified entry matches the URL/dir name, it asks the user (each subagent does its own AskUserQuestion in isolation) whether to use the verified image or rebuild. The two questions may interleave; that is OK — each subagent owns its decision independently.

After both return, parse their JSON reports:

| Side | Possible classification | Action |
|------|-------------------------|--------|
| policy | `already_verified` (kind=policy) | docker pull verified image; skip Step 5 (policy-gen) |
| policy | `policy` | proceed to Step 5 dispatch policy-generator (naive) |
| policy | `benchmark` / `robot` / `plain` | classification mismatch — print error + abort cross-eval |
| benchmark | `already_verified` (kind=benchmark) | docker pull verified image; skip Step 5 (bench-gen) |
| benchmark | `benchmark` | proceed to Step 5 dispatch benchmark-generator |
| benchmark | `policy` / `robot` / `plain` | classification mismatch — print error + abort |

If either subagent returned `errors[]` non-empty, surface those errors verbatim and stop before Step 5.

### Step 5 — Parallel specialized generators

For each side that did NOT short-circuit at Step 4 via `already_verified`, dispatch the matching specialized subagent. **Both can run in parallel** (single message, both Agent calls):

```
Agent(subagent_type="nautilus:policy-generator", description="policy-gen for <policy_slug>",
      prompt="repo_path=<policy_repo>. base_classification=policy. ...")
Agent(subagent_type="nautilus:benchmark-generator", description="bench-gen for <bench_slug>",
      prompt="repo_path=<bench_repo>. base_classification=benchmark. ...")
```

After both return:

- `policy_repo/.nautilus/policy-spec.json` exists (from policy-gen Phase 1+2)
- `policy_repo/scripts/policy_server_naive.py` exists (from policy-gen Phase 3)
- `bench_repo/.nautilus/benchmark-spec.json` exists IF the benchmark is IL (RL benchmarks skip spec capture per benchmark-generator's Step 5.5 contract)

If `bench_repo` is RL (no benchmark-spec.json), the cross-eval cannot render a per-bench obs/action adapter — RL benchmarks expose `gym.Env` interface, not a fixed obs schema. Surface to the user:

> Benchmark `<bench_slug>` is RL — it does not export a stable obs/action spec, so there is no per-bench adapter to render. The naive policy server stays usable; you can connect to it manually from any RL training loop. Aborting cross-eval.

and stop. Do NOT attempt to render the adapter against MCP `mcp/nautilus/specs/benchmarks/<name>.json` if the benchmark is RL.

### Step 6 — Render adapter server + per-bench compose

```bash
# 6a — Render policy_server_<bench>.py (per-bench obs/action adapter)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/policy-generator/render_policy_server.py" \
    --model-spec "$policy_repo/.nautilus/policy-spec.json" \
    --repo "$policy_repo" \
    --single-benchmark "<bench_slug>" \
    --benchmark-spec-file "$bench_repo/.nautilus/benchmark-spec.json"

# 6b — Render docker-compose.serve.<bench>.yaml (compose-only; Dockerfile already patched)
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/policy-generator/extend_base_for_serve.py" \
    "$policy_repo" \
    --compose-only \
    --server-script "policy_server_<bench_slug>.py" \
    --compose-name "docker-compose.serve.<bench_slug>.yaml"

# 6c — Syntax-check the rendered adapter
python3 -m py_compile "$policy_repo/scripts/policy_server_<bench_slug>.py"
```

If 6a fails with `FileNotFoundError`, the benchmark spec is missing — re-check Step 5 reported the spec was captured. If 6c fails, read the renderer output, fix the spec, re-run from 6a.

### Step 7 — Bring up both containers (with port prep)

Both compose files use `network_mode: host`, so policy server binds `0.0.0.0:<port>` directly on the host and the benchmark client reaches it via `localhost:<port>`. Two issues this step must handle:

- **Naive serve container** from policy-generator Phase 6 may still be running on host port 8000 (it stays up after smoke succeeds). Tear it down first so the per-bench cross-eval serve can claim the port.
- **External port owners** (some unrelated user process) may also hold the port. After the naive teardown, probe the port; if still busy, fail loudly with an actionable message — do NOT auto-fallback to a different port (the user can re-run with `port=<other>`).

The container name rendered by `extend_base_for_serve.py` is `<policy_slug>_serve_<bench_slug>` (with `_serve_` in the middle — that is the actual string to grep for in `docker logs`).

```bash
# Step 7a — Tear down naive serve (idempotent; no-op if not running) + probe port
cd "$policy_repo"
docker compose -f docker/docker-compose.serve.yaml down 2>/dev/null || true
python3 -c "import socket; s=socket.socket(); s.bind(('localhost', $port)); s.close()" 2>/dev/null \
    || { echo "ERROR: port $port still busy after naive serve tear-down. Free it (lsof -i :$port) or re-run /nautilus:eval with port=<other>."; exit 1; }

# Step 7b — Build + bring up per-bench serve container with PORT override
docker compose -f docker/docker-compose.serve.<bench_slug>.yaml build
PORT=$port docker compose -f docker/docker-compose.serve.<bench_slug>.yaml up -d

# Step 7c — Wait for boot (container_name = <policy_slug>_serve_<bench_slug>)
POLICY_SERVE_CONTAINER="<policy_slug_underscored>_serve_<bench_slug_underscored>"
for i in $(seq 1 30); do
    docker logs --since 2s "$POLICY_SERVE_CONTAINER" 2>&1 \
        | grep -q "Policy server" && break
    sleep 2
done

# Step 7d — Bring up benchmark headless container
cd "$bench_repo"
docker compose -f docker/docker-compose.headless.yaml up -d
```

`<policy_slug_underscored>` = `<policy_slug>` with hyphens replaced by underscores (mirrors `_slug` in `extend_base_for_serve.py`). Same for `<bench_slug_underscored>`.

### Step 8 — 1-episode smoke

Run from inside the benchmark container so its `run_eval.py` reaches `localhost:<port>`. The benchmark service name is derived from the compose file (first service entry — every benchmark compose has exactly one):

```bash
cd "$bench_repo"
BENCH_SERVICE=$(docker compose -f docker/docker-compose.headless.yaml config --services | head -1)
START=$(date +%s)
docker compose -f docker/docker-compose.headless.yaml exec -T "$BENCH_SERVICE" \
    python scripts/run_eval.py --policy_server_addr "localhost:$port" --n-episodes 1 \
    > /tmp/eval-stdout.log 2>&1
EXIT_CODE=$?
ELAPSED=$(( $(date +%s) - START ))
tail -20 /tmp/eval-stdout.log
```

Capture for the receipt:
- `EXIT_CODE` (0 = pass, non-zero = fail)
- Episode success / return — parse from stdout (benchmark-generator's `run_eval.py` prints both per its IL template contract)
- Elapsed wall time
- Last 20 lines of stdout

If `EXIT_CODE != 0`:
- Read full `/tmp/eval-stdout.log` + `docker logs <policy_container>_<bench_slug>` to diagnose
- Common failure modes: handshake mismatch (action_dim wrong), obs key missing (model_native vs benchmark obs schema mismatch in spec), gripper convention not inverted, image upside-down flip missing
- Surface diagnostic + stop. Do not auto-retry — the user may want to inspect the rendered adapter.

### Step 9 — Write receipt

Render `${CLAUDE_PLUGIN_ROOT}/templates/cross-eval/cross-eval-report.md.template` to `<workspace>/cross-eval-<policy_slug>--<bench_slug>-<YYYYMMDD_HHMMSS>.md`. English-only by contract (CLAUDE.md hard constraint #1). Fill placeholders from the captured Step 1–8 data (paths, exit codes, stdout tail, etc.).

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
