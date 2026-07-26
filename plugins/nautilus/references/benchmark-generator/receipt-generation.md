# Step 7: install.md + history.md + benchmark.md Generation

After Step 6 smoke tests complete, render **three** markdown files at the **target repo root**:

- `install.md` — minimum reproducibility recipe. "What do I type to rebuild this from a fresh clone?"
- `history.md` — one-shot record of what the skill did in this run: probe results, classification evidence, generated files, smoke tiers pass/fail, final report.
- `benchmark.md` — static guide to the benchmark itself: short "About" paragraph, task inventory table, action / observation / reward summary, and a numbered "How to use" walk-through. Generated for **both IL and RL** (every benchmark has tasks and a recommended flow, regardless of the learning paradigm).

Templates:

- `templates/install.md.template`
- `templates/history.md.template`
- `templates/benchmark.md.template`

All three files are **regenerated on every re-run**. Commit them to keep the build decisions in git, or `.gitignore` them if you treat them as throwaway build output.

## Why three files, not one

Earlier versions of this skill rendered a single `docker/DOCUMENTATION.md`. It was a kitchen-sink receipt that mixed "how a user reproduces this" with "what the skill did this run" with "what tasks does this benchmark even have". Splitting by audience gives each question a file sized for it:

- A contributor opening the repo for the first time reads `install.md` — nothing else.
- A reviewer checking what the skill decided reads `history.md` — classifier evidence, aux scores, smoke logs.
- A researcher picking a task or writing an eval protocol reads `benchmark.md` — task identifiers, action dim, reward semantics, worked examples.

**Do not merge them back.** If you catch yourself writing installation commands into `history.md`, probe tables into `install.md`, or classifier evidence into `benchmark.md`, stop and reassign.

## When to generate

- **Always**, even if some smoke tiers failed — as long as Step 5 (runtime verify) passed. A failed L2/L3 is recorded in `history.md`, it does not suppress the files.
- **Skip** only when Step 4 (build) or Step 5 (runtime verify) itself failed. At that point there is no container to probe; print `install.md / history.md skipped: build/verify failed` instead.
- **Overwrite** the previous copies — these are snapshots of this build, not append-only logs.

## Placeholder registry

Shared across `install.md.template`, `history.md.template`, and `benchmark.md.template`. Most inherit from the skill's main placeholder registry in `SKILL.md`; receipt-only additions are listed here.

