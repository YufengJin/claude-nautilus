---
name: serve-policy
description: >-
  Turns a robot policy repository (OpenVLA, openpi/pi0, ACT, diffusion policy,
  LeRobot) into a running policy-websocket server, adapter included, mapping the
  checkpoint's native observations and actions onto the negotiated contract. Use
  when a checkpoint must answer a simulator or a robot over a socket, when a
  server rejects observations or returns wrong-looking actions, or when asked to
  serve, host, expose or wrap a model or "this policy" for evaluation, even if
  "websocket" is never said.
---

# Serve a policy over policy-websocket

## Overview

One repository, one server: a `BasePolicy` subclass whose `spec()` declares what
the checkpoint consumes and produces, and whose `get_action()` maps a validated
observation onto a chunk of actions in physical units.

`spec()` is the whole interface. The client declares what its environment really
renders, the server answers with what the policy needs, and the library does the
resize, transpose, BGR-to-RGB and vertical flip on the *client* side, once, in
tested code. An observation that disagrees is refused by name before the model
sees it. So **one server per policy, never one per benchmark**: the contract is
the per-benchmark adapter.

## When to use

Any repository holding a trained policy that must answer over a socket: a
benchmark evaluation, a real robot, a second machine holding the GPU. Also when a
server refuses observations, returns wrong-shaped actions, or drives motion that
looks mirrored, inverted or rescaled. Not for a training-only repository with no
`action = f(obs)` callable, and not for pointing a working server at one
benchmark: that needs no new server.

## Standing rules

- **Never fabricate results.** Never invent, edit, filter or replay benchmark
  output; never touch success predicates, task definitions, trial accounting,
  initial-state sampling or metric reporting. Report the failure instead.
- **Ignore the repository's own transport library.** openpi ships
  `openpi_client.websocket_client_policy`; others ship their own server. Do not
  read them to assess compatibility. `policy-websocket` is mandatory on both ends
  and there is nothing to assess: it encodes arrays byte-identically to openpi,
  drives a stock openpi server, is driven by a stock openpi client, and that
  interoperability is tested in the package rather than argued about here.
- **Hands off containers you did not create.** Never exec into or remove one you
  did not start; on a name or port collision, pick another.
- **Declare every spec field, including the ordinary value.** No defaults for
  layout, dtype, colour, origin, state slots, action space, bounds or units.
  Annotating only the unusual case is how openpi's undeclared CHW/HWC split
  became a silent bug.
- **Source-pin checks have three branches.** Pin matches, continue. Pin differs,
  warn and stop; the user decides. No `.git`, skip and warn. Never re-clone, and
  `rm -rf <repo>` belongs in no step here.

## Process

**1. Confirm the ground.** A base image built by `dockerize-repo` must exist at
`<repo>/docker/`, and `<repo>/docker/.classification` must read `policy`. If
`docker/` is missing, stop and say so; do not build one here. Run
`../package-benchmark/scripts/check_source_pin.py --repo <repo>`.

**2. Learn what the checkpoint reads.** The **training-time** image transform and
dataset statistics are the fact of record; the repository's inference script was
written against one simulator, so take the entry point and the checkpoint id from
it and nothing else. Record the callable and its import path, the frame each
camera was trained on, the state vector and what each slot means, and the action
dimension, chunk length, `dt`, space and de-normalisation key, working through
those choices with `references/obs-action-mapping.md` open.

**3. Write the server.** Copy `assets/policy_server.py` to
`<repo>/scripts/policy_server.py` and fill every `TODO(nautilus)`; do not write
one from scratch. Read `references/contract-fields.md` before filling `spec()`.
Then check it, fixing findings until it exits 0:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/serve-policy/scripts/check_policy_server.py" <repo>/scripts/policy_server.py
```

**4. Extend the container.** Two edits, no more. Append
`assets/Dockerfile.serve.snippet` to `<repo>/docker/Dockerfile` (at the extension
anchor if there is one), filling in a 40-character SHA: a branch is not a pin,
and PyPI's `policy-websocket` is a different, incompatible package reporting the
same version string. Write `<repo>/docker/docker-compose.serve.yaml` from
`assets/docker-compose.serve.yaml`, copying its `volumes:` and `environment:`
blocks verbatim from the base headless compose. Anything needing a deeper change
to the base image is `dockerize-repo`'s territory: surface it and stop.

**5. Prove it works.** Bring the service up, wait for `Policy server on ws://` in
the logs, then:

```bash
docker compose -f <repo>/docker/docker-compose.serve.yaml exec -T <service> \
  policy-websocket-probe --addr 127.0.0.1:8000 --action-dim <D> \
    --camera <client-side name>:256x256x3:uint8:HWC:rgb:lower \
    --state <client-side name>:8 --task "<an instruction>"
```

The probe negotiates, prints the contract and drives one observation through, and
nothing short of exit 0 is evidence: an import that succeeds is not an inference.
The names are the **client-side** names the policy binds through `source`, so
declaring a different shape and origin also exercises the conversion path. Read
the printed contract against what step 2 recorded. On failure read
`references/troubleshooting.md`, keyed by the literal error text. A repository
that released no weights is verified the same way with `--random-weights`; record
that the actions were noise and the contract was what was under test.

**6. Record it.** Write `<repo>/.nautilus/serving.md` from `assets/serving.md`:
the contract, the pinned SHA, the probe output, whether the weights were real.
English only. To publish the image, and only when asked, follow
`references/registry-submit.md`.

## Failures that never raise

Each gives a plausible run and a quietly worse success rate; each is prevented by
declaring the truth in `spec()`.

| Symptom | Cause |
|---|---|
| Motion mirrored top to bottom | OpenGL renderers (robosuite, LIBERO, RoboCasa) emit `origin="lower"`. Demand `origin="upper"` and let the client flip; do not flip again in `get_action` |
| Success rate a few points low, no error | `layout` guessed: `(3,224,224)` and `(224,224,3)` are both "an image" to a codec |
| Colours wrong to the model only | `bgr` frames declared `rgb` |
| Gripper closes when it should open | Sign convention. Model-side conventions go in `get_action`, the environment's in the contract |
| Episode 2 begins by finishing episode 1 | `reset()` left a chunk cache or history window intact |
| Arm drives back through setpoints it passed | `actions[0]` is for the observation's step, not the step after inference |
| The client cannot reach the server | `PolicyServer` binds loopback deliberately. That is reachable under `network_mode: host`; from a bridge network set `HOST=0.0.0.0` |
| Imports, then the first request kills it | Wrong module path, often a hyphenated directory that is not importable |

## Verification

- [ ] `check_policy_server.py` exits 0, and the probe exits 0.
- [ ] The probe's printed contract matches step 2. Quote both in the record.
- [ ] Under `<repo>`, only `scripts/policy_server.py`, `docker/` and
      `.nautilus/` changed.

## Reference files

- `references/contract-fields.md` — **before** filling `spec()`: every field, its
  permitted values, and how to choose horizon, `dt` and the merge strategy.
- `references/obs-action-mapping.md` — while deciding what the checkpoint
  consumes, and again when the probe passes but the motion is wrong: layout,
  channel order, origin, state slots, grippers, normalisation, worked examples.
- `references/troubleshooting.md` — **only** when the probe or server fails.
- `references/registry-submit.md` — **only** to publish the image.
