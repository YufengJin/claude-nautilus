# Every field of the contract

Read before filling `spec()`. Everything here is the server side of the
`policy-websocket` protocol version 1; `PROTOCOL.md` in that package is
normative if the two ever disagree.

Import surface, all from `policy_websocket`:

```python
from policy_websocket import (ActionSpec, BasePolicy, CameraSpec, Capabilities,
                              ClientHello, LanguageSpec, Observation, ObsSpec,
                              PolicyInfo, PolicyServer, ResetRequest, StateSpec)
```

## The shape of a policy

`BasePolicy` requires exactly one of `get_action` or `infer`; overriding neither
is a `TypeError` at class-definition time. Write `get_action`. The other four
hooks have defaults, and three of them should still be written:

| Hook | Called | Default | Write it? |
|---|---|---|---|
| `spec(hello) -> (ObsSpec, ActionSpec)` | once per session, before any observation | raises | **always** |
| `get_action(obs, *, rtc, options, meta)` | once per step, on a worker thread | delegates to `infer` | **always** |
| `info() -> PolicyInfo` | once per session | `PolicyInfo(id=<class name>)` | **always**: it is what names the checkpoint in the run record |
| `capabilities() -> Capabilities` | once per session | claims nothing | when the policy really supports rtc, batching or a codec |
| `reset(request) -> Mapping` | at every episode boundary | no-op | whenever the policy holds any episode state |
| `close()` | at session end for a factory's policy, at server stop for a shared instance | no-op | to release a GPU handle |

Everything runs on a worker thread, never on the socket's event loop, so
blocking on the GPU inside `get_action` is expected and safe.

## `spec(hello)` — reading the client's offer

`hello` is a `ClientHello`. The two fields worth reading are `hello.cameras` and
`hello.state`, maps of the client's *own* names to declarations
(`shape`, `dtype`, `layout`, `color`, `origin` for cameras; `dim`, `dtype`,
`layout` for state). Bind against them, so the benchmark keeps its own naming:

```python
source=first_of(hello.cameras, "image", "agentview_image", "rgb")
```

With `""` for a source, the library tries the policy-side key as the client's
name; if the client did not declare that either, a required input is refused by
name, with what the client offered. Also available: `hello.batch`, `hello.codecs`,
`hello.language`, `hello.control_hz`, `hello.capabilities`, `hello.meta`.

`spec()` is called once per session and the result is frozen for its lifetime.
`get_spec` returns the identical object; `reset` never renegotiates.

## `CameraSpec` — one per camera the model reads

Keys of `ObsSpec.cameras` are **policy-side** names, i.e. what travels on the
wire. `source` is the client-side name that binds to it, and the client applies
the rename before sending.

| Field | Required | Values |
|---|---|---|
| `source` | yes | a key of `hello.cameras` |
| `shape` | yes | rank-3 tuple, in `layout` order |
| `dtype` | yes | `np.dtype`; kinds `b i u f` only |
| `layout` | yes | `"HWC"` or `"CHW"` |
| `color` | yes | `"rgb"`, `"bgr"`, `"gray"`, `"depth16"` |
| `origin` | yes | `"upper"` (row 0 is the top) or `"lower"` (OpenGL) |
| `codec` | default `"raw"` | `"raw"`, `"jpeg"`, `"png"` |
| `T` | default 1 | temporal window; `> 1` means history-conditioned |
| `quality` | jpeg only | 1–100, default 90 |
| `required` | default `True` | `False` lets the client omit the key |
| `units` | depth only | e.g. `"mm"` |
| `intrinsic_cv`, `extrinsic_cv` | no | `(3,3)` / `(4,4)`, for 3D policies |

Constraints the library enforces: `rgb`/`bgr` need `C == 3` and `uint8`; `gray`
needs `C == 1` and `uint8`; `depth16` needs `C == 1` and a 16-bit integer dtype,
and `jpeg` with `depth16` is refused in both directions.

Leave `codec="raw"` unless a camera is above roughly 480p *and* the link is not
loopback. JPEG changes the pixels the model receives.

