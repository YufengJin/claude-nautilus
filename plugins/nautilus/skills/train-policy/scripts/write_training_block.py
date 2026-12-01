#!/usr/bin/env python3
"""Fill in a policy spec's `training` block: entry script, dataloader factory,
framework, and a batch schema probed from one real batch inside the container.

The steps are functions in `lib/train-generator/capture_policy_training.py`;
this is their command line.

Ambiguity is never resolved by guessing. When more than one function in the
entry script looks like a dataloader factory, this exits 3 and prints the
candidates; the caller asks the user and re-runs with --factory.

Output is a single JSON object on stdout. Exit status:
    0  training block present in the spec (written, or already there)
    2  the container probe failed -- `error` holds the container's message
    3  entry script or factory could not be resolved unambiguously
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# The plugin's lib/ lives three directories above this one:
# plugins/nautilus/skills/train-policy/scripts/ -> plugins/nautilus/
_LIB = Path(__file__).resolve().parents[3] / "lib" / "train-generator"
if not _LIB.is_dir():  # pragma: no cover - only fires on a broken install
    raise SystemExit(f"cannot find the plugin's lib/train-generator at {_LIB}")
sys.path.insert(0, str(_LIB))

import capture_policy_training as cpt  # noqa: E402


def _fail(code: int, **payload) -> int:
    print(json.dumps({"ok": False, **payload}, indent=2))
    return code


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--repo-root", required=True, help="policy repo on the host")
    p.add_argument("--spec", required=True, help="mcp/nautilus/specs/policies/<policy>.json")
    p.add_argument("--container", required=True, help="running POLICY container")
    p.add_argument("--framework", required=True, choices=["pytorch", "jax"])
    p.add_argument("--entry-script", default=None,
                   help="path relative to --repo-root; discovered when omitted")
    p.add_argument("--factory", default=None,
                   help="dotted dataloader factory; discovered when omitted")
    p.add_argument("--policy-class", default=None, help="dotted policy class, if known")
    p.add_argument("--config-schema", default=None,
                   help="dotted dataclass documenting the trainer's config surface")
    p.add_argument("--sys-path", action="append", default=[], metavar="PATH",
                   help="extra sys.path entry inside the container; repeatable")
    p.add_argument("--pre-argv", action="append", default=[], metavar="ARG",
                   help="argv the trainer needs before it builds the model; repeatable. "
                        "Write a dash-prefixed value as --pre-argv=--ckpt_dir, or argparse "
                        "eats it as one of these options")
    p.add_argument("--timeout-s", type=int, default=120)
    p.add_argument("--force", action="store_true",
                   help="overwrite an existing training block")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    repo_root = Path(args.repo_root).expanduser().resolve()
    spec_path = Path(args.spec).expanduser()

    if not spec_path.is_file():
        return _fail(3, error=f"policy spec not found: {spec_path}")
    try:
        if not isinstance(json.loads(spec_path.read_text()), dict):
            raise ValueError("not a JSON object")
    except ValueError as e:
        return _fail(3, error=f"policy spec is unusable: {spec_path}: {e}")

    # 1. Entry script.
    if args.entry_script:
        entry = (repo_root / args.entry_script).resolve()
        if not entry.is_file():
            return _fail(3, error=f"--entry-script does not exist: {entry}")
    else:
        try:
            entry = cpt.find_entry_script(repo_root)
        except cpt.EntryScriptNotFound as e:
            return _fail(3, error=str(e),
                         hint="pass --entry-script <path relative to --repo-root>")
    if not entry.resolve().is_relative_to(repo_root):
        return _fail(3, error=f"entry script is outside {repo_root}: {entry.resolve()}")

    # 2. Dataloader factory. One candidate is an answer; anything else is a question.
    if args.factory:
        factory = args.factory
    else:
        candidates = cpt.find_dataloader_factory_candidates(entry, repo_root)
        if len(candidates) != 1:
            return _fail(
                3,
                error=f"{len(candidates)} dataloader factory candidates in {entry}",
                entry_script=str(entry.relative_to(repo_root)),
                candidates=candidates,
                hint="ask which one the trainer calls, then re-run with --factory <dotted>",
            )
        factory = candidates[0]

    # 3. One real batch, from the trainer's own factory, inside the container.
    try:
        probe = cpt.probe_batch_schema_in_container(
            args.container, factory, timeout_s=args.timeout_s,
            sys_paths=args.sys_path, argv=args.pre_argv)
    except Exception as e:
        return _fail(2, error=f"{type(e).__name__}: {e}", factory=factory)

    # 4. Merge. Keys are exactly those the policy spec schema allows.
    block = {
        "entry_script": str(entry.relative_to(repo_root)),
        "dataloader_factory": factory,
        "framework": args.framework,
        "batch_schema": probe["batch_schema"],
    }
    if probe["nested"]:
        block["batch_structure"] = "nested"
    if args.config_schema:
        block["config_schema"] = args.config_schema
    if args.policy_class:
        block["policy_class"] = args.policy_class
    if args.sys_path:
        block["sys_paths"] = list(args.sys_path)
    if args.pre_argv:
        block["pre_instantiate_argv"] = list(args.pre_argv)

    written = cpt.update_policy_spec(spec_path, block, force=args.force)
    print(json.dumps({
        "ok": True,
        "written": written,
        "spec": str(spec_path),
        "note": None if written else
                "spec already had a training block; re-run with --force to replace it",
        "training": json.loads(spec_path.read_text())["training"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
