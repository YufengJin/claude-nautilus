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

A repo is dockerized when the image builds, the container starts, and the repo's own package
imports *inside that container*. Anything less is a guess. The source is **mounted** at
`/workspace/<project>`, never copied in, and install commands come from the repo's own docs.

Work the steps in order; each reads its inputs from disk. `<lib>` is the plugin's
`lib/env-generator/`, two levels above this skill (`${CLAUDE_PLUGIN_ROOT}/lib/env-generator` on
Claude Code); `<repo>` is the repo's path.

## 0. Ask the registry first

Pass `git -C <repo> config --get remote.origin.url` to the registry server's `lookup_benchmark`
tool; skip if it is not connected. A hit means a published image exists —
report its tag and pull command and ask whether to use it, but default to building, since a
fork or a modified tree is where a published image is wrong.

**A source-pin check has three outcomes.** Commit differs: report, continue. `<repo>/.git`
absent: report `source pin unverifiable: no .git`, continue. Never delete, re-clone or reset
the repo — `rm -rf <repo>` appears in no step of this skill.

## 1. Probe

```bash
python3 <lib>/render_base.py probe <repo>
```

Writes `<repo>/.nautilus/probe.json` — project name, Python and CUDA version, `readme_path`,
`markdown_files`, `existing_dockerfiles`, `quirks` — and renders nothing yet.

`quirks` is the authoritative list of "this repo needs fix X". Each maps to an install step
via the table in `references/install-plan.md`, opened in step 2. Two change what you do first:

- **`is_isaacgym`** overrides the Python, CUDA and Ubuntu versions and needs a sibling mount.
  Read `references/isaacgym.md` now; that path diverges from most of what follows.
- **`cuda_tag_source == "host_driver"`** means the base image came from *this machine's*
  driver, the repo having pinned no `torch+cuXXX`. Note it in the receipt; pass `--cuda <x.y>`
  when the target host is known.

## 2. Read the repo's docs, then write the install plan

Read `readme_path`, every file in `markdown_files` (first 400 lines each; the rest is usually
appendix), and every file in `existing_dockerfiles`. This is the only pass over repo docs;
step 6 draws on it too. A Dockerfile the repo ships beats README prose: exact apt packages, the
exact wheel index (`--index-url .../cu121`), pinned commits for C++ deps. Take its facts, not
its structure: the base image here is `nvidia/cuda:...`.

Then write `<repo>/.nautilus/install_plan.json`. **Read `references/install-plan.md` first** —
schema, quirk-to-step table, and the commands that work on a host but fail in this Dockerfile.
Two rules account for most rework:

- Every prose-derived step carries a quote in `evidence.readme_quotes` or
  `evidence.dockerfile_quotes`. A step with no quote is a guess: put it in
  `evidence.ambiguities` with the default chosen.
- Nothing touching `/workspace/<project>` may be an install step — that directory is empty at
  build time, and `entrypoint.sh` already does the editable install on first start.

## 3. Render docker/

```bash
python3 <lib>/render_base.py render <repo>
```

Writes `docker/` — Dockerfile, entrypoint, prereq check, headless and X11 compose, README,
`.env` — from `probe.json` plus `install_plan.json`. `--force` overwrites, but text between
`# nautilus-preserve-begin` and `-end` survives.

Read `references/rendered-layout.md` before hand-editing anything under `docker/`: it names the
insertion anchors later skills depend on and the placeholders the renderer fills.

## 4. Check, then build and smoke-test

```bash
python3 <this skill's dir>/scripts/check_rendered.py <repo>
```

Catches the mistakes that otherwise surface twenty minutes into a build, and prints what the
next command needs: `container_name: <name>` and `image: <tag>`. Use those literal values —
the container is named after `pyproject`'s project name, not the repo directory. **If that tag
exists and this run did not build it, do not overwrite it**: pick another by editing the single
`IMAGE=` line in `<repo>/docker/.env`, then re-check.

```bash
python3 <lib>/smoke_test.py <repo> --check-prereqs --build --up --container <name>
```

Prints JSON. Tier 1 is repo-agnostic (`nvidia-smi`, `torch.cuda.is_available()`, device
count); tier 2 imports, inside the container, what the repo's entry scripts import. `overall`
is `pass`, `partial` or `fail` — report it as it came out.

## 5. When something fails

Diagnose from the actual error text, not from precedent. Load the reference whose trigger
fires:

- build failed, container exits at start, or a tier-2 import failed →
  `references/build-and-smoke-failures.md`
- the error names `libEGL.so.1`, `libGL.so.1`, `libglib2.0`, `MUJOCO_GL`, `vulkan`, `EGL_BAD_*`
  or `GLIBCXX`, `cv2` fails to import, or a render is blank → `references/headless-gpu.md`

Fix the cause in `install_plan.json` or the Dockerfile, then re-render, re-check, re-run. **Two
attempts per tier**, then record the failure and move on; a partial tier 2 does not block
step 6.

## 6. Classify, record, hand off

Choose exactly one, from what the repo *is*:

- **`benchmark`** — environments or task suites: named tasks (`PickCube-v1`, `libero_spatial`),
  "evaluation suite", leaderboards. ManiSkill, LIBERO, robosuite.
- **`policy`** — a model plus an inference recipe: checkpoints, "Vision-Language-Action",
  `inference.py`, `serve_policy.py`. openpi, OpenVLA, SmolVLA.
- **`robot`** — real hardware: ROS 2, Franka / Realsense, safety notes.
- **`plain`** — a library, a training utility, a dataset tool.

A repo shipping both a model and an eval suite is a `policy`; the benchmark side belongs to
whichever repo defines the tasks. Record it twice, because later skills read both:
`classification` plus a one-sentence `classification_reason` quoting the README in
`.nautilus/probe.json`, and the bare word and a newline in `docker/.classification`. Then:

`benchmark` → **use the `package-benchmark` skill next**; `policy` → **use the `serve-policy`
skill next**; both take `<repo>`. `robot` or `plain` → the chain ends here.

Finally render `<repo>/install.md` from `templates/env-generator/install.md.template`: what was
installed, on what evidence, the smoke results verbatim. English only, overwritten.

## Gotchas

- **`COPY . .` breaks the image** — a baked copy shadows the mount and editable install stops
  tracking edits.
- **Do not hand-edit the renderer's uv flags or the cuDNN suffix** — all load-bearing;
  `references/build-and-smoke-failures.md` says why.
- **Under docker-outside-of-docker, `-v` paths resolve on the host daemon.** From inside a
  container, mounting `..` or `${HOME}/.cache/...` gets the host's copy, or silently creates an
  empty directory at the host root. Mount by volume name, or `docker cp`.
- **Import success is not render success.** MuJoCo, SAPIEN and OpenCV fail at the first frame.
- **Never exec into, stop or remove a container this run did not create**, and never assume a
  container with the expected name is the expected one. On a collision, pick a new name.
- **A failed smoke run is the result.** Re-running for a better number, editing the JSON, or
  reporting the better of two attempts is fabrication.

## Done when

- [ ] `check_rendered.py` exits 0 and every prose-derived install step carries a quote
- [ ] `smoke_test.py` reported `pass`, or a `partial` with named failed imports
- [ ] `probe.json:classification` and `docker/.classification` agree, `install.md` written