`T > 1` means every array reaches `get_action` as `(B, T, ...)` with `t = 0` the
oldest frame and `t = -1` the current one. Only ask for it if the model really
consumes a window. The generated benchmark client sends the last T observations
of the current episode; until the episode has T, its first observation fills the
oldest places.

## `StateSpec`

| Field | Required | Notes |
|---|---|---|
| `source` | yes | a key of `hello.state` |
| `dim` | yes | flat width |
| `dtype` | yes | usually `np.dtype("<f4")` |
| `T` | default 1 | as for cameras |
| `layout` | **write it** | ordered slots `"<name>:<width>"`, widths summing to `dim` |
| `required` | default `True`; **keep it** | a missing key is refused as `SCHEMA_MISMATCH`, never zero-filled in `get_action` |

`layout` is what tells `("eef_pos:3", "eef_axangle:3", "gripper:2")` from
`("joint_pos:7", "gripper:1")`, both "an 8-vector";
`references/obs-action-mapping.md` says how to name the slots.

## `LanguageSpec`

`LanguageSpec(required=True)` when the checkpoint is instruction-conditioned. If
the client declared `language: false`, the handshake then fails, which is the
correct outcome.

For a benchmark with no instruction field, the **client** supplies one, derived
from the task identity it already has (the registered task id, or a fixed phrase
per id), declares `language: true`, and **writes the exact strings it sent next
to the score**: they are part of the protocol, and rephrasing them is a different
experiment. Never relax the server's `required=True` to make the handshake pass,
and never send `""`.

## `ActionSpec`

| Field | Required | Notes |
|---|---|---|
| `dim` | yes | `D` |
| `horizon` | yes | `H`, rows returned per call; 1 for a single-step policy |
| `dt` | yes | **seconds between rows**, i.e. `1 / control_hz` |
| `space` | yes | free-form but stable, e.g. `osc_pose_delta`, `joint_position_abs`, `joint_velocity`, `eef_delta_rpy` |
| `dtype` | default `<f4` | |
| `unnorm_key` | **write it** | the de-normalisation statistics identity in the OpenVLA sense, or `None` when the model emits physical units unconditionally |
| `low`, `high` | **write them** | `(D,)` advisory bounds in the units of `layout`: the training data's range where its statistics state one, `None` only where none does |
| `recommended_execute_horizon` | **write it** | leading rows the client should execute before asking again, `1..horizon` |
| `merge` | **write it** | how the client blends a new chunk with the un-executed tail |
| `layout` | **write it** | ordered slots, as for state, each naming its unit: `references/obs-action-mapping.md`, *Actions* |
| `name` | fixed | `"actions"` in version 1 |

`horizon` and `recommended_execute_horizon` are different numbers. Take the
execution horizon the method was evaluated with from the paper or the repo's own
eval script, not from `horizon`. Where neither states one, the default is 1.

**This declaration is the only place the cadence exists.** The generated
benchmark client executes exactly `min(recommended_execute_horizon, rows
received)` rows per query and has no knob of its own, so the two sides cannot
disagree. To evaluate at a different cadence, change this declaration on the
server and note it; never patch the client.

`merge` values, all defined in closed form so two clients produce the same
trajectory:

| Value | Rule over the overlap |
|---|---|
| `latest_only` | discard the old tail |
| `average` | `0.5·old + 0.5·new` |
| `weighted_average` | `0.3·old + 0.7·new` |
| `conservative` | `0.7·old + 0.3·new` |
| `temporal_ensemble` | ACT's exponentially weighted ensemble over every prediction still covering the step, weight `exp(-0.01·i)` for a prediction `i` chunks old |

Take the method's own rule, and `temporal_ensemble` only for a policy trained the
ACT way. Where no source states one, the default is `weighted_average` for a
chunked policy and `latest_only` for `horizon == 1`.

## `Capabilities` and `PolicyInfo`

```python
Capabilities(rtc=False, batch=False, reset=True, codecs=("raw",), max_inflight=1)
PolicyInfo(id="pi05_libero", checkpoint="gs://…", version="0.5.0")
```

