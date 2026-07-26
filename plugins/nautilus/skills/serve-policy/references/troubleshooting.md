# When the probe or the server fails

Keyed by what is printed. Find the literal text, apply the fix, re-run the probe;
the exit code is the contract for "fixed".

An error frame never closes the connection, so a failing probe step leaves the
session, its contract and the policy state intact. Reconnecting is not a repair.

## The probe never connects

```
unreachable: ... Check the server is running and the port is right.
```

In order: is the container up (`docker compose ... ps`); did the process reach
`Policy server on ws://` in the logs, or die during the checkpoint load; is the
probe talking to the address the server bound. `PolicyServer` binds `127.0.0.1`
deliberately. Under `network_mode: host` that is reachable from the host and
from any other host-networked container; from a bridge-networked client, set
`HOST=0.0.0.0` and understand that this exposes the port.

`GET /healthz` returning `OK` while the probe hangs means the process is alive
and inference is wedged, not that the port is wrong. Both health paths answer
within milliseconds even mid-inference, so silence from them is diagnostic.

## The handshake fails

```
schema mismatch: state 'state' (from='proprio') is not among the state keys
the client declared: ['qpos']
```

The policy's `source` names a buffer the client does not have. Either the probe
was invoked with the wrong `--camera` / `--state` names, or `first_of(...)` in
`spec()` is missing the alias this benchmark uses. The message lists exactly what
was offered; add that name to the alias tuple rather than renaming the client.

```
server not ready (retryable): the served policy declares no spec(): ...
```

`spec()` was left unimplemented, or it raised. A `NotImplementedError` from
`spec()` is reported as `NOT_READY`, not as a crash.

```
server not ready (retryable): single-session server: another session is
active; retry when it ends
```

Something else already holds the session — often an earlier probe that was
interrupted before `close`, or a benchmark client left running. Wait, or restart
the service. Serving several sessions at once requires passing a policy
*factory* to `PolicyServer` (a zero-argument callable returning a fresh policy),
never a shared instance: sharing a chunk cache across sessions corrupts both
silently.

```
protocol version mismatch: ...
```

The two ends were built against different protocol majors. Check the pinned SHA
in the Dockerfile against the one the client image installed. Feature discovery
is `supports.*`, never a version comparison.

```
unauthorized: ... pass --token.
```

The server was started with `api_token`. Every request carries it, not just the
handshake.

## The handshake succeeds and `get_action` fails

```
SCHEMA_MISMATCH: camera 'image': expected (224,224,3) HWC uint8 origin=upper,
got (3,224,224) CHW
```

The message names the key and both descriptors. It is the *client* that must
conform, so the question is whether the contract is right: if the model really
reads CHW, change `CameraSpec.layout` and re-run. Do not transpose inside
`get_action` to make the error go away — that hides the mismatch from every
future client.

```
INFER_FAILED: ...
```

The observation was well formed and accepted; the policy itself raised, or
returned a chunk that violates `ActionSpec`. Read the container logs for the
traceback: it is deliberately not on the wire. The usual causes, in order of
frequency:

| Symptom in the log | Cause |
|---|---|
| `ModuleNotFoundError` / `ImportError` | The entry point's import path is wrong, or the directory is hyphenated and therefore not importable. Confirm with `python -c "from <module> import <callable>"` *inside* the container |
| `FileNotFoundError` on the checkpoint | Not downloaded, or the model cache is not mounted in the serve compose the way it is in the headless one |
| `CUDA out of memory` | Nothing to do with the protocol; the batch or the model does not fit |
| `ValueError: could not broadcast` inside the model | The state slice handed to it is the wrong width — check `StateSpec.layout` against what the model destructures |
| shape assertion from the library | `get_action` returned `(D, H)`, or `horizon` rows where `ActionSpec.horizon` says otherwise |

`INFER_FAILED` is deliberately not retryable: a model that raised on this
observation raises on it again.

```
TIMEOUT
```

The policy call exceeded `request_timeout_s` (120 s by default). Raise it for a
diffusion policy that samples slowly, but first confirm the model is not on CPU.

## It all passes and the run is still wrong

The probe proves the wire, not the policy. Go to
`references/obs-action-mapping.md`, "Where each failure comes from". Do not
adjust anything about scoring to compensate — a wrong result reported is a
usable result.

## Things that are not failures

- **A `NOT_READY` while the checkpoint loads.** Retryable by design; back off and
  try again.
- **A rejected observation mid-run.** Costs one step, not the run.
- **`error.traceback: null` on the wire.** Deliberate. Tracebacks leak
  filesystem paths to anyone who can open a socket, and harnesses grep
  transcripts for the string `Traceback`. Read them in the container logs, or
  start the server with `debug=True` while diagnosing and turn it off again.
