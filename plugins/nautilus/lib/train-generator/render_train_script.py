#!/usr/bin/env python3
"""Render scripts/train_<source>.py for /nautilus:train (schema_version 2).

Inputs: dataset spec dict (v2: format + host_root + mount_point + loader.options),
policy spec dict (with `training` block), and the P repo root.

One outer template per trainer shape (factory patch, or Hydra `_target_`
override), shared by both dataset sources. The reader code is inlined from
`skills/train-policy/assets/readers/<format>.py.snippet`.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import sys
PLUGIN_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLUGIN_ROOT / "lib" / "train-generator"))
sys.path.insert(0, str(PLUGIN_ROOT / "lib" / "env-generator"))
import render_mapper  # noqa: E402
import render_base  # noqa: E402

TEMPLATES_DIR = PLUGIN_ROOT / "skills" / "train-policy" / "assets"
READERS_DIR = TEMPLATES_DIR / "readers"
FORMATS = ("robomimic_hdf5", "lerobot_hf", "custom_hdf5")


def select_reader_snippet(fmt: str) -> Path:
    if fmt not in FORMATS:
        raise ValueError(f"unknown dataset format: {fmt!r}")
    return READERS_DIR / f"{fmt}.py.snippet"


def _entry_script_to_dotted(entry_script: str) -> str:
    """Convert 'scripts/train.py' -> 'scripts.train'; strip leading 'src/'."""
    p = Path(entry_script)
    if p.is_absolute():
        raise ValueError(
            f"entry_script must be relative to the policy repo root, got "
            f"absolute path {entry_script!r}."
        )
    if p.suffix == ".py":
        p = p.with_suffix("")
    parts = list(p.parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    return ".".join(parts)


def _reader_substitutions(fmt: str, mount_point: str, options: dict[str, Any]) -> dict[str, str]:
    """Compute the per-format reader template substitutions.

    Each reader snippet defines its own placeholders; this function knows the
    full per-format contract and produces repr()-ready Python literal strings
    (repr, not json.dumps: JSON's true/null are not Python)."""
    out = {"MOUNT_POINT_REPR": repr(mount_point)}
    if fmt == "robomimic_hdf5":
        out.update({
            "LOADER_HDF5_GLOB_REPR":   repr(options.get("hdf5_glob", "*.hdf5")),
            "LOADER_DATA_KEY_REPR":    repr(options.get("data_key", "data")),
            "LOADER_OBS_KEYS_REPR":    repr(list(options.get("obs_keys", []))),
            "LOADER_ACTION_KEY_REPR":  repr(options.get("action_key", "actions")),
            "LOADER_HORIZON_REPR":     repr(int(options.get("horizon", 4))),
            "LOADER_N_OBS_STEPS_REPR": repr(int(options.get("n_obs_steps", 1))),
        })
    elif fmt == "lerobot_hf":
        if "repo_id" not in options:
            raise ValueError("lerobot_hf reader requires loader.options.repo_id")
        out.update({
            "LOADER_REPO_ID_REPR": repr(options["repo_id"]),
        })
    elif fmt == "custom_hdf5":
        out.update({
            "LOADER_FILE_GLOB_REPR":     repr(options.get("file_glob", "*.hdf5")),
            "LOADER_RECORD_PATHS_REPR":  repr(list(options.get("record_paths", []))),
            "LOADER_OBS_KEYS_REPR":      repr(list(options.get("obs_keys", []))),
            "LOADER_ACTION_KEY_REPR":    repr(options.get("action_key", "actions")),
        })
    else:
        raise ValueError(f"unknown format: {fmt!r}")
    return out


def detect_hydra_mode(entry_script_path: Path) -> bool:
    """Inspect a policy trainer entry .py file and return True if it uses
    @hydra.main (Hydra config + workspace pattern). The render path differs
    fundamentally between default and Hydra modes; see hydra-mode.md."""
    if not Path(entry_script_path).is_file():
        return False
    text = Path(entry_script_path).read_text(errors="ignore")
    return bool(re.search(r"^\s*@hydra\.main\b", text, re.MULTILINE))


def _module_safe(name: str) -> str:
    """A benchmark or dataset name as a legal Python module component.

    Hydra instantiates the generated adapter by dotted path, so the script's
    own filename becomes an import path: `libero-spatial` would yield
    `scripts.train_libero-spatial.NautilusAdapterDataset`, a syntax error at
    the import. The FILENAME is normalised, not only the import target, so the
    two agree.

    Anything that is not a letter, digit or underscore becomes `_`; a
    leading digit is prefixed, since `train_2d` is fine but a bare `2d`
    component is not.
    """
    safe = re.sub(r"[^0-9A-Za-z_]", "_", str(name))
    return f"_{safe}" if safe[:1].isdigit() else safe


def render(
    policy_spec: dict,
    dataset_spec: dict,
    p_repo_root: str | Path,
    out_path: Path | None = None,
    hydra_mode: bool | None = None,
) -> str:
    """Render the training script as a string. If out_path given, also write.

    Pass `hydra_mode=True/False` to force a mode; otherwise auto-detect by
    reading the entry_script file at <p_repo_root>/<training.entry_script>."""
    if "training" not in policy_spec:
        raise ValueError("policy_spec must include a 'training' block")
    if dataset_spec.get("schema_version", 1) < 2:
        raise ValueError(
            "dataset spec is schema_version 1 (loader.import_path-based). "
            "Re-capture with the v2 capture_dataset_spec.py."
        )

    fmt = dataset_spec["format"]
    reader_snippet = select_reader_snippet(fmt).read_text()

    training = policy_spec["training"]
    framework = training["framework"]
    factory = training["dataloader_factory"]
    entry_dotted = _entry_script_to_dotted(training["entry_script"])

    # Hydra detection (auto unless caller forced)
    if hydra_mode is None:
        entry_path = Path(p_repo_root) / training["entry_script"]
        hydra_mode = detect_hydra_mode(entry_path)

    options = (dataset_spec.get("loader") or {}).get("options") or {}

    # Inline reader-specific substitutions
    reader_subs = _reader_substitutions(fmt, dataset_spec["mount_point"], options)
    reader_block = reader_snippet
    for k, v in reader_subs.items():
        reader_block = reader_block.replace("{{" + k + "}}", v)

    # Mapper inline
    p_gripper = (policy_spec.get("action_output", {}) or {}).get("gripper_convention")
    b_gripper = dataset_spec.get("gripper_convention")
    mapper_block = render_mapper.render_full(
        training["batch_schema"],
        dataset_spec["batch_schema"],
        p_gripper=p_gripper,
        b_gripper=b_gripper,
        nested=training.get("batch_structure") == "nested",
    )

    # Outer filename
    if out_path is not None:
        rendered_filename = Path(out_path).name
    elif dataset_spec["source"] == "benchmark-native":
        rendered_filename = (
            f"train_{_module_safe(dataset_spec.get('linked_benchmark') or dataset_spec['name'])}.py"
        )
    else:
        repo_id = options.get("repo_id", dataset_spec["name"])
        suffix = repo_id.replace("/", "_").replace("-", "_")
        rendered_filename = f"train_lerobot_{_module_safe(suffix)}.py"

    if hydra_mode:
        template_name = "train_script_hydra.py.template"
    else:
        template_name = "train_benchmark.py.template"
    template = (TEMPLATES_DIR / template_name).read_text()

    # Hydra mode: the target is this file, under the repo's scripts/.
    adapter_target = f"scripts.{Path(rendered_filename).stem}.NautilusAdapterDataset"

    # v2: pull optional spec extensions
    sys_paths_extra = list(training.get("sys_paths") or [])
    pre_argv = list(training.get("pre_instantiate_argv") or [])
    sys_paths_block = "\n".join(
        f'sys.path.insert(0, {p!r})' for p in sys_paths_extra
    ) or "# (no extra sys_paths declared in policy spec)"
    # APPEND pre_argv to whatever the user passed (which already went through
    # parse_known_args at top of main); this preserves --max-steps etc. while
    # adding policy-mandated args like --ckpt_dir for argparse-in-build trainers.
    pre_argv_block = (
        f"sys.argv = sys.argv + {pre_argv!r}"
        if pre_argv else
        "pass  # no pre_instantiate_argv declared in policy spec"
    )

    # The repo mount and image dockerize-repo rendered: its probe.json project name,
    # whose default is the repo directory's name.
    probe = render_base.read_probe_json(Path(p_repo_root)) or {}
    project_name = render_base._slug(probe.get("project_name") or Path(p_repo_root).resolve().name)

    substitutions = {
        "POLICY_NAME": policy_spec["model_name"],
        "PROJECT_NAME": project_name,
        "DATASET_NAME": dataset_spec["name"],
        "FORMAT": fmt,
        "HOST_ROOT": dataset_spec["host_root"],
        "MOUNT_POINT": dataset_spec["mount_point"],
        "P_REPO_ROOT": str(p_repo_root),
        "P_DATALOADER_FACTORY": factory,
        "P_TRAINER_ENTRY_DOTTED": entry_dotted,
        "ADAPTER_TARGET_DOTTED": adapter_target,
        "FRAMEWORK": framework,
        "READER_BLOCK": reader_block.rstrip(),
        "MAPPER_BLOCK": mapper_block.rstrip(),
        "RENDERED_FILENAME": rendered_filename,
        "SYS_PATHS_BLOCK": sys_paths_block,
        "PRE_ARGV_BLOCK": pre_argv_block,
    }
    rendered = template
    for key, val in substitutions.items():
        rendered = rendered.replace("{{" + key + "}}", str(val))

    if out_path is not None:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered)

    return rendered


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--policy-spec", required=True)
    p.add_argument("--dataset-spec", required=True)
    p.add_argument("--p-repo-root", required=True)
    p.add_argument("--out", required=True)
    args = p.parse_args()

    pspec = json.loads(Path(args.policy_spec).read_text())
    dspec = json.loads(Path(args.dataset_spec).read_text())
    try:
        render(pspec, dspec, args.p_repo_root, Path(args.out))
    except render_mapper.MapperUnsolvable as e:
        print(f"MapperUnsolvable: {e}\n{e.diff_report}")
        sys.exit(1)
    print(f"[render_train_script] wrote {args.out}")


if __name__ == "__main__":
    main()