Claim `rtc=True` only if `get_action` actually conditions on the `rtc` argument
(`rtc.prefix_actions`, `rtc.inference_delay`); the library then lets clients send
it. Advertise a codec only if the running process can decode it.

## Inside `get_action`

`obs` is an `Observation`. Every array carries the leading `(B, T)` axes even
when both are 1, so there is never a branch on batching or history:

| | |
|---|---|
| `obs.frame("image")` | `(H, W, C)` for environment 0, most recent step |
| `obs.images["image"]` | full `(B, T, H, W, C)` |
| `obs.state["state"]` | `(B, T, dim)` |
| `obs.task()` | instruction string for environment 0, `""` if none |
| `obs.is_valid("wrist_image")` | `False` means padding, not a black scene |
| `obs.t`, `obs.stamp_ns` | step index within the episode, client capture clock |
| `obs.meta` | the harness envelope, forwarded verbatim |

It has already been validated against the contract, so do not re-check shapes,
probe for keys, or detect which benchmark sent it. Return `(H, D)` or
`(B, H, D)` float32 — a bare array, an `ActionChunk`, or a mapping with
`"actions"` are all accepted, and the batch axis is added if absent. The library
refuses a wrong batch or `dim` as `INFER_FAILED`; it does not compare the row
count with `ActionSpec.horizon`.

## `reset(request)`

`request` carries `episode`, `task`, `seed`, `init_state_id`, `options`, `meta`,
all optional. Discard **all** episode state: cached chunks, history windows,
temporal-ensemble buffers, RNG, recurrent state.

## `PolicyServer` options worth setting

| Option | Default | When to change |
|---|---|---|
| `host` | `"127.0.0.1"` | `"0.0.0.0"` only for a client on another network |
| `single_session` | `True` | `False` **only** with a policy *factory*, a zero-argument callable returning a fresh policy per session, never a shared instance |
| `max_workers` | 1 | >1 only if the model is thread-safe |
| `request_timeout_s` | 120 | the deadline on one policy call, when measured inference on the intended device needs longer |
| `api_token` | `None` | any non-loopback deployment |
| `debug` | `False` | `True` only while diagnosing, then off again: it puts tracebacks, and the paths in them, on the wire. With it off the wire carries `traceback: null` and the log only the exception's type and message |
| `legacy_metadata` | `{}` | `policy_name` and `action_dim` for pre-1.0 clients |

## Error codes

The enum is closed; anything else on the wire is itself a protocol violation. An
error frame leaves the session and its contract valid, so never reconnect to get
past one: that discards episode state the client cannot rebuild. Only the third
failed authentication closes the connection. A rejected observation never reaches
the policy; it costs one step, not the run.

| Code | Asserts | Retryable |
|---|---|---|
| `SCHEMA_MISMATCH` | A malformed request, or one that disagrees with the contract: an unbound required input, required language the client declared it lacks, an unsupported batch, a missing key, a wrong descriptor (shape, dtype, layout, colour, origin, codec or `T`), or an unknown or stale session | no |
| `UNKNOWN_ENDPOINT` | The endpoint is outside the six | no |
| `VERSION_MISMATCH` | The two `[v_min, v_max]` ranges do not overlap, or a post-handshake frame carries the wrong `v`. Features are discovered through `supports.*`, never by comparing versions | no |
| `UNAUTHORIZED` | The server has an `api_token`, and neither this request nor the connection's `Authorization` header carried it | no |
| `INFER_FAILED` | Policy code raised, or returned a chunk whose rank, batch or `dim` breaks the contract, or a reply that cannot be encoded. The message names the endpoint when a call raised | no |
| `NOT_READY` | No session on this connection yet, a single-session server already holds one, `max_inflight` is reached, `spec()` raised `NotImplementedError`, or the server is stopping | yes, with backoff |
| `TIMEOUT` | One policy call exceeded `request_timeout_s`. It keeps running and holds its slot until it returns | yes |
