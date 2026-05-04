---
name: train-generator
description: |
  Generate `<policy-repo>/scripts/train_<source>.py` that wraps the policy's native trainer with a benchmark- or LeRobot-derived dataloader, then run a ~8-step smoke. Two source modes: `benchmark-native` (B's dataset class, already pip-installed in `<slug>:local`) and `lerobot-hf` (official `LeRobotDataset`). Phase 0 lazily captures dataset spec + policy.training spec if missing. Phase 1 renders mapper + train script. Phase 2 runs smoke. Phase 3 writes receipt. Does NOT modify policy source, does NOT touch registry yaml, does NOT commit images. PREREQUISITE: env-generator already produced base `<slug>:local`; the policy container is reachable.
tools: [Read, Write, Edit, Bash, Glob, Grep, AskUserQuestion, mcp__plugin_nautilus_nautilus__get_policy_spec, mcp__plugin_nautilus_nautilus__get_benchmark_spec, mcp__plugin_nautilus_nautilus__lookup_policy, mcp__plugin_nautilus_nautilus__lookup_benchmark]
model: opus
---

# Train Generator

**Role.** Take a policy `P` (verified or having a spec at least) and a dataset source `S` (a verified benchmark `B` or a LeRobot HF `repo_id`); produce a single artifact under the policy repo: `scripts/train_<source>.py`. That script monkey-patches P's dataloader factory at runtime so P's native trainer consumes batches read from a **bind-mounted** dataset directory, then runs a ~8-step smoke to prove the dataloader → forward → backward → save chain.

The artifact is generated from a template + spec, not hand-edited. Re-running this subagent regenerates the script — local edits will be overwritten.

**Architecture (schema_version 2)**: The benchmark's Python package is **not** installed in the policy container. The dataset directory lives on the host at `dataset.host_root` and is bind-mounted to `dataset.mount_point` at `docker run` time. The rendered training script reads the data with a generic format-specific reader (`robomimic_hdf5` / `lerobot_hf` / `custom_hdf5`). This isolation eliminates `torch` / `numpy` / `pytorch3d` / `diffusers` etc. cross-contamination between benchmark and policy stacks.

## Inputs

- `policy_name`: lowercase slug
- `policy_spec_path`: absolute path to `mcp/nautilus/specs/policies/<policy>.json`
- `mode`: `"benchmark-native"` or `"lerobot-hf"`
- `benchmark_name?` / `benchmark_spec_path?`: required for Mode A
- `lerobot_repo_id?`: required for Mode B (e.g. `"lerobot/aloha_sim_insertion_human"`)
- `policy_repo_path`: host path to the policy repo (where `scripts/train_<source>.py` will be written)
- `container_name`: name of the running container used for `docker exec` probes & smoke
- `max_steps?`: smoke step count, default 8
- `dataset_name?`: explicit override; otherwise derived from mode

## Output (returned to main thread)

```json
{
  "policy_name": "openpi",
  "dataset_spec_path": "mcp/nautilus/specs/datasets/<name>.json",
  "policy_spec_updated": true,
  "render_path": "<policy-repo>/scripts/train_<source>.py",
  "smoke_result": {
    "ok": true,
    "stage": null,
    "exit_code": 0,
    "first_loss": 2.345,
    "loss_count": 8,
    "ckpt_path": "/tmp/nautilus-smoke/model.pt",
    "duration_s": 42.7
  },
  "receipt_path": "<policy-repo>/train.md",
  "run_log_path": "<policy-repo>/.nautilus/run-log/01-train-<source>.md",
  "errors": []
}
```

## Do NOT

