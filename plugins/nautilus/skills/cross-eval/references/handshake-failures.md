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
| `reachable: true`, `contract: null`, `dialect: "legacy"` | You reached a server that does not speak version 1. Almost always the wrong `policy-websocket` build: PyPI `policy-websocket==0.1.0` is a *different, older* protocol under the same version string. Reinstall the pinned build the other side runs on the side that is wrong. |
| `reachable: true`, `problems` names a handshake rejection | The `hello` was refused. The message carries the error code; see *Error codes* below. |
| `ping` reports `ready=false` | The server is alive but the policy is not loaded. Wait and re-probe. If it never becomes ready, the checkpoint is missing or failed to load — read the server log, do not retry blindly. |
| `reset_ok: false` with no other problem | The server accepted the session but its `reset` raised. Every episode after the first will inherit the previous one's chunk cache. Fix before running. |
| `action` present but `problems` non-empty | The round trip worked and something about it is still wrong — usually the action dimension. See *Contract mismatches* below. |

Pass `--action-dim <n>` with the dimension the benchmark's environment expects. The probe
compares it against the negotiated `action_spec.dim` and says so when they differ, which
is much cheaper than discovering it after 50 episodes of nonsense.

## Error codes

What each code and printed message means server-side is in
`skills/serve-policy/references/troubleshooting.md`. What changes when you run both ends
for a score:

- `SCHEMA_MISMATCH` — change what the *client declares and sends* to match the contract.
- `UNKNOWN_ENDPOINT`, `VERSION_MISMATCH` — version skew: one pinned `policy-websocket`
  build on both sides.
- `UNAUTHORIZED` — pass `--token` to the probe and the token to the client. Never remove
  the server's token to make a run pass.
- `NOT_READY` right after a successful probe — the probe's own session is still open; let
  it exit.
- `TIMEOUT` that repeats — raise the server's `request_timeout_s`; never shorten the run.
- Never reconnect on an error frame: the session survives it, and a reconnect throws away
  episode state the client cannot rebuild.

## Contract mismatches

Each of these yields a clean run and a quietly worse score. Read `contract.json` against
what the environment really produces; the server-side detail is in
`skills/serve-policy/references/obs-action-mapping.md` ("Where each failure comes from").

- **`origin`** — anything rendering through OpenGL (robosuite, LIBERO, RoboCasa) emits
  `"lower"`. The client declares that honestly and the library flips, once; declaring
  `"upper"` because the contract asks for `"upper"` is the bug the field exists to prevent.
- **`layout`** — `(3, 224, 224)` and `(224, 224, 3)` are both "an image" to a codec.
  Declare what the environment produces; let the contract ask for what the policy needs.
- **Binding** — `obs_spec.cameras[k].from` names the client-declared camera bound to
  policy input `k`. A `SCHEMA_MISMATCH` naming an unbound input means the client never
  declared it: add the declaration, do not rename the policy's input.
- **`state.layout`** — declare the ordered slots (`["eef_pos:3", "eef_axangle:3",
  "gripper:2"]`); a vector of the right size in the wrong order fails silently.
- **Gripper sign** — `action_spec.low`/`high` are advisory and fix no sign convention:
  LIBERO's open is `-1`, ManiSkill's `+1`. An arm that reaches correctly and never grasps
  is this.
- **`horizon` vs `dim`** — read `horizon` from the response, never from the array shape
  (a `(7, 7)` chunk is ambiguous). `actions[b][0]` is the action for the step the request
  carried; executing from another row drives the arm back through passed setpoints.
- **`language`** — when `obs_spec.language.required` is true, confirm the client sends a
  non-empty instruction. An empty one still produces plausible motion and nothing errors.

## What not to do

- Do not widen the server's spec to accept whatever the client is already sending. The
  contract encodes what the policy was trained on; loosening it converts a loud error into
  a silent accuracy loss.
- Do not skip the probe and "see if the episodes work". A contract failure produces
  identical failures on every episode and a log that never says why.
