# `policy_websocket` cross-skill protocol

Shared contract between `benchmark-env-generator` (producer of clients —
`scripts/run_demo.py` / `scripts/run_eval.py`) and `policy-env-generator`
(producer of the server — `scripts/policy_server.py`). Both ends import
the [`policy_websocket`](https://github.com/YufengJin/policy_websocket)
pip package, so wire format and `BasePolicy` API are pinned by the
library; this doc covers the **envelope** layer that lives on top.

> Read this when: you're adding a new benchmark / policy and want to know
> what the obs and action streams look like end-to-end. Skip if you only
> care about a single skill's internals — go to that skill's `SKILL.md`.

## Wire format (inherited from `policy_websocket`)

- Transport: WebSocket; payloads: msgpack (with `msgpack_numpy` so
  ndarrays serialise without copy).
- On connect, server sends a metadata dict: `{policy_name, action_dim,
  execute_steps, checkpoint, compatible_benchmarks}`.
- Per request, client sends an obs dict; server returns
  `{"actions": ndarray, "server_timing": float}`.
- Health: `GET /healthz` returns 200.

The **envelope** below rides inside the obs dict on every client request.

## `obs["__meta__"]` envelope (v=1)

The benchmark-env-generator client injects this on **every** step; the
server reads `meta["benchmark"]` to dispatch the matching obs adapter and
`meta["phase"]` to short-circuit the init handshake.

```python
obs["__meta__"] = {
    "v": 1,                              # envelope schema version
    "benchmark": "<lowercase_family>",   # MUST match registry/<x>.json filename stem
    "task": "<task_id_or_suite/id>",     # benchmark-specific task identifier
    "task_description": "<lang>",        # natural-language instruction (VLA prompt)
    "phase": "init" | "step",            # init = handshake / reset; step = real inference
}
```

| Field | Required | Purpose |
|-------|----------|---------|
| `v`                | yes | Schema version. Stays at `1`; bump only for breaking changes. |
| `benchmark`        | yes | Server's primary dispatch key. Must equal the lowercase family name (e.g. `libero`, `robocasa`, `maniskill`). |
| `task`             | yes | Benchmark-specific task id. Read by server only when it needs to re-prompt a VLA on task switch within one connection. |
| `task_description` | yes when serving VLA | Free-form natural-language instruction. Empty string allowed. |
| `phase`            | yes | `"init"` on first message of each episode; `"step"` thereafter. Server short-circuits to a zero action when `phase == "init"`. |

### Invariants

- **Inject every step, not handshake-only.** A single WebSocket connection
  may span multiple `env.reset()` / task switches; the server needs to
  re-read meta on each message. Both `run_demo.py` and `run_eval.py`
  templates already do this — never strip the envelope.
- **The key `__meta__` (double underscore) is reserved.** Don't reuse it
  for anything else. Don't flatten `benchmark` / `task` to obs root —
  they alias real benchmark obs keys (e.g. LIBERO's old `task_name`)
  and have no enforced schema there.
- **Envelope is back-compatible.** `tests/test_random_policy_server.py`
  ignores `__meta__` entirely — adding it never breaks the smoke loop.
  Real policy servers (`policy-env-generator` output) do
  `meta = obs.pop("__meta__", {})` and fall back to image-key sniffing
  if the envelope is absent (legacy clients pre-2026-04 still work).

## Server dispatch flow

```
infer(obs):
    meta = obs.pop("__meta__", {})
    bench = meta.get("benchmark")
    if "action_dim" in obs and not _has_images(obs):
        return zero-action handshake     # fastest path; no model call
    model_obs, bench_or_sniff = remap_obs_to_model(obs)
                                          # branches by primary image key
                                          # OR by meta["benchmark"] when present
    actions = self._inference(...)
    actions = POSTPROCESS_DISPATCH[bench_or_sniff](actions)
    return {"actions": actions[: cfg.execute_steps]}
```

`policy-env-generator`'s renderer wires this layout automatically — see
[obs-action-mapping-guide.md](obs-action-mapping-guide.md) for the
gripper-convention diff that drives `POSTPROCESS_DISPATCH` body
generation.

## Action chunk vs single step

Driven by `model_spec.action_output.is_chunk`:

| spec | runtime |
|------|---------|
| `is_chunk: false`, `execute_steps_default: 1` | Single-step: `infer()` returns `(1, action_dim)`; broker layer bypassed. |
| `is_chunk: true`, `execute_steps_default: H` | `GeneratedPolicy.infer` returns `(H, action_dim)`; `main()` wraps in `ActionChunkBroker(action_horizon=H)`. The broker caches the chunk and slices one row per client step until drained, then queries the model again. |

The broker's `_ResetOnInit` wrapper (only present when `is_chunk=true`)
calls `broker.reset()` on every `phase=="init"` message — no stale
actions replay across episodes.

References (in `policy_websocket/examples/`):
- single step: `policy_server.py`
- chunk: `policy_server_ac.py`

## Versioning rules

- **Adding fields in v=1 is allowed** — readers must ignore unknown keys.
  Done already: `task_description` was added after the initial protocol.
- **Removing or renaming a v=1 field** requires bumping to v=2. Both ends
  read `meta["v"]`; servers should accept both versions during migration
  and strip / translate as needed.
- **Server MUST work with no envelope at all** (legacy clients): fall
  back to image-key sniffing for benchmark detection. The renderer
  emits both branches (envelope-first, sniff-fallback) automatically.

## Links

- Producer: [benchmark-env-generator SKILL.md → IL `__meta__` envelope rule](../../benchmark-env-generator/SKILL.md)
- Consumer: [policy-env-generator SKILL.md → Key Rules → Per-benchmark postprocess dispatch](../SKILL.md)
- Wire format library: [policy_websocket](https://github.com/YufengJin/policy_websocket)
