---
description: Train a verified policy on a benchmark's native dataset (Mode A) or a HuggingFace LeRobot dataset (Mode B). Uses the policy's own training code, replaces only the dataloader with a generated mapper, and runs a 1-epoch smoke. Use when the user types /nautilus:train policy=A benchmark=B or /nautilus:train policy=A lerobot=<hf_repo_id>.
argument-hint: "policy=<policy-name> (benchmark=<benchmark-name> | lerobot=<hf_repo_id>)"
---

# /nautilus:train — Policy × Dataset Training Pipeline

Generate a parallel training script `<policy-repo>/scripts/train_<source>.py` that calls into the policy's native trainer with a benchmark- or LeRobot-derived dataloader; run it for ~8 steps as a smoke test; emit a receipt. The user is expected to detach the full training run themselves — this command only proves the pipeline.

## Action

### Step 1 — parse arguments

Expected forms:

- `policy=<name> benchmark=<name>` — Mode A (benchmark-native dataset)
- `policy=<name> lerobot=<hf_repo_id>` — Mode B (LeRobot HF dataset)

Reject mixed `benchmark=` + `lerobot=` and missing `policy=`. Normalize the dataset spec name:

- Mode A → `name = "{benchmark}-train"` (or accept `name=` override; e.g. `"maniskill-pickcube-rgbd"`)
- Mode B → `name = "lerobot-{repo_id_sanitized}"`

### Step 2 — fetch policy spec

Call `mcp__plugin_nautilus_nautilus__get_policy_spec` with `{name: <policy>}`. If `not found`, tell the user the policy must be verified (or at least have a spec at `mcp/nautilus/specs/policies/<policy>.json`); stop.

### Step 3 — dispatch train-generator subagent

Use the Agent tool with `subagent_type="train-generator"`. Pass:

- `policy_name`, `policy_spec_path`
- `mode` ∈ {`benchmark-native`, `lerobot-hf`}
- For Mode A: `benchmark_name`, `benchmark_spec_path`
- For Mode B: `lerobot_repo_id`
- `policy_repo_path` (host path; ask the user if unknown)
- `container_name` (host's running container for the **policy**; if the policy's compose isn't up, ask the user to start it via `<policy-repo>/docker/docker-compose.yaml` first). Must NOT be a benchmark container — train runs P's training code, which only the policy container has. The subagent rejects benchmark images at Phase 0.
- `max_steps` (default 8)

The subagent runs Phase 0 (lazy capture of dataset + policy.training specs if missing), Phase 1 (render `scripts/train_<source>.py`), Phase 2 (1-epoch smoke), Phase 3 (receipt). It returns a structured result containing dataset spec path, render path, smoke result, ckpt path.

### Step 4 — surface result

Print the subagent's structured result. If `smoke_result.ok == True`, also print the detach command for full training (the subagent embeds it in `train.md`). If `smoke_result.ok == False`, print the failure stage + tail of stderr and tell the user the receipt at `<policy-repo>/train.md` has the full diagnostics.

## Constraints

- This command does **not** modify the policy's source files. It only writes a parallel script under `<policy-repo>/scripts/` and a receipt at `<policy-repo>/train.md`.
- This command does **not** push images, modify `mcp/nautilus/data/*.yaml`, or touch the verified registry. It only writes/updates **specs** under `mcp/nautilus/specs/{datasets,policies}/`.
- The base image is the env-generator's `<slug>:local`. **Datasets are bind-mounted from host** (`dataset.host_root` → `dataset.mount_point`); the benchmark's Python package is NOT installed in the policy container. Mode B (lerobot_hf) installs `lerobot` inside the container at runtime (not committed to image).
- 1-epoch smoke is ~8 steps with a 30-min timeout. Real training is the user's job, run as `docker exec -d ...` with `--max-steps <large>`.
