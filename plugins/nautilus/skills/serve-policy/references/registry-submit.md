# Publishing a policy server image

Read only when the user asks to publish: it pushes an image to a registry other
people pull from.

## There is no policy registry

The nautilus registry indexes benchmarks only (`plugins/nautilus/mcp/README.md`).
Compatibility is decided per connection by the handshake, not by a stored list.
Publishing means pushing an image.

## Before pushing

Every one of these is a hard stop.

| Check | Stop if |
|---|---|
| The probe passed | `policy-websocket-probe` has not been run against this exact image, or exited non-zero |
| The criteria hold | `serving.md` records a failed acceptance criterion |
| The weights are real | The server was verified only with `--random-weights`. Say so in the tag and the README, or do not publish |
| The weights are fetchable | The image expects a checkpoint that is neither baked in nor documented as a download |
| The contract is honest | `spec()` still carries a `TODO(nautilus)`, a `{{…}}` or an `<UNKNOWN…>`. Run `scripts/check_policy_server.py` |
| The transport is pinned | The Dockerfile installs `policy-websocket` other than as `assets/Dockerfile.serve.snippet` prescribes: the vendored wheel, or a 40-character SHA |
| The name is free | The tag already exists on the registry and you would be overwriting somebody's image |
| The user asked | Publishing was inferred from "finish up" rather than requested |

## Pushing

```bash
docker tag <local-image> <hub-user>/<policy>-serve:<version>
docker push <hub-user>/<policy>-serve:<version>
docker manifest inspect <hub-user>/<policy>-serve:<version> \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["config"]["digest"])'
```

Use a version, not `latest`: the recorded tag must keep naming the same weights
and adapter.

## Recording it

`<repo>/.nautilus/serving.md` is where a reader finds out what was published. Add
to what step 6 already wrote: the pushed tag, the digest printed above, and
whether the probe ran against real weights or random ones.

If what is being published is a **benchmark** rather than a policy, that does
have a registry: see `plugins/nautilus/mcp/README.md` and
`skills/package-benchmark/references/registry.md`.
