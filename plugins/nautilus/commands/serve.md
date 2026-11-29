---
description: "Expose a policy checkpoint as a running policy-websocket inference server, with the adapter to its native observation and action format."
argument-hint: "<policy repo path>"
disable-model-invocation: true
---
# /nautilus:serve

Turn the policy repository named in `$ARGUMENTS` into a running policy-websocket server.
Resolve `$ARGUMENTS` from disk as `nautilus-router` says; an argument that is not in the
expected shape is never a reason to stop.

Then load the `serve-policy` skill and work it end to end against that path.

The server is benchmark-agnostic: it binds to whatever the client declares in the handshake,
so no benchmark needs naming here. Scoring a policy against a benchmark is `/nautilus:eval`.
