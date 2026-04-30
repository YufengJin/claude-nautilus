---
description: Quick obs/action cross-validation between a verified policy and a verified benchmark, using only registry data — no docker, no rebuild. Use when the user asks "is policy X compatible with benchmark Y", "check policy A on benchmark B", or types /nautilus:check policy=A benchmark=B.
argument-hint: policy=<policy-name> benchmark=<benchmark-name>
---

# /nautilus:check — Quick Cross-Validation

Layer-1 quick-check: use registry specs only, no docker. Tells the user whether a verified policy and a verified benchmark have compatible obs/action shapes, dtypes, and gripper conventions.

## Action

### Step 1 — parse arguments

Expected form: `policy=<name> benchmark=<name>`. If either is missing, tell the user the syntax and stop.

### Step 2 — fetch specs from MCP

1. Call `mcp__plugin_nautilus_nautilus__get_policy_spec` with `{name: <policy>}`.
2. Call `mcp__plugin_nautilus_nautilus__get_benchmark_spec` with `{name: <benchmark>}`.

If either tool returns "not found":
- Spec missing in registry → tell the user, suggest two follow-ups:
  - **Pull spec from a generator**: dispatch `policy-generator` (for missing policy spec) or `benchmark-generator` (for missing benchmark spec) on the source repo. *Only suggest this; do not auto-dispatch.*
  - **Submit registry entry first**: `/nautilus:policy submit` or `/nautilus:benchmark submit`.
- Stop here. Do not proceed to diff.

### Step 3 — diff specs

Both specs in hand → run via Bash:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/common/diff_policy_benchmark.py" \
  --policy-spec /tmp/<policy>.json \
  --benchmark-spec /tmp/<benchmark>.json
```

(Write each spec to a `/tmp/` file first using the Write tool, then call the script.)

### Step 4 — report

Print the script's stdout verbatim. The script reports per-field compatibility:
- ✅ identical
- ⚠️ shape/dtype mismatch (with detail)
- ❌ gripper convention conflict (hard-stop; cannot run as-is)

After the diff, print a brief next-step recommendation:
- **All ✅** → tell the user how to actually run: docker pull both images + `docker compose up`. Cite the verified images from registry.
- **Any ⚠️** → tell the user the workaround: a thin obs/action adapter at the policy server (point them to `references/policy-generator/obs-action-mapping-guide.md`).
- **Any ❌** → tell the user it cannot run without re-rendering the policy server with explicit gripper convention override; suggest dispatching `policy-generator` from the policy source repo.

## Constraints

- This command does **not** start docker, pull images, or modify any files in target repos.
- This command does **not** dispatch sub-agents; it only reads MCP and runs one local diff script.
- If the user wants to actually run the policy on the benchmark (Layer 2), point them at the verified images. If they want from-scratch (Layer 3), point them at `policy-generator` + `benchmark-generator`.
