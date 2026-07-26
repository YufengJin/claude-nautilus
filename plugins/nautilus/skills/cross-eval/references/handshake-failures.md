# When the two sides will not talk

Read this when `policy-websocket-probe` exits non-zero, or when the client connects but
every episode fails the same way. Both mean the two ends disagree about the contract, and
the contract is where to look — not the policy weights.

## Reading the probe

`policy-websocket-probe --addr <host>:<port> --json` emits `ok`, `reachable`, `dialect`,
`protocol`, `contract`, `metadata`, `ping_ms`, `connect_ms`, `reset_ok`, `action` and
`problems`. Work down this list; each row is a different fault with a different fix.

| Observation | What it means |
|---|---|
| `reachable: false` | Nothing accepted the TCP connection or the WebSocket upgrade. The server is not up, is on another port, or bound a loopback the client cannot reach. Check the server's own log first — the process usually died during model load. |
| `reachable: true`, `contract: null`, `dialect: "legacy"` | You reached a server that does not speak version 1. Almost always the wrong `policy-websocket` build: PyPI `policy-websocket==0.1.0` is a *different, older* protocol under the same version string. Reinstall from the pinned git SHA on the side that is wrong. |
| `reachable: true`, `problems` names a handshake rejection | The `hello` was refused. The message carries the error code; find it in the table below. |
| `ping` reports `ready=false` | The server is alive but the policy is not loaded. Wait and re-probe. If it never becomes ready, the checkpoint is missing or failed to load — read the server log, do not retry blindly. |
| `reset_ok: false` with no other problem | The server accepted the session but its `reset` raised. Every episode after the first will inherit the previous one's chunk cache. Fix before running. |
| `action` present but `problems` non-empty | The round trip worked and something about it is still wrong — usually the action dimension. Read the entry below. |

Pass `--action-dim <n>` with the dimension the benchmark's environment expects. The probe
compares it against the negotiated `action_spec.dim` and says so when they differ, which
is much cheaper than discovering it after 50 episodes of nonsense.

## The seven error codes

The enum is closed. Anything else on the wire is itself a protocol violation.

| Code | Cause here | Fix |
|---|---|---|
| `SCHEMA_MISMATCH` | The observation does not match the negotiated contract: wrong shape, dtype, layout, colour, origin, codec, batch or `T`; a missing required key; a plain array under a camera key; an unknown or stale session. | The message names the key and both descriptors. Change what the *client declares and sends* to match the contract. Do not relax the server's spec to accept what the client happens to send. |
| `UNKNOWN_ENDPOINT` | The peer sent an endpoint outside the six. Almost always a version skew between the two installs. | Align the `policy-websocket` commit on both sides. |
| `VERSION_MISMATCH` | No overlap between the client's `[v_min, v_max]` and the server's range, or a post-handshake frame carrying the wrong `v`. | Same fix: one pinned commit on both sides. |
| `UNAUTHORIZED` | The server was configured with a bearer token and the client sent none or the wrong one. | Supply `--token` to the probe and the token to the client. Never remove the server's token to make a run pass. |
| `INFER_FAILED` | The observation was accepted; the policy itself raised, or returned a chunk that violates `action_spec`. | A server-side fault. Read the server log. Not retryable — the same observation will raise again. |
| `NOT_READY` | Model still loading; or a single-session server already has a session; or `max_inflight` is exceeded. | Retryable with backoff. If it persists right after a successful probe, the probe's own session is still open — let it exit. |
| `TIMEOUT` | The server abandoned the policy call after `limits.request_timeout_s`. | Retryable. If it repeats, inference is genuinely slower than the limit; raise the server's limit rather than shortening the run. |

An error frame never closes the connection and never invalidates the session. A client
that reconnects on an error throws away episode state it cannot rebuild.

## Contract mismatches, in the order they actually happen

**`origin`.** robosuite, LIBERO, RoboCasa and anything else rendering through OpenGL emit
**bottom-up** frames (`origin: "lower"`). Checkpoints trained on ordinary image data
expect `"upper"`. Declaring `origin` honestly on the client is what lets the contract
demand the flip and the library perform it, once, in tested code. Declaring `"upper"`
because the contract asks for `"upper"` is the bug this field exists to prevent — it
produces a clean run and a quietly worse score.

**`layout`.** `(3, 224, 224)` and `(224, 224, 3)` are both "an image" to a codec. openpi
itself is internally inconsistent (CHW for ALOHA, HWC for DROID and LIBERO). Declare what
the environment produces; let the contract ask for what the policy needs.

**Binding.** `obs_spec.cameras[k].from` (`source` in the Python API) names the
*client-declared* camera that binds to policy input `k`. The client applies the rename, so
what travels on the wire wears the policy's names. A `SCHEMA_MISMATCH` naming an unbound
input means the client never declared a camera the server could bind — the message lists
what was offered. Add the declaration; do not rename the policy's input.

**`state.layout`.** Declaring the ordered component slots (`["eef_pos:3",
"eef_axangle:3", "gripper:2"]`) is what lets a server bind a policy to an unfamiliar
benchmark without a hand-written adapter. An 8-D vector that is "the right size" and the
wrong order fails silently.

**Gripper sign.** `action_spec.low`/`high` are advisory bounds, not a promise the server
clipped, and they do not fix sign conventions. LIBERO's open is `-1`, ManiSkill's is `+1`.
A run where the arm reaches correctly and never grasps is this.

**`horizon` vs `dim`.** Both are small integers and a `(7, 7)` chunk is ambiguous. The
response carries `horizon` explicitly; a client that infers it from the array shape is
wrong half the time. `actions[b][0]` is the action for the step `t` that the request
carried — a client that executes from the wrong row drives the arm back through setpoints
it has already passed.

**`language`.** If `obs_spec.language.required` is true, every `get_action` must carry the
task string, or the task given at `reset` must still apply. A language-conditioned policy
prompted with the empty string still produces finite actions and a plausible-looking
trajectory; nothing errors. Check the probe's contract for `language.required` and confirm
the client is sending a non-empty instruction.

## What not to do

- Do not read the repo's own websocket client to work out compatibility. Both ends use
  `policy-websocket`; that is what makes interoperability testable.
- Do not widen the server's spec to accept whatever the client is already sending. The
  contract encodes what the policy was trained on; loosening it converts a loud error into
  a silent accuracy loss.
- Do not skip the probe and "see if the episodes work". A contract failure produces
  identical failures on every episode and a log that never says why.
