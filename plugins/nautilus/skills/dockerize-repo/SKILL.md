---
name: dockerize-repo
description: >-
  Builds and verifies a reproducible GPU Docker environment for a Python repo (Dockerfile,
  compose, entrypoint, and an in-container smoke test) and records whether the repo is a
  simulation benchmark, a policy, or neither. Use when a repo must run headless in a container,
  when CUDA, EGL, Vulkan, MuJoCo or IsaacGym dependencies will not resolve on the host, or when
  asked to set up, install, containerize or "get X running" a GPU or robot-learning repo, even
  if Docker is never mentioned.
---

# Dockerize a GPU Python repo

A repo is dockerized when the image builds, the container starts, and every
[acceptance](#acceptance) check holds *inside it*. The source is **mounted** at
`/workspace/<project>`, never copied in; install commands come from the repo's own docs.

Work the steps in order; each reads its inputs from disk. `<lib>` is the plugin's
`lib/env-generator/`, two levels above this skill (`${CLAUDE_PLUGIN_ROOT}/lib/env-generator` on
Claude Code); `<repo>` is the repo's path. Given a URL, use its clone if the working directory
has one, else clone it there; never clone over an existing path.

## 0. Ask the registry first

Pass `git -C <repo> config --get remote.origin.url` to the registry server's `lookup_benchmark`
tool; skip if it is not connected. On a hit, first apply *The source pin* in
`nautilus-router`; its outcome goes in `install.md`. Then, if the hit names an image, report
its tag, and its pull command unless `image_pullable` is false, and ask whether to use it;
default to building.

## 1. Probe

```bash
python3 <lib>/render_base.py probe <repo>
python3 <this skill's dir>/scripts/tree_listing.py save <repo>   # once per job, for Tree
```

Writes `<repo>/.nautilus/probe.json`, with `readme_path`, `markdown_files`,
`existing_dockerfiles` and `quirks`. If it refuses the repo, report that and stop.

`quirks` is the authoritative list of needs; `references/install-plan.md`, opened in step 2,
gives each one's criterion. Two fields change what you do first:

- **`is_isaacgym`** in `quirks`: read `references/isaacgym.md` now; it changes steps 2 and 4.
- **`cuda_source == "host-driver"`**: with no `torch+cuXXX` pinned, the base image follows
  *this machine's* driver. Say so in `install.md`; pass `--cuda <x.y>` for a known target host.

## 2. Read the repo's docs, then write the install plan

Read `readme_path` and every file in `existing_dockerfiles`; search `markdown_files` for
install instructions and read where they are. This is the only pass over repo docs. Every
install instruction the docs give is a plan step or an `ambiguities` entry. From a shipped
Dockerfile, which beats README prose, take the facts, not the structure; the base image here
is `nvidia/cuda:...`.

**Read `references/install-plan.md`** (schema, evidence, quirks, what may not be an install
step), then write `<repo>/.nautilus/install_plan.json`.

## 3. Render docker/

```bash
python3 <lib>/render_base.py render <repo>
```

Writes `docker/` from `probe.json` plus `install_plan.json`; `--force` replaces an earlier
render, never a file the repo ships. Read `references/rendered-layout.md` when `docker/` holds
such files and before any hand edit: file names, anchors, what survives a re-render.

## 4. Check, then build and smoke-test

```bash
python3 <this skill's dir>/scripts/check_rendered.py <repo>
```

Run it after **every** render and use the `container_name: <name>` and `image: <tag>` it
prints. **If that tag exists and this run did not build it, do not overwrite it**: pick
another by editing the `IMAGE=` line in `<repo>/docker/.env`, then re-check. Every bind source
in the compose file must exist on the Docker daemon's host before the container starts.

```bash
python3 <lib>/smoke_test.py <repo> --check-prereqs --build --up --container <name>
```

`--up` waits up to 600 s for `/tmp/entrypoint_done`, which marks a successful start. Without
that file `container_up` is `fail` and no tier runs. For the tiers alone, drop
`--check-prereqs --build --up`.

Read `smoke_test.py --help` before judging the JSON: it defines both tiers. Report `overall`
as it came out.

## 5. When a check fails

Follow the failure rule in `nautilus-router`. The evidence is the smoke JSON
(`build_log_tail`, each tier's `error`, `imports_failed`) and `docker logs <name>`. Make the
change in `install_plan.json` or the Dockerfile, then repeat from step 3 or 4. **Two attempts
per tier or acceptance check**, then record the failure and move on; a partial tier 2 does not
block step 6.

**Do not install a module the repo does not declare**, or an extra its docs do not call for.
Report the module, its error and the command that would install it, and let the user decide;
likewise for `unlocked_sim_deps`. Any other missing or wrong-version module is the plan's defect.

## 6. Classify, record, hand off

Choose exactly one, from what the repo *is*:

- **`benchmark`** — environments or task suites: named tasks (`PickCube-v1`, `libero_spatial`),
  "evaluation suite", leaderboards. ManiSkill, LIBERO.
- **`policy`** — a model plus an inference recipe: checkpoints, `inference.py`,
  `serve_policy.py`. openpi, OpenVLA.
- **`robot`** — real hardware: ROS 2, Franka / Realsense, safety notes.
- **`plain`** — a library, a training utility, a dataset tool.

A repo shipping both a model and an eval suite is a `policy`; the benchmark side belongs to
whichever repo defines the tasks. Record the bare word and a newline in
`docker/.classification`, and the one-sentence reason, quoting the README, in `install.md`.

Write `<repo>/install.md` in the shape of `assets/install.md.template`, with the smoke
JSON verbatim and each acceptance result. English only, overwritten.

For `benchmark` **use the `package-benchmark` skill next**, for `policy` **use the
`serve-policy` skill next**; both take `<repo>`. `robot` and `plain` end the chain.

## Integrity

- **Never delete, reset or re-clone an existing tree.**
- **Never exec into, stop or remove a container this run did not create.** On a collision,
  pick a new name with `probe --project-name`, which also renames the default image and
  `/workspace/<project>`.
- **A failed smoke run is the result.** Re-running for a better number, reporting the better
  of two attempts, editing the JSON or dropping an unmet check is fabrication.

## Acceptance

Observe these in the headless container once `/tmp/entrypoint_done` exists, with `docker exec`
and no added environment variables.

- [ ] **Plan:** `check_rendered.py` exits 0, and each `[warn]` is resolved or explained in
  `install.md`. Every prose-derived step carries a quote, every applicable quirk meets its
  criterion, and `evidence.ambiguities` records every departure from the repo's own pins.
- [ ] **Smoke:** `smoke_test.py` reported `pass`, or a `partial` with named failed imports.
- [ ] **Compute:** in the framework tier 1 probed, an array created and reduced on the GPU
  gives the correct value. With `gpu_runtime: none`, use each GPU compute library the
  default install declares or the container's `uv pip list` shows; if there is none, record
  `not applicable` and that list. When a later stage installs one, Smoke and Compute are due again.
- [ ] **Source:** the repo's modules import from the mounted tree: run from `/`, or from where
  its own docs run it when it installs no package, each one's `__file__` is under
  `/workspace/<project>/`.
- [ ] **Mounts:** for each bind mount, `docker inspect` shows the intended path on the daemon's
  host, and a file in it has the same checksum on both sides; for the source mount, use
  `.nautilus/probe.json`. A mount is empty only if its source is.
- [ ] **Frame:** each library the repo's code or notebooks import to render a scene (MuJoCo,
  SAPIEN, Isaac, ...; not image I/O or plotting), listed by a search recorded in `install.md`,
  produces a frame that is not one uniform colour and names the GPU as its device. Software
  rendering passes only for a smoke test, and `install.md` says so. Not applicable to a library
  step 5 reports as undeclared, or when the search finds none. Run one graphics probe
  (`vulkaninfo` too) at a time, with a time limit in the container: reaching it fails the
  check; start no other while its process exists.
- [ ] **Tree:** `tree_listing.py diff <repo>`, run after the last container command, lists
  only `install.md`, rendered files in `docker/`, its `.env` and `.classification`, and what
  the entrypoint's installs build.
- [ ] **Records:** `docker/.classification` holds one word; `install.md` has every result
  above, step 0's answer verbatim or why there was none, and no raw `{{...}}`. `not applicable` is never recorded as a pass.
