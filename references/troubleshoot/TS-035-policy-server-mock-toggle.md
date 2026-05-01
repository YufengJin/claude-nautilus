---
ts_id: TS-035
slug: policy-server-mock-toggle
title: docker-compose.serve.yaml lacks --mock / --port toggles for smoke tests
applies_to_tasks: [T11-extend-docker, T13-smoke-l3, T14-integration]
symptom_signatures:
  - regex: 'compose .* command.* fixed list'
  - regex: 'no way to pass --mock'
  - regex: 'docker run --rm.*policy_server\.py.*--mock'
severity: warn
---

# TS-035: docker-compose.serve.yaml needs MOCK_FLAG / PORT env hooks

## Symptom
The integration agent (case 4 style) wants to bring up the policy server in
mock mode (no HF model load) for a wire-protocol round-trip smoke. The
generated `docker/docker-compose.serve.yaml` has its `command:` baked as a
fixed YAML list with hard-coded `--port 8000` and no `--mock`. The agent
ends up bypassing compose entirely with a custom `docker run` invocation,
which loses all the compose-encoded volumes / runtime / network settings.

Same issue if a second policy server needs to coexist on the host (port
8000 collision).

## Root cause
Compose YAML supports two forms for `command`:
- **Exec form**: `command: [python, scripts/policy_server.py, ...]` — args are
  passed directly as `argv` to the entrypoint, no shell interpolation.
- **Shell form**: `command: ["sh", "-c", "<script>"]` — args become a shell
  invocation, env var expansion happens at container start.

The original template used exec form, which means there's no way to inject
optional flags via host env vars without editing the file.

## Fix
Switch to shell form with `$$VAR` literal escapes (so compose preserves them
through YAML parsing) and add `PORT` / `MOCK_FLAG` to the `environment:`
block:

```yaml
environment:
  - PORT=${PORT:-8000}
  - MOCK_FLAG=${MOCK_FLAG:-}
command:
  - sh
  - -c
  - 'exec python scripts/policy_server.py --host 0.0.0.0 --port "$$PORT" $$MOCK_FLAG'
```

Notes:
- `$$VAR` (double-dollar) in compose YAML escapes the dollar sign so the
  shell inside the container — not compose at parse time — expands the
  variable. The container env vars come from the `environment:` block.
- `exec python ...` makes python PID 1 (instead of `sh`), so SIGTERM
  forwards correctly during `docker compose down`.

Usage:
```bash
# Default — real model, port 8000
docker compose -f docker/docker-compose.serve.yaml up -d

# Wire-protocol smoke — mock mode, no HF model load
MOCK_FLAG=--mock docker compose -f docker/docker-compose.serve.yaml up -d

# Multi-server / port override
PORT=9001 docker compose -f docker/docker-compose.serve.yaml up -d
```

## Implementation
Already enforced (2026-04-30) in:
- `templates/policy-generator/docker-compose.serve.yaml.template` (env block + command)

Verified live with an alpine container: `PORT=9001 MOCK_FLAG=--mock docker compose up`
produces container output `PORT=9001 MOCK_FLAG=--mock` from the shell
script, confirming env var expansion works at container start.

## Cross-references
- bugs.md: P1 #5 (+ latent L-04 port-8000 hardcode resolved by same fix)
- bug-logs/04-integration.md (case 4 integration agent's docker-run bypass)
