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
| `close()` | at session teardown | no-op | to release a GPU handle |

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

Returning `""` for a source is fine; the library then refuses the handshake with
a message naming the unbound input and listing what the client offered, which is
a better error than any guess. Also available: `hello.batch`, `hello.codecs`,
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
loopback. At 224 x 224, packing raw costs 0.02 ms against JPEG's 1.09 ms to
encode, and JPEG shifts the model's input distribution away from training — a
correctness risk sold as a bandwidth saving.

`T > 1` means every array reaches `get_action` as `(B, T, ...)` with `t = 0` the
oldest frame and `t = -1` the current one. Only ask for it if the model really
consumes a window; the client then has to keep one.

## `StateSpec`

| Field | Required | Notes |
|---|---|---|
| `source` | yes | a key of `hello.state` |
| `dim` | yes | flat width |
| `dtype` | yes | usually `np.dtype("<f4")` |
| `T` | default 1 | as for cameras |
| `layout` | **write it** | ordered slots `"<name>:<width>"`, widths summing to `dim` |
| `required` | default `True` | |

`layout` is what lets a server bind an unfamiliar benchmark without a hand-written
adapter, and what lets a reader of the contract tell `("eef_pos:3",
"eef_axangle:3", "gripper:2")` from `("joint_pos:7", "gripper:1")` — both are
"an 8-vector". `references/obs-action-mapping.md` lists the common layouts.

## `LanguageSpec`

`LanguageSpec(required=True)` when the checkpoint is instruction-conditioned. If
the client declared `language: false`, the handshake then fails, which is the
correct outcome: a language-conditioned policy fed an empty instruction produces
plausible motion and a bad score.

That failure is a question, not a dead end, and it has exactly one honest answer
when the benchmark genuinely has no instruction field (ManiSkill's spec carries
`language.required=false`, `source=<NONE>`, and its envs expose no task string):
the **client** supplies one, derived from the task identity it already has — the
registered task id, or a fixed phrase per id — declares `language: true`, and
**writes the exact strings it sent next to the score**. They are part of the
protocol, not a detail: rephrasing them is a different experiment, and a reader
comparing your number to a published one needs to see them. What is never
acceptable is relaxing the server's `required=True` to make the handshake pass,
or sending `""` — both trade a failed handshake for a quietly meaningless score.

## `ActionSpec`

| Field | Required | Notes |
|---|---|---|
| `dim` | yes | `D` |
| `horizon` | yes | `H`, rows returned per call; 1 for a single-step policy |
| `dt` | yes | **seconds between rows**, i.e. `1 / control_hz` |
| `space` | yes | free-form but stable, e.g. `osc_pose_delta`, `joint_position_abs`, `joint_velocity`, `eef_delta_rpy` |
| `dtype` | default `<f4` | |
| `unnorm_key` | **write it** | the de-normalisation statistics identity in the OpenVLA sense, or `None` when the model emits physical units unconditionally |
| `low`, `high` | **write them** | `(D,)` advisory bounds in the space's own units, or `None` |
| `recommended_execute_horizon` | **write it** | leading rows the client should execute before asking again, `1..horizon` |
| `merge` | **write it** | how the client blends a new chunk with the un-executed tail |
| `layout` | when `dim` is narrow | action-side slot names, as for state |
| `name` | fixed | `"actions"` in version 1 |

`horizon` and `recommended_execute_horizon` are different numbers and both
matter. Predicting 50 rows and executing all 50 is open-loop control; predicting
50 and executing 5 is what most chunked policies were evaluated with. Take the
execution horizon from the paper or the repo's own eval script, not from
`horizon`.

**This declaration is the only place the cadence exists.** The generated
benchmark client obeys it mechanically — an integer row counter executes
exactly `min(recommended_execute_horizon, rows received)` per query — and has
no knob of its own, deliberately, so the two sides can never disagree about
how the policy is meant to be driven. To evaluate at a different cadence,
change this declaration on the server and note it; never patch the client.
The one time a client ignored this field (it hardcoded a half-chunk refetch),
a healthy pi05 checkpoint that recommended 5 of 50 rows was driven 25 steps
open-loop per query and scored 0/6.

`merge` values, all defined in closed form so two clients produce the same
trajectory:

| Value | Rule over the overlap |
|---|---|
| `latest_only` | discard the old tail |
| `average` | `0.5·old + 0.5·new` |
| `weighted_average` | `0.3·old + 0.7·new` |
| `conservative` | `0.7·old + 0.3·new` |
| `temporal_ensemble` | ACT's exponentially weighted ensemble over every prediction still covering the step, weight `exp(-0.01·i)` for a prediction `i` chunks old |

Pick `temporal_ensemble` only for a policy trained the ACT way;
`weighted_average` is the reasonable default for a chunked policy, and
`latest_only` for `horizon == 1`.

## `Capabilities` and `PolicyInfo`

```python
Capabilities(rtc=False, batch=False, reset=True, codecs=("raw",), max_inflight=1)
PolicyInfo(id="pi05_libero", checkpoint="gs://…", version="0.5.0")
```

Claim `rtc=True` only if `get_action` actually conditions on the `rtc` argument
(`rtc.prefix_actions`, `rtc.inference_delay`); the library then lets clients send
it, and a policy that accepts and ignores it produces a discontinuity at every
chunk seam. Advertise a codec only if the running process can decode it —
without `pillow`, that is `("raw",)`.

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
`"actions"` are all accepted, and the batch axis is added if absent. A chunk that
disagrees with `ActionSpec` is caught and reported as `INFER_FAILED` rather than
shipped.

## `reset(request)`

`request` carries `episode`, `task`, `seed`, `init_state_id`, `options`, `meta`,
all optional. Discard **all** episode state: cached chunks, history windows,
temporal-ensemble buffers, RNG, recurrent state. A server that does not is
silently wrong rather than broken — it replays the tail of the previous episode
into the new one, and nothing raises.

## `PolicyServer` options worth setting

| Option | Default | When to change |
|---|---|---|
| `host` | `"127.0.0.1"` | `"0.0.0.0"` only for a client on another network |
| `single_session` | `True` | `False` **only** with a policy *factory*, never a shared instance |
| `max_workers` | 1 | >1 only if the model is thread-safe |
| `request_timeout_s` | 120 | a diffusion policy that samples slowly |
| `api_token` | `None` | any non-loopback deployment |
| `debug` | `False` | leave off: a traceback on the wire leaks paths, and harnesses grep for `Traceback` |
| `legacy_metadata` | `{}` | `policy_name` and `action_dim` for pre-1.0 clients |
