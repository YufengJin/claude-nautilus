# Serving <POLICY>

What was generated, what contract it publishes, and the evidence that it works.
Written by the nautilus `serve-policy` skill. English only.

## Run it

```bash
docker compose -p <name>-serve -f docker/docker-compose.serve.yaml up -d --build
docker compose -p <name>-serve -f docker/docker-compose.serve.yaml logs      # wait for "Policy server on ws://"
```

Reach it at `ws://127.0.0.1:8000`. `GET /healthz` answers `OK`; `GET /readyz`
answers `READY` once the checkpoint is resident. Both answer while inference is
running, so a silent health endpoint means the process is wedged, not busy.

| | |
|---|---|
| Server | `scripts/policy_server.py` (generated; re-run the skill rather than hand-editing) |
| Serving record | `.nautilus/serving-session.json` — what the server actually did: sessions, episodes, inferences and latency, rewritten as the run proceeds. Zero inferences after an hour up is a client that never arrived |
| Checkpoint | `<path or HF id, or "none released">` |
| Wire library | `<vendored wheel docker/wheels/policy_websocket-….whl, or git+…@<40-char SHA>>` |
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