| Placeholder | Source | Example |
|-------------|--------|---------|
| `{{BUILD_TIMESTAMP}}` | `date -Iseconds` at start of Step 7 | `2026-04-23T14:30:00+00:00` |
| `{{TARGET_REPO_COMMIT}}` | `git -C <repo> rev-parse --short HEAD` | `3921fed` |
| `{{CLASSIFIER_MAIN_RESULT}}` | Narrative hit/miss of the "env defines reward" criterion, with evidence paths | `FAIL — env.step returns a sparse success boolean; no compute_reward, no reward_type in configs` |
| `{{CLASSIFIER_AUX_TABLE}}` | 8-row markdown table of auxiliary signals with ✅/❌ + evidence cells | See below |
| `{{CLASSIFIER_AUX_SCORE}}` | Integer 0–8 — count of passing aux signals | `6` |
| `{{GENERATED_FILES_TABLE}}` | Markdown table — every file this build created or edited, one line each | See below |
| `{{L1_RESULT}}` / `{{L2_RESULT}}` / `{{L3_RESULT}}` | `✅ OK` / `⚠️ FAIL: <reason>` / `⏭️ skipped` | `✅ OK` |
| `{{SMOKE_TAIL_CAPTURES}}` | Per-tier code-fenced block with last-5 stdout lines | See below |
| `{{NVIDIA_SMI_RESULT}}` / `{{TORCH_CUDA_RESULT}}` / `{{PKG_IMPORT_RESULT}}` | `✅` or `❌ <error excerpt>` | `✅` |
| `{{FINAL_REPORT_SUMMARY}}` | 3–6 sentence summary: what works, what broke, confidence level | See below |
| `{{KNOWN_LIMITATIONS}}` | Bullet list of caveats a re-user must know about (non-obvious mount rules, python-version pins, etc.) | See below |
| `{{BENCHMARK_ABOUT}}` | 2–4 sentence plain-English summary of what the benchmark is and who uses it. Cite the upstream paper / project page when available. | `PerAct is a language-conditioned behavior-cloning benchmark on RLBench tasks, introduced by Shridhar et al. (CoRL 2022). Tasks cover tabletop manipulation with a 7-DOF Franka Panda ...` |
| `{{SIMULATOR_NAME}}` | Name + version of the simulator powering the benchmark | `CoppeliaSim V4.1.0 + PyRep` |
| `{{CATEGORY_TAGLINE}}` | One-sentence justification for the category. Distinct from `history.md`'s classifier evidence — this is user-facing. | `behavior cloning from demonstrations; no shaped reward` |
| `{{UPSTREAM_REFERENCE}}` | Paper / project URL or citation | `Shridhar et al., "Perceiver-Actor", CoRL 2022 — https://peract.github.io/` |
| `{{BENCHMARK_LICENSE}}` | License of the upstream benchmark | `Apache-2.0` |
| `{{PRIMARY_USE_CASE}}` | One phrase: what are people typically doing with this benchmark | `multi-task language-conditioned manipulation` |
| `{{TASK_COUNT}}` | Integer count of tasks documented in the table | `18` |
| `{{TASK_INVENTORY_TABLE}}` | Markdown table: task id, short description, group/difficulty. One row per task. **Do not truncate** — partial listings lose the benchmark's defining feature. | see below |
| `{{TASK_GROUPS_DESCRIPTION}}` | If the benchmark clusters tasks (e.g. by difficulty, skill family), describe the clusters in 2–5 sentences. Omit the whole block via `{{^HAS_TASK_GROUPS}}` when not applicable. | `PerAct's 18 tasks split into 3 skill groups: prehension (stack_cups, stack_blocks), articulated (open_drawer, turn_tap), and placement (put_money_in_safe, put_item_in_drawer).` |
| `{{ACTION_DIM_DISPLAY}}` | Human-readable action dim (IL: integer; RL: tuple / summary). Distinct from `ACTION_DIM` which must be machine-parseable. | `8 (3 position + 4 quat + 1 gripper)` |
| `{{ACTION_SEMANTICS}}` | What the action vector means physically | `end-effector pose target + discrete gripper open/close` |
| `{{OBS_TYPE}}` | Obs space summary | `multi-view RGB-D from 4 cameras + proprioception` |
| `{{CONTROL_HZ}}` | Control frequency if known, `variable` otherwise | `10 Hz (MoveArmThenGripper planner-level)` |
| `{{REWARD_SIGNAL_DESCRIPTION}}` | Reward semantics — dense / sparse / success-only / none | `sparse: reward=1.0 on task success, 0.0 otherwise` |
| `{{TASK_LIST_COMMAND}}` | One-line shell or python command that prints all valid task identifiers at runtime | `python -c "import rlbench.tasks as t; print([x for x in dir(t) if not x.startswith('_')])"` |
| `{{DEMO_COLLECTION_HINT}}` | Pointer to the benchmark's own demo-collection / dataset-download script | `scripts/quickstart_download.sh` or `/opt/third_party/RLBench/tools/dataset_generator.py` |
| `{{TRAINING_REFERENCE}}` | Pointer to the upstream training entry point for IL benchmarks that do not get a generated train script | `train.py (repo root)` |
| `{{HAS_TASK_GROUPS}}` | Conditional flag — toggles the "Task groups" subsection | `1` or absent |
| `{{VIDEO_FRAME_EXTRACT}}` | Single-expression Python returning one RGB `(H, W, 3)` `uint8` ndarray or `None`, given the `_obs` (or `obs`) variable in scope after `env.step(...)`. Used in `run_eval.py.il.template` and `run_demo.py.template` inside the per-step loop guarded by `if args.save_video`. Must be side-effect-free and cheap. | RLBench: `getattr(_obs, "front_rgb", None)` · robosuite: `_obs.get("robot0_agentview_left_image")` · gymnasium: `env.render() if env.render_mode == "rgb_array" else None` · SAPIEN: `env.render_cameras()[0]["rgb"]` |

## Section templates

### `TASK_INVENTORY_TABLE`

Build a complete table — every task the benchmark exposes as an identifier usable with `--{{TASK_FLAG}}`. No truncation, no "see upstream for the rest":

