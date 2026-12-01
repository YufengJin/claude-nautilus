# Dataset sources and the capture call

Read this before running `lib/train-generator/capture_dataset_spec.py`; it is
where `--format` and `--loader-options` are decided.

## The architecture the spec describes

The dataset stays on the host at `host_root` and is bind-mounted to `mount_point`;
the rendered script reads it with one of three generic readers, never the
benchmark's package. So `download_cmd` runs **on the host**, and it is the user
who runs it.

## Two sources

**`benchmark-native`** — demonstrations that ship with, or are downloaded by, a
verified benchmark. With `--linked-benchmark <name>`, capture copies that
benchmark's `action.gripper` into the dataset spec as `gripper_convention`. In every
other case capture leaves that out: write its `open`, `close` and `index`
into the spec from the dataset's own documentation or data.

**`lerobot-hf`** — any LeRobot dataset on HuggingFace. Requires `--container`,
because the schema is probed by instantiating `LeRobotDataset` inside the policy
container; capture installs `lerobot` there if it is missing. It raises
`IncompatiblePythonError` before probing when the container's Python is older
than 3.12.

## Three formats, and what each reader consumes

`--format` selects the reader snippet (`assets/readers/*.py.snippet`) inlined into
the rendered script. `--loader-options` is a JSON object. Only these keys reach
the reader; any other is stored in the spec and ignored by the render:

| `--format` | `--loader-options` keys | Probes on |
|---|---|---|
| `robomimic_hdf5` | `hdf5_glob`, `data_key`, `obs_keys`, `action_key`, `horizon` (default 4), `n_obs_steps` (default 1) | host |
| `lerobot_hf` | `repo_id` (required) | container |
| `custom_hdf5` | `file_glob`, `record_paths`, `obs_keys`, `action_key` | host |

Choose by the layout on disk. `robomimic_hdf5` reads
`<data_key>/<demo>/{<action_key>, obs/<key>}`, with `data_key` `data` by default.
`custom_hdf5` reads any other HDF5: `record_paths` names the groups, each one
record holding `action_key` and every `obs_keys` entry.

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
`mcp/nautilus/specs/datasets/<name>.json`; without `--force`, an existing spec is
left as it is and nothing is probed.

The spec's `batch_schema` describes what the rendered reader yields per record:
one entry per flat dotted key, with `dtype` and `shape` (leading `null` for the
dynamic dimension), plus optional `kind` and `notes`. Neither capture probe sets
those two, and the mapper reads them: fill in `kind` on every key, in this spec
and in the policy's `training.batch_schema`.

## Out of scope

Report these as unsupported, name the supported sources above, and stop; never
improvise a reader.

- RLDS / TFDS, D4RL / Minari.
- Pickle or npz archives, and any format with no HDF5 or LeRobot representation.
- Blends of two datasets.
