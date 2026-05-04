# Dataset modes — Mode A vs Mode B (schema_version 2 / bind-mount)

> **schema_version 2 architecture**: Datasets live on the host at
> `dataset.host_root` and are bind-mounted into the policy container at
> `dataset.mount_point` at `docker run` time. The benchmark's Python package
> is **not** installed in the policy container. The rendered training script
> reads the data with one of three format-specific generic readers:
> `robomimic_hdf5` / `lerobot_hf` / `custom_hdf5`.



`/nautilus:train` supports exactly two dataset sources. Anything else is out of scope; rejecting unsupported sources keeps the contract simple.

## Mode A — `benchmark-native`

The dataset comes from a verified benchmark `B`. The benchmark's pip-installed package (already in `<slug>:local`) provides:

- a `Dataset` class loadable via `from <package>.dataset import <Cls>`
- a download command (often `python -m <package>.utils.download_demo <task>`)
- a fixed root path inside the container

Examples in our registry as of 2026-05-03:

| benchmark | loader class | download command |
|-----------|--------------|------------------|
| maniskill | `mani_skill.trajectory.dataset.ManiSkillTrajectoryDataset` | `python -m mani_skill.utils.download_demo <env-id>` |
| libero | `libero.lifelong.datasets.SequenceDataset` | (HDF5 ships with repo at `libero/datasets/`) |
| robocasa | `robomimic.utils.dataset.SequenceDataset` | (download via repo's setup script) |
| robotwin | `robotwin_dataset.RobotwinDataset` (repo-local) | (HDF5 in repo) |
| act | `act.utils.episodic_dataset.EpisodicDataset` | (HDF5 in repo) |

Mode A produces a dataset spec with:

- `source: "benchmark-native"`
- `linked_benchmark: <name>`  (matches benchmark registry)
- `loader.import_path: "<dotted_path_to_class>"`
- `loader.init_kwargs_template: { ... }`  (uses `{root}` placeholder)

## Mode B — `lerobot-hf`

The dataset is any LeRobot dataset published on HuggingFace, e.g. `lerobot/aloha_sim_insertion_human`. The loader is always `lerobot.common.datasets.lerobot_dataset.LeRobotDataset`.

If the policy container does not already have lerobot installed, `/nautilus:train` runs `docker exec <container> pip install lerobot` once before the smoke. This is **not** committed to the image — re-running the train command in a fresh container will re-install.

**Prerequisite — Python >= 3.12.** lerobot >= 0.5.0 requires Python >= 3.12. `/nautilus:train` Phase 0 calls `assert_python_compatible_for_lerobot()` and aborts with a clear `IncompatiblePythonError` message if the policy container's `python3` is older. Re-build the policy container on a python>=3.12 base (re-run env-generator) or fall back to Mode A.

Mode B produces a dataset spec with:

- `source: "lerobot-hf"`
- `linked_benchmark: null`
- `loader.import_path: "lerobot.common.datasets.lerobot_dataset.LeRobotDataset"`
- `loader.init_kwargs_template: { "repo_id": "<org/name>" }`

## Out of scope (explicitly)

- RLDS / TFDS datasets — would need a separate adapter; not currently supported.
- D4RL / Minari — same.
- Pure pickle / npz / custom HDF5 with no installed loader — `/nautilus:train` aborts and tells the user to (a) provide a benchmark `B` whose package contains a loader for this format, or (b) republish the dataset in LeRobot format.
- Mixed dataset blends (concat of B1 + B2) — not currently supported. Run `/nautilus:train` separately on each, or write a wrapper dataset class.
