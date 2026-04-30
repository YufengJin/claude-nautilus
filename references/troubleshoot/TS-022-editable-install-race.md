---
ts_id: TS-022
slug: editable-install-race
title: tail -f /dev/null + entrypoint editable install race
applies_to_tasks: [T05-base-smoke, T11-smoke-l1, T12-smoke-l2]
symptom_signatures:
  - regex: '__file__\s*=\s*None'
  - regex: 'libero.*site-packages'
  - regex: 'pkg .*site-packages.*not.*workspace'
severity: warn
---

# TS-022: editable install race vs tail -f /dev/null

## Symptom
```
$ docker exec <container> python -c "import libero; print(libero.__file__)"
None
```

or `pip show <pkg>` shows `Location: /opt/venv/lib/.../site-packages` instead of `/workspace/<repo>` after a fresh `compose up -d`.

## Root cause
The base template uses `CMD ["tail", "-f", "/dev/null"]` to keep the container alive. The entrypoint runs `uv pip install -e .` once at container start, but `docker exec` does **not** invoke the entrypoint — it drops directly into bash. If a user execs before the entrypoint's editable install finishes, they see the pre-install state.

Additionally, if the source dir wasn't mounted yet (compose volume race), the editable install fails silently and the container falls back to the stub installed during image build.

## Fix
1. **Readiness file**: at the end of entrypoint.sh, `touch /.editable-installed`. Compose `healthcheck` waits for this file before `up` returns.
2. **Idempotent install**: every entrypoint invocation re-checks `pip show <pkg> | grep -q workspace` and re-runs `uv pip install -e .` if the package isn't where it should be.
3. **README hint**: tell users to `docker compose up -d --wait` (or to add a brief `sleep` before exec) so the readiness condition is surfaced.

## Implementation
Recipe documented here. Future entrypoint template revision should add the readiness touch + healthcheck.

## Cross-references
- Bug log: `bug-logs/06-libero.md` Bug-L3-2
- skill-improvements.md: P2-6
- Karpathy guideline: define verifiable success criteria — readiness must be a file the container makes
