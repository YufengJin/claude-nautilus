# Dataset sources and the capture call

Read this before running `lib/train-generator/capture_dataset_spec.py` — it is
where `--format` and `--loader-options` are decided, and a wrong choice there
surfaces much later as an unreadable dataset or an unsolvable mapper diff.

## The architecture the spec describes

The dataset stays on the host at `host_root` and is bind-mounted to `mount_point`;
the rendered script reads it with one of three generic readers, never the
benchmark's package. So `download_cmd` runs **on the host**, not in the
container, and it is the user who runs it.

## Two sources

**`benchmark-native`** — demonstrations that ship with, or are downloaded by, a
verified benchmark. Pass `--linked-benchmark <name>`; capture then copies that
benchmark's `action_spec.gripper_convention` into the dataset spec, which is what
later lets the mapper flip a gripper axis. Without the link you must supply the
convention yourself or accept that both sides are assumed identical.

**`lerobot-hf`** — any LeRobot dataset on HuggingFace, e.g.
`lerobot/aloha_sim_insertion_human`. Requires `--container`, because the schema is
probed by instantiating `LeRobotDataset` inside the policy container.

On an interpreter older than 3.12 capture raises `IncompatiblePythonError`
before probing; the SKILL's LeRobot gotcha has the two fixes.

## Three formats, and what each reader consumes

`--format` selects the reader snippet that gets inlined into the rendered script
(`assets/readers/*.py.snippet`). `--loader-options` is a JSON
object whose keys differ per format:

| `--format` | Reader | `--loader-options` keys | Probes on |
|---|---|---|---|
| `robomimic_hdf5` | `robomimic_hdf5.py.snippet` | `hdf5_glob`, `data_key`, `obs_keys`, `action_key` | host |
| `lerobot_hf` | `lerobot_hf.py.snippet` | `repo_id` (required) | container |
| `custom_hdf5` | `custom_hdf5.py.snippet` | `file_glob`, `record_paths`, `obs_keys`, `action_key` | host |

`robomimic_hdf5` covers the `data/demo_N/{actions, obs/<key>}` layout used by
LIBERO, RoboCasa, RoboTwin, ManiSkill and ACT-style repos. `custom_hdf5` is the
escape hatch for HDF5 that is not laid out that way: `record_paths` names the
datasets to read directly.

Extra keys are passed through to the reader, so loader-level fixes belong here.
`delta_timestamps` on a LeRobot dataset, for instance, is how you get chunked
actions when the policy expects `[T, chunk, A]` and the raw dataset yields
`[T, A]` — the mapper cannot synthesise a chunk dimension.

## The call

```
python3 lib/train-generator/capture_dataset_spec.py \
  --name <spec name> \
  --source benchmark-native|lerobot-hf \
  --format robomimic_hdf5|lerobot_hf|custom_hdf5 \
  --url <dataset page> \
  --download-cmd '<command the user runs on the host>' \
  --host-root <path on the host> \
  --mount-point <path inside the container> \
  --loader-options '{"hdf5_glob": "*.hdf5", ...}' \
  --captured-via train-policy \
  [--linked-benchmark <benchmark>] \
  [--container <policy container>] \
  [--out <path>] [--force]
```

Naming: `<benchmark>-<variant>` for benchmark-native (`maniskill-pickcube-rgbd`),
`lerobot-<sanitised repo id>` for LeRobot. Output lands in
`mcp/nautilus/specs/datasets/<name>.json` and is not overwritten without
`--force`; a second run is therefore free.

The written spec holds `batch_schema` — one entry per flat dotted key, with
`dtype`, `shape` (leading `null` for the dynamic time dimension) and an optional
`kind`. `kind` is what lets the mapper pair keys whose names differ, so fill it in
even when the pairing looks obvious.

## Out of scope

Reject these rather than improvising a reader; each needs an adapter that does not
exist yet, and a half-working one produces silently wrong batches.

- RLDS / TFDS, D4RL / Minari.
- Pickle or npz archives, and any format with no HDF5 or LeRobot representation.
- Blends of two datasets. Train on each separately, or have the user publish the
  blend as one LeRobot dataset.

The honest answer to an unsupported source is to say so and name the two ways out:
republish in LeRobot format, or point at a benchmark whose package already reads
it.
