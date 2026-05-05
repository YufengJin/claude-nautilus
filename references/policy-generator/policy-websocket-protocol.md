# `policy_websocket` cross-skill protocol

Shared contract between `benchmark-generator` (producer of clients —
`scripts/run_demo.py` / `scripts/run_eval.py`) and `policy-generator`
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
- On connect, the server sends a metadata dict:
  `{policy_name, action_dim, execute_steps, checkpoint, compatible_benchmarks}`.
- Health: `GET /healthz` returns 200.

| Frame shape | Verb | Server side effect |
|---|---|---|
| `{"__command__": "reset"}` | reset | `policy.reset()`; replies `{"__command__": "reset", "ok": True}` |
| `{...obs...}` (no `__command__`) | inference | `policy.infer(obs)`; replies `{"actions": ndarray, "server_timing": …}` |

The bench client triggers the reset frame via `client.reset()`. Server-side, `policy.reset()` propagates through any wrapper: an `ActionChunkBroker` clears its cached chunk (`_last_results = None`, `_cur_step = 0`) and forwards `reset()` to the inner policy.

The **`__meta__` envelope** below rides inside the obs dict on every
inference step.

## `obs["__meta__"]` envelope (v=1)

The benchmark-generator client injects this on every inference step; the
server reads `meta["benchmark"]` to dispatch the matching obs adapter.

```python
obs["__meta__"] = {
    "v": 1,                              # envelope schema version
    "benchmark": "<lowercase_family>",   # MUST match registry/<x>.json filename stem
    "task": "<task_id_or_suite/id>",     # benchmark-specific task identifier
    "task_description": "<lang>",        # natural-language instruction (VLA prompt)
    "phase": "init" | "step",            # informational hint: first frame of episode vs subsequent
}
```

| Field | Required | Purpose |
|-------|----------|---------|
| `v`                | yes | Schema version. Stays at `1`; bump only for breaking changes. |
| `benchmark`        | yes | Server's primary dispatch key. Must equal the lowercase family name (e.g. `libero`, `robocasa`, `maniskill`). |
| `task`             | yes | Benchmark-specific task id. Read by server only when it needs to re-prompt a VLA on task switch within one connection. |
| `task_description` | yes when serving VLA | Free-form natural-language instruction. Empty string allowed. |
| `phase`            | yes | `"init"` on the first frame of each episode, `"step"` thereafter. Informational. |

## `obs["__command__"]` envelope

A control frame: top-level dict whose only key is `__command__`. Bypasses `policy.infer()`.

| Verb | Server effect | Reply |
|------|---------------|-------|
| `"reset"` | `policy.reset()` (propagates through any wrapper chain) | `{"__command__": "reset", "ok": True}` |


### Invariants

- **Inject every inference step.** A single WebSocket connection may span
  multiple `env.reset()` / task switches; the server needs to re-read meta
  on each message. Both `run_demo.py` and `run_eval.py` templates already
  do this — never strip the envelope.
- **The key `__meta__` (double underscore) is reserved.** Don't reuse it
  for anything else. Don't flatten `benchmark` / `task` to obs root —
  they alias real benchmark obs keys (e.g. LIBERO's old `task_name`)
  and have no enforced schema there.
- **The key `__command__` (double underscore) is reserved.** Don't reuse it directly.
  use command functions like `client.reset()` instead.

## Server dispatch flow

```
on every recv():
    msg = unpack(frame)
    if msg.get("__command__") == "reset":
        policy.reset()                     # propagates to ActionChunkBroker, model
        send({"__command__": "reset", "ok": True})
        continue

    obs = msg
    meta = obs.pop("__meta__", {})
    bench = meta.get("benchmark")
    model_obs, bench_or_sniff = remap_obs_to_model(obs)
                                          # branches by primary image key
                                          # OR by meta["benchmark"] when present
    actions = self._inference(...)
    actions = POSTPROCESS_DISPATCH[bench_or_sniff](actions)
    send({"actions": actions[: cfg.execute_steps], "server_timing": …})
```

`policy-generator`'s renderer wires this layout automatically — see
[obs-action-mapping-guide.md](obs-action-mapping-guide.md) for the
gripper-convention diff that drives `POSTPROCESS_DISPATCH` body
generation.

## Action chunk vs single step

Driven by `model_spec.action_output.is_chunk`:

| spec | runtime |
|------|---------|
| `is_chunk: false`, `execute_steps_default: 1` | Single-step: `infer()` returns `(1, action_dim)`; broker layer bypassed. |
| `is_chunk: true`, `execute_steps_default: H` | `GeneratedPolicy.infer` returns `(H, action_dim)`; `main()` wraps in `ActionChunkBroker(action_horizon=H)`. The broker caches the chunk and slices one row per client step until drained, then queries the model again. |

When `is_chunk=true`, `client.reset()` will wire to the server's inner `ActionChunkBroker.reset()`.
It will clear the cache and forward the reset to inner policies.

References (in `policy_websocket/examples/`):
- single step: `policy_server.py`
- chunk: `policy_server_ac.py` (uses `ActionChunkBroker` `ResetOnInitPolicy` directly)
- client: `policy_client.py` (examples of `client.reset()` between episodes)

## Versioning rules

- **Adding fields in v=1 is allowed** — readers must ignore unknown keys.
  Done already: `task_description` was added after the initial protocol.
- **Removing or renaming a v=1 field** requires bumping to v=2. Both ends
  read `meta["v"]`; servers should accept both versions during migration
  and strip / translate as needed.
- **Wire-level `__command__`** is part of the `policy_websocket` library
  contract, not the envelope, and versions independently.

## Links

- Producer: [benchmark-generator SKILL.md → IL `__meta__` envelope rule](../../benchmark-generator/SKILL.md)
- Consumer: [policy-generator SKILL.md → Key Rules → Per-benchmark postprocess dispatch](../SKILL.md)
- Wire format library: [policy_websocket](https://github.com/YufengJin/policy_websocket)
