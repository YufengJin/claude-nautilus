# Policy Server Contract

What the generated `scripts/policy_server.py` is, what it expects from
clients, and what the model must satisfy. Companion read-only doc to
`SKILL.md`. If you find yourself disagreeing with a rule below, it's a
sign the model spec needs editing — not the template.

## Wire format (inherited from `policy_websocket`)

- Transport: WebSocket; payloads: msgpack (with `msgpack_numpy` for arrays).
- On connect, server sends a metadata dict (`policy_name`, `action_dim`,
  `execute_steps`, `checkpoint`, `compatible_benchmarks`).
- Per request, client sends an obs dict; server returns `{"actions":
  ndarray, "server_timing": float}`.
- Health: `GET /healthz` returns 200.

## BasePolicy (the only shape you must satisfy)

```python
class BasePolicy(abc.ABC):
    @abc.abstractmethod
    def infer(self, obs: Dict) -> Dict: ...
    def reset(self) -> None: pass
```

The generated `GeneratedPolicy` implements both. `infer` accepts:

- **Init handshake** — obs has `action_dim` (and optionally
  `action_low`/`action_high`/`task_description`) but **no** image keys.
  Server returns a zero-action of shape `(action_dim,)`. No model call.
- **Step** — obs has at least one image key matching one of the
  compatible benchmarks. Server runs `remap_obs_to_model` →
  `self._inference(...)` → `postprocess_action_for_env` → returns
  `{"actions": (T?, action_dim) ndarray}`.

## Action chunk vs single step

Driven by `action_output.is_chunk` in the model spec.

| spec | runtime behavior |
|------|------------------|
| `is_chunk: false`, `execute_steps_default: 1` | Single-step: `infer()` returns shape `(1, action_dim)` and the broker layer is bypassed. |
| `is_chunk: true`, `execute_steps_default: H` | `GeneratedPolicy.infer` returns `(H, action_dim)`; `main()` wraps in `ActionChunkBroker(action_horizon=H)` so the client sees one row per call until the chunk drains, then the next chunk is queried. |

The `_ResetOnInit` wrapper (only present when `is_chunk: true`) calls
`broker.reset()` whenever the init handshake arrives — guaranteeing the
broker doesn't replay stale actions across episodes.

References for both flavors:
- single step: `policy_websocket/examples/policy_server.py`
- chunk: `policy_websocket/examples/policy_server_ac.py`

## Obs format detection

`remap_obs_to_model` chains `if <primary_key> in obs: return
prepare_obs_from_<bench>(obs)`, where `<primary_key>` is whichever obs
key the benchmark spec tagged as `kind: image_primary`. This keeps
detection cheap (one membership test per branch) and eliminates the
need for a benchmark-name field on the wire.

If the client sends an obs dict that matches **no** primary key, the
server raises `ValueError` with the list of compatible formats — the
client surfaces this to the user verbatim.

## Action postprocess

`postprocess_action_for_env` is **shared across compatible benchmarks**.
The renderer picks normalize / invert based on the convention diff
between model and benchmark gripper specs. The decision table:

| model gripper | benchmark gripper | normalize | invert |
|---------------|-------------------|-----------|--------|
| `open=1, close=0` (model emits [0,1]) | `open=-1, close=1` (robosuite OSC_POSE) | yes | yes |
| `open=1, close=-1` (model emits [-1,1]) | `open=-1, close=1` | no | yes |
| `open=1, close=-1` | `open=1, close=-1` | no | no |

Disagreement across compatible benchmarks → renderer hard-fails. v1 of
this skill does not produce per-benchmark postprocess code.

## What the model must guarantee

- `inference_entry.callable(cfg, *init_helpers, model_obs)` returns
  either a 1-D `ndarray` of shape `(action_dim,)` or a 2-D `ndarray` of
  shape `(T, action_dim)` (when `is_chunk: true`). Anything else is
  reshape-cast to 2-D in `GeneratedPolicy.infer`.
- The init helpers in `inference_entry.init_callables` are callable as
  `helper(cfg)`. If the upstream signature differs, wrap it in a tiny
  shim or update the spec.
- `expected_obs.proprio_state` (if declared) is consumable as
  `np.float64` and matches the layout the inference function expects
  (e.g. for OpenVLA: `[eef_pos(3), axis_angle(3), gripper(2)]`).

## What the client (benchmark eval) must guarantee

- Sends one of the obs formats listed in `compatible_benchmarks`.
- Honors the metadata `action_dim` — its env's `action_space.shape[0]`
  must match. The client's handshake guard rejects mismatches.
- For chunked servers (`execute_steps > 1`), uses `policy_websocket`'s
  `ActionChunkBroker` on the client side as well **OR** queries the
  server every step and lets the broker handle slicing transparently —
  both work because the broker layer is on the server.
