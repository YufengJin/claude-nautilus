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
observation onto a chunk of actions in the units it declares.

`spec()` is the whole interface. The client declares what its environment really
renders, the server answers with what the policy needs, and the library resizes,
transposes, swaps BGR to RGB and flips vertically on the *client* side, once. An
observation that disagrees is refused by name. So **one server per policy, never
one per benchmark**: the contract is the per-benchmark adapter.

Not for a training-only repository with no `action = f(obs)` callable, nor for
pointing a working server at one benchmark.

## Standing rules

- **Never fabricate evidence.** Paste probe output verbatim; a failure reported
  with its evidence is a result.
- **Ignore the repository's own transport** (`openpi_client` and the like). Do
  not read it to judge compatibility: `policy-websocket` is mandatory on both
  ends, and its interoperability is tested in that package.
- **Hands off containers you did not create.** Never exec into or remove one; on
  a name or port collision, pick another.
- **Declare every spec field, ordinary values included.** A default is a value
  nobody checked.
- **Never clear an error by relaxing what it checked.** `spec()` states what the
  model was trained on and the client what it renders. Never falsify or loosen
  either, drop the API token, shorten the run or adjust the scoring.
- Never re-clone or `rm -rf <repo>`. If the job uses a benchmark's tree, apply
  *The source pin* in `nautilus-router` to that tree.

## Process

**1. Confirm the ground.** `dockerize-repo` has finished with `<repo>`, as
*Routing* in `nautilus-router` defines it; a `docker/` the repository shipped
does not count. If not, do as *Routing* says, then start again here. If
`<repo>/docker/.classification` is not `policy`, stop and report it. Before writing
anything, save the listing the criteria compare with; a resumed job keeps
the one it has:

```bash
find <repo>/ \( -name .git -o -name __pycache__ \) -prune -o ! -type d \
  -printf '%P %s %C@ %l\n' | LC_ALL=C sort > <repo>/.nautilus/serve-base.txt
```

**2. Learn what the checkpoint reads.** The **training-time** image transform and
dataset statistics are the fact of record; take only the entry point and the
checkpoint id from the repository's inference script. With
`references/obs-action-mapping.md` open, record the callable and its import path,
the frame each camera was trained on, what each state slot means, and the action
dimension, slots with their units, chunk length, `dt`, space and de-normalisation
key.

**3. Write the server.** Copy `assets/policy_server.py` to
`<repo>/scripts/policy_server.py` and fill every `TODO(nautilus)`; do not write
one from scratch. Read `references/contract-fields.md` before filling `spec()`.
Then check it, fixing findings until it exits 0:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/serve-policy/scripts/check_policy_server.py" <repo>/scripts/policy_server.py
```

**4. Extend the container.** Two edits, no more. Insert
`assets/Dockerfile.serve.snippet` above the extension anchor in the file that
`docker-compose.headless.yaml` names under `dockerfile:`, and install the wire
library as it says: the benchmark side's vendored wheel, else a 40-character
SHA, never a branch or PyPI. Write `<repo>/docker/docker-compose.serve.yaml` from
`assets/docker-compose.serve.yaml`, copying its `volumes:` and `environment:`
blocks verbatim from the base headless compose. Anything needing a deeper change
to the base image is `dockerize-repo`'s territory: surface it and stop.

**5. Prove it works.** Bring the service up, wait for `Policy server on ws://` in
the logs, then:

```bash
docker compose -p <name>-serve -f <repo>/docker/docker-compose.serve.yaml exec -T <service> \
  policy-websocket-probe --addr 127.0.0.1:8000 --action-dim <D> \
    --camera <client-side name>:256x256x3:uint8:HWC:rgb:lower \
    --state <client-side name>:8 --task "<an instruction>"
```

The probe negotiates, prints the contract and drives one observation through, and
nothing short of exit 0 is evidence: an import that succeeds is not an inference.
The names are the **client-side** names the policy binds through `source`, so
declaring a different shape and origin also exercises the conversion path. A
repository that released no weights is verified the same way with
`--random-weights`; record that the actions were noise and the contract was what
was under test.

The probe sends zeros, so it proves the wire, not the mapping, which has its own
*Acceptance criteria*. When a check fails, follow the failure rule in
`nautilus-router`; `references/contract-fields.md` defines the error codes. The
evidence is the printed output verbatim and the server's log for that attempt.

**6. Record it.** Fill in `assets/serving.md` as `<repo>/.nautilus/serving.md`,
with the evidence for each criterion below. English only. To publish the image,
and only when asked, follow `references/registry-submit.md`.

## Acceptance criteria

Check the mapping on recorded training steps sent through the running server,
with their true shape, layout, colour and origin declared. A criterion that cannot
be run (no weights, no training sample) is recorded as unverified with what was
missing, never as passed.

Build and wire:

- [ ] `check_policy_server.py` exits 0; the probe exits 0 with dialect `v1`.
- [ ] The probe's printed contract, `<-` bindings included, matches step 2, and
      so do the action `layout`, `low` and `high`, which it does not print, in
      a connected client's `contract.action_spec`. Quote them in the record.
- [ ] The container's image ID is the serve image just built, and its
      `scripts/policy_server.py` has the SHA-256 of `<repo>`'s copy.
- [ ] The wire library is the benchmark side's wheel (same SHA-256) or, when this
      host has none, a 40-character SHA.
- [ ] Step 1's listing, repeated at the end, differs from the saved one only in
      `scripts/policy_server.py`, `docker/`, `.nautilus/` and build output of the
      installs in the image's entrypoint, which the record lists.

Mapping:

- [ ] **Images.** Each key is bound to the view it was trained on. The array the
      model receives (as `--save-model-inputs` keeps it), saved beside the
      training pipeline's for the same frame,
      has the same shape, axis and channel order, value range, framing, and
      orientation on both axes: compare the values and look at both. Depth is in
      the training unit. If intrinsics are used, a known 3D point projects onto
      its pixel in that array.
- [ ] **State.** The vector the model receives equals the training pipeline's for
      the same step, slot by slot: value, unit and rotation convention.
- [ ] **Language.** An instruction-conditioned model receives the client's
      instruction; a client declaring `language: false` is refused.
- [ ] **Actions.** Every served chunk has `horizon` rows. Un-normalised in the
      declared `space`, they match the recorded actions per dimension in order,
      sign and scale, as closely as the model called directly. Where the recorded
      state or frames show a gripper opening and closing, the served values are
      the ones its slot declares.
- [ ] **Timing.** Row `i` served for step `t` matches the recorded action at
      `t + i` better than at any other shift, scored as *Timing* in
      `references/obs-action-mapping.md` says, and `dt` is the training interval
      between rows. The execution horizon and `merge` each cite their source or
      are recorded as the documented default.
- [ ] **Reset.** With sampling seeded, an episode played after another and a
      `reset` gets the chunks a fresh server returns. If several sessions are
      allowed, interleaving them changes none of their chunks.
- [ ] **RTC.** If `rtc=True`, changing `rtc.prefix_actions` changes the chunk.