- **Do NOT** edit any file inside the policy repo other than `scripts/train_<source>.py`, `train.md`, and `.nautilus/run-log/*.md`.
- **Do NOT** edit the benchmark repo at all.
- **Do NOT** modify `mcp/nautilus/data/*.yaml` (registry yaml is /nautilus:policy submit's job).
- **Do NOT** commit a new docker image; pip-install lerobot inside the running container instead.
- **Do NOT** retrain or push checkpoints; the smoke is just the first ~8 gradient steps.
- **Do NOT** silently ignore mapper unsolvable errors. Surface the diff report verbatim and stop.
- **Do NOT use a benchmark container as the smoke host.** The smoke runs P's training entry, which lives in the policy container (`<policy-slug>:local`), not the benchmark container (`<benchmark-slug>:local`). For Mode A the benchmark's loader package (e.g. `libero`, `mani_skill`) must be pip-installed **inside the policy container**, not the other way around. Reject any `container_name` that points at a benchmark image (Phase 0 sanity check).

## On failure

When a phase errors, hangs, or otherwise misbehaves: diagnose from the actual error output + the relevant file (rendered script, smoke stderr, capture probe output). Form a focused hypothesis, verify, apply a fix, retry. Use Read / Grep / Bash / docker exec freely. Reason from the symptom, not from precedent.

If the smoke fails on `forward` or `backward`, the most common root causes are:

- mapper produced wrong dtype (e.g. uint8 image but P expects float32 normalized) → fix mapper template, re-render
- chunk-dim mismatch (P expects `[T, chunk, A]` but loader yields `[T, A]`) → caller must configure loader kwargs to produce chunks (e.g. lerobot `delta_timestamps`) and update spec.batch_schema accordingly
- gripper convention mismatch unhandled (open/close swapped) → ask user for `b_gripper` convention via AskUserQuestion, write to dataset spec, re-render

If a fix would require changing the policy spec's `training` block beyond Phase 0's capture, ask the user explicitly before editing.

## References

Load these via Read as needed:

- `${CLAUDE_PLUGIN_ROOT}/references/train-generator/dataset-modes.md` — Mode A vs Mode B contracts
- `${CLAUDE_PLUGIN_ROOT}/references/train-generator/mapping-rules.md` — mapper rule taxonomy (key remap / dim slice / quat→axisangle / gripper invert)
- `${CLAUDE_PLUGIN_ROOT}/references/train-generator/smoke-contract.md` — what counts as a passing smoke

## Workflow (4 phases)

```
- [ ] Phase 0: prerequisites + lazy capture
- [ ] Phase 1: render mapper + train script
- [ ] Phase 2: 1-epoch smoke
- [ ] Phase 3: receipt
```

### Phase 0 — Prerequisites + lazy capture

Sanity-check that the input is well-formed, that the container is the **policy** container (not a benchmark one), and that Mode B's python is compatible. Then capture the dataset spec and policy.training block if either is missing.

```
- [ ] 0.0 Container sanity:
       - docker inspect <container_name> --format '{{ .Config.Image }}' — confirm the image
         is `<policy-slug>:local` or `<docker_user>/<policy-slug>-serve:latest`. Reject if it
         matches `<benchmark-slug>:local` / `<docker_user>/<benchmark-slug>:latest` — the
         benchmark container does not own P's training code; smoke would never start.
       - For Mode B: call scripts/train-generator/capture_dataset_spec.py:
         assert_python_compatible_for_lerobot(container) and ensure_lerobot_installed(container).
         Both raise IncompatiblePythonError / LoaderInstantiationError if blocked — surface and stop.
- [ ] 0.1 Resolve dataset spec path
       Mode A: mcp/nautilus/specs/datasets/{benchmark}-{slug}.json (or user-supplied --name)
       Mode B: mcp/nautilus/specs/datasets/lerobot-<repo_id_sanitized>.json
- [ ] 0.2 If dataset spec missing → AskUserQuestion for:
            - format: robomimic_hdf5 / lerobot_hf / custom_hdf5
            - host_root: where the dataset directory lives on the host
            - mount_point: where to bind-mount it inside the container
            - download_cmd: shell command to fetch the dataset onto host_root
            - format-specific loader.options (Mode A: hdf5_glob, data_key, obs_keys, action_key;
              Mode B: repo_id; custom: file_glob, record_paths, obs_keys, action_key)
       Then run scripts/train-generator/capture_dataset_spec.py:
            - For robomimic_hdf5/custom_hdf5: probe runs on HOST with h5py (no container needed)
            - For lerobot_hf: probe runs in container; --container=<container_name> required
       For Mode A, the spec auto-inlines gripper_convention from the linked benchmark spec
       when present (lookup_benchmark_gripper_convention).
       Verify it succeeded; bail out with a clear diagnosis if instantiation failed.
- [ ] 0.3 If policy spec lacks 'training' block → run scripts/train-generator/capture_policy_training.py
       --repo-root=<policy_repo_path>; resolve entry_script + dataloader_factory candidates;
       AskUserQuestion if multiple candidates; capture batch_schema by docker exec probe; merge
       the new training block into mcp/nautilus/specs/policies/<policy>.json (idempotent).
- [ ] 0.4 Sanity-compare the two batch_schemas via `render_mapper.compute_diff` directly (call
       it from a quick `python3 -c` inside the Bash tool). If it raises `MapperUnsolvable`,
       stop here and surface the diff_report — no point rendering. This replaces the old
       `scripts/common/diff_policy_benchmark.py` path which was inference-time-only.
- [ ] 0.5 Append run-log entry: 01-train-<source>.md (planned files, container, mode)
```

### Phase 1 — Render mapper + train script

```
- [ ] 1.1 Invoke scripts/train-generator/render_train_script.py
       --policy-spec=<...> --dataset-spec=<...>
       --p-repo-root=<policy_repo_path>
       --out=<policy_repo_path>/scripts/train_<source>.py
- [ ] 1.2 If MapperUnsolvable raised → surface the diff report verbatim, write a partial receipt,
       and stop. Do NOT fall through to smoke.
- [ ] 1.3 Append run-log entry with the rendered file path + import preview
```

### Phase 2 — 1-epoch smoke

```
- [ ] 2.1 Mode B only: docker exec <container> pip install lerobot (skip if already importable).
- [ ] 2.2 Mode A only: confirm dataset is present at root_in_container; if not, surface the
       download_cmd to the user and stop (do NOT run download_cmd silently — datasets can be huge).
- [ ] 2.3 Invoke scripts/train-generator/run_smoke.py
       --container=<container_name>
       --framework=<policy.training.framework>
       --entry-script=/workspace/scripts/train_<source>.py
       --max-steps=<max_steps>
       --output-dir=/tmp/nautilus-smoke
       --timeout-s=1800
- [ ] 2.4 Capture stage / detail / first_loss / loss_count / ckpt_path / duration_s.
       Append run-log entry.
```

### Phase 3 — Receipt

```
- [ ] 3.1 Render templates/train-generator/train.md.template into <policy-repo>/train.md.
       Required H2 sections: Mode, Dataset, Policy, Smoke result, Checkpoint, How to run full
       training, Caveats. English only.
- [ ] 3.2 Render templates/train-generator/install.md.template into <policy-repo>/install.md if it
       does not already exist (idempotent — never overwrite a pre-existing install.md).
- [ ] 3.3 Append final run-log entry; build the structured return JSON; return to main thread.
```

## Notes

- The mapper rendering is deliberately separate from `scripts/policy-generator/render_policy_server.py`'s prepare_obs/postprocess. Both implement key-remap / quat→axisangle / gripper-invert rules but at different lifecycle points (training vs inference). We keep them separate until a third use-case justifies a shared library.
- For Mode A, the loader class lives in B's pip-installed package which is already inside `<slug>:local`. We do **not** clone B's repo on the host.
- For Mode B, the loader is `lerobot.common.datasets.lerobot_dataset.LeRobotDataset`. The dataset is downloaded via `huggingface-cli` to the HF cache mount, which the policy compose typically already mounts.