```markdown
| Task id | Description | Group |
|---------|-------------|-------|
| `open_drawer` | Pull a drawer open until fully extended | articulated |
| `close_jar` | Grasp a jar lid and screw it closed | prehension |
| `turn_tap` | Rotate a tap handle by ≥ 90° | articulated |
| `stack_blocks` | Stack N coloured blocks in target order | prehension |
| ... | ... | ... |
```

Discover the full task list at generation time by inspecting the env package. Typical probes:

```bash
# Python introspection of the task registry
python -c "import <pkg>.tasks as t; print([x for x in dir(t) if not x.startswith('_')])"
# Or the benchmark's own CLI, if any
python <pkg>/tools/list_tasks.py
```

If the task list is datasheet-style (hundreds of entries), group them first and then show one row per group with `N tasks` in the description, then link to an appendix. For small benchmarks (< 50 tasks) show every row.

### `CLASSIFIER_AUX_TABLE`

Re-run the auxiliary probes (same commands as `il-vs-rl-guide.md`) and record hit/miss per row:

```markdown
| # | Signal | Hit | Evidence |
|---|--------|-----|----------|
| 1 | gym registration | ✅ | `gym.register` in `<pkg>/__init__.py:12` |
| 2 | VecEnv / parallel wrapper | ✅ | `VecEnv` in `<pkg>/core/wrappers/vec_env.py` |
| 3 | Horizon / max-episode-steps in config | ✅ | `horizon: 1000` in `conf.yaml` |
| 4 | JAX-stateless step | ❌ | — |
| 5 | Structured `gym.spaces` obs | ✅ | `Box(shape=(42,))` |
| 6 | In-tree baselines | ✅ | `<pkg>/algorithms/{ppo,gail,amp}_jax.py` |
| 7 | README RL keywords | ✅ | "RL benchmark", "PPO", "reward" in README.md |
| 8 | Shaped / dense reward | ✅ | 7 weighted terms in `LocomotionReward` |
```

### `GENERATED_FILES_TABLE`

```markdown
| File | Role | Status |
|------|------|--------|
| `docker/Dockerfile` | Base image + uv venv + CUDA ext compile + sim deps | created |
| `docker/entrypoint.sh` | Editable install + asset prompt + config init | created |
| `docker/docker-compose.headless.yaml` | Host network, GPU reservation, `../:/workspace` mount | created |
| `docker/docker-compose.x11.yaml` | Headless + X11 socket | created |
| `docker/README.md` | Day-to-day run guide | created |
| `scripts/run_demo.py` | IL WS client — 1 episode, per-step log | created |
| `scripts/run_eval.py` | IL WS client — N episodes, success-rate aggregation | created |
| `tests/test_random_policy_server.py` | Mandatory IL companion — random 8-D action WS server | created |
| `install.md` | Reproducibility recipe | created |
| `history.md` | This file | created |
```

Prefer `created` / `edited` / `unchanged` in the status column; it makes re-runs easy to diff.

### `SMOKE_TAIL_CAPTURES`

For each tier, keep the last 5 stdout lines inside a fenced block. Order the blocks L1 → L2 → L3:

```markdown
**L1**
```text
...
step 8 reward=0.0 terminate=False
step 9 reward=0.0 terminate=False
L1 OK
```

**L2**
```text
L2 OK: reward=-0.0312 (finite, float32)
```

**L3_IL**
```text
server metadata: {'policy_name': 'RandomPolicy(...)', 'action_dim': 8}
ep 1/1: return=0.00 success=False
mean_return  : 0.000
success_rate : 0.000
L3_IL OK
```
```

### `FINAL_REPORT_SUMMARY`

3–6 sentences, plain prose, no markdown tables. Cover:

1. Classification decision and confidence.
2. Whether the image builds reproducibly.
3. Whether the smoke tiers all passed, and if not, which failed and why.
4. Whether the image is end-to-end runnable on first `docker compose up` (for IL this means the WS server + client round-trip works; for RL this means `train_rl_policy.py` completes N steps).
5. One sentence on residual risk / follow-up.

Example:

