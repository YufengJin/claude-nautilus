#!/usr/bin/env python3
"""Capture the training-side metadata for a policy repo and write it back into
mcp/nautilus/specs/policies/<policy>.json under the optional `training` block.

Two-stage discovery:
  1. Static — find_entry_script / find_dataloader_factory_candidates
     (file-system + AST grep, no container required)
  2. Dynamic — probe_batch_schema_in_container (docker exec; captures one
     batch from the trainer's dataloader factory)

Public surface:
    find_entry_script(repo_root) -> Path
    find_dataloader_factory_candidates(entry_script) -> list[str]
    probe_batch_schema_in_container(container, dotted_factory) -> dict
    update_policy_spec(spec_path, training_block) -> bool
    EntryScriptNotFound
"""
from __future__ import annotations

import ast
import json
import subprocess
from pathlib import Path
from typing import Iterator


class EntryScriptNotFound(RuntimeError):
    """No `train*.py` entry script could be located in repo_root."""


_ENTRY_GLOBS_RANKED = [
    # Highest priority — modern src layout
    "src/*/training/train.py",
    "src/*/training/train_*.py",
    "src/*/train.py",
    "src/*/train_*.py",
    # Middle — scripts directory
    "scripts/train.py",
    "scripts/train_*.py",
    # Fallback — root
    "train.py",
    "train_*.py",
]


def find_entry_script(repo_root: Path) -> Path:
    """Return the highest-priority training entry script under repo_root.

    Raises EntryScriptNotFound if no candidate matches any rank."""
    repo_root = Path(repo_root).resolve()
    for pattern in _ENTRY_GLOBS_RANKED:
        for hit in sorted(repo_root.glob(pattern)):
            if hit.is_file():
                return hit
    raise EntryScriptNotFound(
        f"no train*.py found under {repo_root} (searched: {_ENTRY_GLOBS_RANKED})"
    )


_FACTORY_NAME_PATTERNS = [
    "make_dataloader", "make_loader", "make_dataset_loader",
    "build_dataloader", "build_loader", "build_dataset",
    "create_loader", "create_dataloader", "create_dataset_loader",
    "get_dataloader", "get_loader", "get_data_iterator", "get_dataset",
]


def _iter_module_funcs(entry_script: Path) -> Iterator[str]:
    src = entry_script.read_text()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name


def find_dataloader_factory_candidates(
    entry_script: Path, repo_root: Path | None = None,
) -> list[str]:
    """Find function names in the entry script that look like dataloader factories.

    Bug 7 fix: when `repo_root` is provided, candidates are returned as fully
    dotted paths (e.g. `openpi.training.train.make_dataloader`) so the caller
    can store them straight into `policy.training.dataloader_factory` without
    further mangling. When `repo_root` is None, returns bare function names
    (legacy path, kept for backward-compat with early callers)."""
    entry_script = Path(entry_script)
    bare = [n for n in _iter_module_funcs(entry_script)
            if any(p in n for p in _FACTORY_NAME_PATTERNS)]
    if repo_root is None:
        return bare
    module = entry_script_to_dotted(entry_script, repo_root)
    return [f"{module}.{n}" for n in bare]


def entry_script_to_dotted(entry_script: Path, repo_root: Path) -> str:
    """Convert <repo>/src/openpi/training/train.py -> openpi.training.train.

    Strips a leading 'src/' so the dotted path imports correctly when src/ is on PYTHONPATH."""
    rel = Path(entry_script).resolve().relative_to(Path(repo_root).resolve())
    parts = list(rel.with_suffix("").parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    return ".".join(parts)


_PROBE_SCRIPT = r"""
import importlib, json, sys
factory_dotted = sys.argv[1]
mod_path, fn = factory_dotted.rsplit('.', 1)
try:
    mod = importlib.import_module(mod_path)
    factory = getattr(mod, fn)
    loader = factory() if callable(factory) else factory
    batch = next(iter(loader))
except Exception as e:
    print(json.dumps({'error': f'{type(e).__name__}: {e}'}))
    sys.exit(2)

def _serialize(rec):
    out = {}
    if isinstance(rec, dict):
        for k, v in rec.items():
            sub = _serialize(v)
            if isinstance(sub, dict):
                for sk, sv in sub.items():
                    out[f'{k}.{sk}'] = sv
            else:
                out[k] = sub
        return out
    dtype = str(getattr(rec, 'dtype', type(rec).__name__)).replace('torch.', '')
    shape = list(getattr(rec, 'shape', []))
    return {'dtype': dtype, 'shape': [None] + shape if shape else []}

leaves = _serialize(batch)
schema = {k: v for k, v in leaves.items() if isinstance(v, dict) and 'dtype' in v}
print(json.dumps({'batch_schema': schema}))
"""


def probe_batch_schema_in_container(
    container: str, dotted_factory: str, *, timeout_s: int = 120,
) -> dict:
    cmd = ["docker", "exec", "-i", container, "python3", "-c", _PROBE_SCRIPT, dotted_factory]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    if result.returncode != 0:
        last = (result.stdout or "").strip().split("\n")[-1] if result.stdout else ""
        try:
            err = json.loads(last).get("error", "<no error>")
        except Exception:
            err = (result.stderr or "").strip() or last
        raise RuntimeError(f"factory probe failed (rc={result.returncode}): {err}")
    return json.loads(result.stdout.strip().split("\n")[-1])


def update_policy_spec(spec_path: Path, training_block: dict, *, force: bool = False) -> bool:
    """Merge `training_block` into the policy spec. Return True if file changed.

    Idempotent: if spec already has a training block and not force, returns False."""
    spec_path = Path(spec_path)
    spec = json.loads(spec_path.read_text())
    if "training" in spec and not force:
        return False
    spec["training"] = training_block
    spec_path.write_text(json.dumps(spec, indent=2) + "\n")
    return True


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--repo-root", required=True)
    args = p.parse_args()
    entry = find_entry_script(Path(args.repo_root))
    cands = find_dataloader_factory_candidates(entry)
    print(json.dumps({
        "entry_script": str(entry.relative_to(Path(args.repo_root).resolve())),
        "dataloader_factory_candidates": cands,
    }, indent=2))


if __name__ == "__main__":
    main()
