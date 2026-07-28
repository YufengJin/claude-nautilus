# Serving <POLICY>

What was generated, what contract it publishes, and the evidence that it works.
Written by the nautilus `serve-policy` skill. English only.

## Is anything talking to it

`.nautilus/serving-session.json` is the server's own record: how many clients
handshook, how many episodes they reset, how many actions it served, and the
p50/p95/max latency of serving them. It is rewritten while the run proceeds,
so it is readable during a long evaluation and survives a server killed
without a clean shutdown.

`serving.md` — this file — says what the server PROMISES. That one says what it
did. An `inferences` count of zero on a server that has been up for an hour is
a client that never arrived, which looks identical from the client side to a
policy that answered badly.

## Run it

```bash
docker compose -f docker/docker-compose.serve.yaml up -d --build
docker compose -f docker/docker-compose.serve.yaml logs      # wait for "Policy server on ws://"
```

Reach it at `ws://127.0.0.1:8000`. `GET /healthz` answers `OK`; `GET /readyz`
answers `READY` once the checkpoint is resident. Both answer while inference is
running, so a silent health endpoint means the process is wedged, not busy.

| | |
|---|---|
| Server | `scripts/policy_server.py` (generated; re-run the skill rather than hand-editing) |
| Serving record | `.nautilus/serving-session.json` — sessions, episodes, inferences and latency, rewritten as the run proceeds |
| Checkpoint | `<path or HF id, or "none released">` |
| Wire library | `policy-websocket @ git+…@<40-char SHA>` |
| Sessions | single-session: a second `hello` is refused `NOT_READY` until the first closes |

## The contract

The client declares what its environment renders; this is what the policy
demands in return. Every field is a demand the client converts to.

### Cameras

| Policy-side key | Binds to | Shape | dtype | Layout | Colour | Origin | Codec | T |
|---|---|---|---|---|---|---|---|---|
| `image` | `<client name>` | | | | | | `raw` | 1 |

### State

| Policy-side key | Binds to | dim | dtype | Slot layout | T |
|---|---|---|---|---|---|
| `state` | `<client name>` | | | | 1 |

Language: `<required | not used>`.

### Actions

| dim | horizon | dt | space | execute | merge | unnorm_key | bounds |
|---|---|---|---|---|---|---|---|
| | | | | | | | |

Returned in physical, un-normalised units. `actions[0]` is the action for the
step the observation carried, `actions[i]` for step `t + i`. Execute the first
`execute` rows, then ask again and merge the overlap with `merge`.

## Evidence

Weights: `<real | random (--random-weights)>`. Random weights verify the
contract, not the policy.

```
<paste the policy-websocket-probe output verbatim, including the exit code>
```

## Known deviations

`<anything the checkpoint needs that the contract cannot express, or "none">`