> Classified as `IL` (main criterion failed, aux score 0/8). Image builds reproducibly against `nvidia/cuda:11.0.3-cudnn8-devel-ubuntu20.04`. L1 and L2 smoke passed; L3_IL passed after the companion random-policy server came up on port 8000 and both `run_demo.py` and `run_eval.py` completed with exit 0 and the expected `success_rate: 0.000`. The image is end-to-end runnable on first `docker compose up`. Residual risk: dataset + checkpoint download is still manual — users will hit the download prompt on first real eval.

### `KNOWN_LIMITATIONS`

Bullet list. Include only things a re-user must know about and would not discover from reading the Dockerfile. Typical entries: non-standard mount conventions, Python-version pins driven by upstream constraints, manual asset downloads, benchmarks whose native train.py is used instead of a generated script.

## Rendering pipeline

Step 7 is executed by the agent, not a separate generator script. Steps:

1. Capture `date -Iseconds` at Step 7 start.
2. Re-run the classifier probes once more (catches cases where the repo changed between probe and build).
3. Collect the cumulative outputs from Steps 1–6 (smoke tiers' last-5 lines, capability probe stdout).
4. Substitute each `{{PLACEHOLDER}}` in both templates. For multi-line placeholders (`{{CLASSIFIER_AUX_TABLE}}`, `{{GENERATED_FILES_TABLE}}`, `{{SMOKE_TAIL_CAPTURES}}`), build the markdown string in Python and splice it rather than using `sed`.
5. Write the result to `<target_repo>/install.md` and `<target_repo>/history.md` — **repo root, not `docker/`**.
6. Echo both paths to stdout:
   `install.md generated (N KB)`
   `history.md generated (N KB)`

## Failure handling

| Failing step | Effect on Step 7 |
|--------------|------------------|
| Step 4 (build) | Skip Step 7 entirely. Print `install.md / history.md skipped: build failed`. |
| Step 5 (runtime verify) | Skip Step 7. Print `install.md / history.md skipped: runtime verify failed`. |
| Step 6 L1 | `L1_RESULT = "⚠️ FAIL: <last stdout line>"`; `L2`/`L3` become `⏭️ skipped`. Still render both files — the failure itself is useful information. |
| Step 6 L2 | `L2_RESULT = "⚠️ FAIL: ..."`; for RL category, `L3` is still attempted. `FINAL_REPORT_SUMMARY` must warn that classifier may be wrong (an RL repo should have a finite reward signal). |
| Step 6 L3 | `L3_RESULT = "⚠️ FAIL: ..."`. `install.md` is still shipped — the container is runnable, just the smoke script needs attention. |

## Rationalizations this step will face (guard against them)

These are the shortcuts future agents will attempt. Each has a counter:

| Rationalization | Reality |
|---|---|
| "The user read README.md, they don't need install.md." | README.md targets container day-to-day use ("enter the container", "stop / restart"). `install.md` is the bootstrap recipe — different audience. |
| "I'll put everything into one file, it's simpler." | Merging was tried and failed — DOCUMENTATION.md was the kitchen sink. The split audience is the whole point. Do not merge back. |
| "The repo already has `docker/README.md`, generating two more root-level markdown files is noise." | README.md + install.md + history.md each target a distinct question. Three files is the minimum, not the maximum. |
| "`history.md` is build output, skipping it is fine." | `history.md` is the only place the classifier decision and aux scores are recorded. Skipping it makes the build un-auditable. |
| "The user ran the skill interactively so they know what happened — no need to write it down." | "They know" ≠ "future-them knows six months later when the repo has moved on". Write it down every time. |
| "Everything is in English already, I'll switch to Chinese for this user." | Output markdown is **English-only by contract**. User preferences about chat language do not apply to generated artefacts — generated files are for downstream consumers / CI / other maintainers. |
| "I'll skip `benchmark.md` for RL benchmarks — it's obviously an IL-only concept." | WRONG. Every benchmark has tasks, actions, and a recommended usage flow, regardless of paradigm. RL benchmarks need `benchmark.md` too — just with `train_rl_policy.py` as the primary worked example instead of the WS server loop. |
| "I'll truncate the task inventory table — 80 tasks is too long." | The task inventory is the defining feature of a benchmark. Full list or the file is useless. If the list is genuinely >50, group by skill family and paginate via subsections, but never omit entries silently. |
| "The script already has a docstring, adding an `Example` block is redundant." | The `Example` block is **required** on every generated Python script in `scripts/` and `tests/`. A docstring that says what the file does without showing how to invoke it makes `python <file>.py --help` the de-facto documentation, which defeats the purpose of a receipt. |
| "`print()` to stdout is fine, adding file logging is overkill for a smoke script." | `scripts/run_eval.py` is not just a smoke script — it is the entry point every downstream user hits for 10-100 episode eval runs. Stdout disappears when the container stops; without the mandated per-run `<log_dir>/eval/<task>--<ts>/eval.log`, debugging a mid-eval failure means re-running the whole thing. See the `Log persistence` Key Rule — this is non-negotiable for `run_eval.py` / `run_demo.py`. |
| "The benchmark-specific RGB extraction is too awkward, I'll leave `{{VIDEO_FRAME_EXTRACT}}` un-filled." | A `{{...}}` placeholder that leaks into the rendered file is an immediate `SyntaxError` on first `python scripts/run_eval.py`. Fill it. If the benchmark has no obvious camera obs, use `None` and document "video saving not available for this benchmark" in `benchmark.md`; still render the scaffolding so re-users know to wire it later. |
| "Headless compose can't render cameras, so I'll just drop `--save_video` from the template." | Wrong amputation. The scaffolding belongs in the template — the opt-in flag, the imageio writer, the run_dir path all work once the user switches to the X11 profile or runs under xvfb. Keeping the code behind `if args.save_video:` means zero cost when off and a working feature when on. |
| "I'll skip the Qt `XDG_RUNTIME_DIR` env var — it's just a warning." | A warning line per `env.launch()` pollutes every single eval log (100 episodes → 100 identical lines cluttering the timeline). One line in compose (`XDG_RUNTIME_DIR=/tmp/runtime-root`) removes it forever. Fix once at generation time. |
| "I'll be helpful and add file logging to `tests/test_random_policy_server.py` too." | WRONG. The pure-WS rule forbids it — file I/O on every handshake tick adds real latency to the ≤ 90 s L3_IL budget, and the server is expected to be the simplest possible process. Stderr from `logging.basicConfig` is the ceiling. |

## Red flags — STOP before writing

- About to render `docker/DOCUMENTATION.md` → WRONG location + WRONG name. Stop, re-read this file.
- About to skip `history.md` because "smoke tests passed, we don't need a log" → WRONG. `history.md` records classifier evidence regardless of smoke outcome.
- About to skip `benchmark.md` because "this is an RL benchmark, task docs are for IL" → WRONG. Both categories need it.
- About to truncate `TASK_INVENTORY_TABLE` to save space → WRONG. Full list or group-and-paginate; never silent omission.
- About to generate any Python script without an `Example` block in the docstring → WRONG. Add one before writing the file.
- About to ship `scripts/run_eval.py` with only `print()` and no per-run `<log_dir>/eval/<task>--<ts>/eval.log` → WRONG. Log persistence is mandatory (see Key Rule). Add the `log(msg, log_file)` helper + timestamped run_dir + args dump before writing.
- About to leave `{{VIDEO_FRAME_EXTRACT}}` unfilled in the rendered file → will crash with `SyntaxError` on first run. Fill it with a real expression (see placeholder examples) or an explicit `None` for benchmarks without camera obs.
- About to ship a Dockerfile without `imageio[ffmpeg]` → the `--save_video` flag will ImportError on first opt-in. Add the pip install unconditionally.
- About to skip the `XDG_RUNTIME_DIR=/tmp/runtime-root` compose env for a Qt-based sim (CoppeliaSim / SAPIEN GUI / robosuite viewer) → every eval log gets a `QStandardPaths` warning line per episode. One-line fix in compose, zero reason to skip.
- About to add file logging to `tests/test_random_policy_server.py` to "match the client" → WRONG. The pure-WS rule wins; the server stays print-only on stderr.
- About to write Chinese / non-English markdown into any of the three files → WRONG. Output is English-only.
- About to put installation commands into `history.md`, classifier evidence into `benchmark.md`, or probe tables into `install.md` → WRONG split. Re-check the "Why three files, not one" section.

## Integration with git

The skill does not auto-add to `.gitignore`. The user chooses:

- **Commit both** (recommended): classifier decisions and install recipes stay versioned with the docker stack.
- **Gitignore both**: treat them as build output. They regenerate on every re-run.

Either way, the skill ships both files on every successful run.
