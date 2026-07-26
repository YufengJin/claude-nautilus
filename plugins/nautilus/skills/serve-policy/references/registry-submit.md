# Publishing a policy server image

Read only when the user asks to publish. Publishing pushes an image to a
registry other people pull from; it is not a tidy-up step at the end of a
session.

## There is no policy registry

The nautilus registry indexes benchmarks. Its policy half was removed: the data
file held the literal text `policies: []` for its entire life, so
`list_policies` returned zero rows and `lookup_policy` returned "not found" for
every input ever passed to it. `plugins/nautilus/mcp/README.md` records why it
was removed rather than filled.

The part of it that mattered is now done better elsewhere. `list_policies`
filtered on a hand-maintained `compatible_benchmarks` list, which was always a
prediction. Under the handshake the server states its contract, the client
states its observations, and the negotiation decides compatibility for that
connection — a measured answer per pairing rather than a guess stored once.

So there is no `registry_submit.py --kind policy` and nothing to verify. What
remains is publishing an image, which is ordinary Docker work with a few things
worth getting right.

## Before pushing

Every one of these is a hard stop. A published image that fails any of them
costs somebody else a debugging session.

| Check | Stop if |
|---|---|
| The probe passed | `policy-websocket-probe` has not been run against this exact image, or exited non-zero |
| The weights are real | The server was verified only with `--random-weights`. Say so in the tag and the README, or do not publish |
| The weights are fetchable | The image expects a checkpoint that is neither baked in nor documented as a download |
| The contract is honest | `spec()` still carries a `TODO(nautilus)`, a `{{…}}` or an `<UNKNOWN…>`. Run `scripts/check_policy_server.py` |
| The transport is pinned | The Dockerfile installs `policy-websocket` from an unpinned ref |
| The name is free | The tag already exists on the registry and you would be overwriting somebody's image |
| The user asked | Publishing was inferred from "finish up" rather than requested |

## Pushing

```bash
docker tag <local-image> <hub-user>/<policy>-serve:<version>
docker push <hub-user>/<policy>-serve:<version>
docker manifest inspect <hub-user>/<policy>-serve:<version> \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["config"]["digest"])'
```

Use a version, not `latest`. A policy server's behaviour is its weights plus its
adapter and both change; `latest` makes a run unreproducible for anyone who
recorded only the tag.

## Recording it

`<repo>/.nautilus/serving.md` is where a reader finds out what was published. Add
to what step 6 already wrote: the pushed tag, the digest printed above, and
whether the probe ran against real weights or random ones. That file plus the
digest is enough to reproduce the run — more than a registry row would have
carried.

If what is being published is a **benchmark** rather than a policy, that does
have a registry: see `plugins/nautilus/mcp/README.md` and
`skills/package-benchmark/references/registry.md`.
