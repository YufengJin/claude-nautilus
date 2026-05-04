#!/usr/bin/env python3
"""Phase 1 helper: scan a policy repo, find inference entry points, emit a draft model spec.

This script is BEST-EFFORT — it does not import the repo. It reads files
and applies grep heuristics to surface candidate inference modules /
callables / checkpoint defaults. The output is a JSON file at
`~/.claude/skills/policy-generator/registry/<name>.draft.json` that
the SKILL.md workflow then surfaces to the user for review and editing.

The renderer (render_policy_server.py) refuses to load `.draft.json`
files, forcing a deliberate user confirmation step where the spec is
renamed to `<name>.json`.

Usage:
    python extract_inference.py /home/yjin/repos/openvla-oft \\
        --model-name openvla-oft \\
        [--registry-dir ~/.claude/skills/policy-generator/registry]
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


CANDIDATE_FILE_GLOBS = (
    "scripts/*serve*.py",
    "scripts/*deploy*.py",
    "scripts/*inference*.py",
    "scripts/*rollout*.py",
    "vla-scripts/*serve*.py",
    "vla-scripts/*policy_server*.py",
    "vla-scripts/*deploy*.py",
    "vla-scripts/*inference*.py",
    "examples/*serve*.py",
    "examples/*policy*.py",
    "deploy/*.py",
)

INFERENCE_FN_PATTERNS = (
    re.compile(r"def\s+(get_vla_action|predict_action|select_action|compute_action|infer)\s*\("),
    re.compile(r"def\s+([a-z_]*action[a-z_]*|policy)\s*\([^)]*obs"),
)

INIT_FN_PATTERNS = (
    re.compile(r"def\s+(get_vla|get_processor|get_action_head|get_proprio_projector|get_model|build_policy|load_policy|load_checkpoint)\s*\("),
)

CHECKPOINT_PATTERNS = (
    re.compile(r"--pretrained_checkpoint[^\n]*?default\s*=\s*[\"']([^\"']+)[\"']"),
    re.compile(r"--checkpoint[^\n]*?default\s*=\s*[\"']([^\"']+)[\"']"),
    re.compile(r"['\"]?(?:moojink|openvla|stabilityai|google|meta-llama|huggingface)/[\w._-]+['\"]?"),
)


def _scan_files(repo: Path) -> List[Path]:
    files: List[Path] = []
    for pat in CANDIDATE_FILE_GLOBS:
        files.extend(repo.glob(pat))
    return sorted(set(p for p in files if p.is_file()))


def _grep_first(patterns, text: str) -> Optional[str]:
    for p in patterns:
        m = p.search(text)
        if m:
            return m.group(1)
    return None


def _grep_all(patterns, text: str) -> List[str]:
    out: List[str] = []
    for p in patterns:
        out.extend(p.findall(text))
    return list(dict.fromkeys(out))  # dedupe, preserve order


def _module_path_for_callable(repo: Path, callable_name: str) -> Optional[str]:
    """Find which Python file in the repo defines `def callable_name(`."""
    pat = re.compile(rf"def\s+{re.escape(callable_name)}\s*\(")
    for src in repo.rglob("*.py"):
        try:
            if pat.search(src.read_text(errors="ignore")):
                rel = src.relative_to(repo).with_suffix("")
                return str(rel).replace("/", ".")
        except Exception:
            continue
    return None


# Per-benchmark anchor docs that, when present at the repo root, almost
# always imply training on that benchmark. These are the highest-precision
# signal sources — repos like openvla-oft / lerobot ship a dedicated
# LIBERO.md / ALOHA.md / DROID.md per benchmark family.
BENCHMARK_DOC_FILES = {
    "libero":   "LIBERO.md",
    "aloha":    "ALOHA.md",
    "droid":    "DROID.md",
    "robocasa": "ROBOCASA.md",
    "rlbench":  "RLBENCH.md",
    "calvin":   "CALVIN.md",
}

# Recognised checkpoint URL prefixes — extends CHECKPOINT_PATTERNS above
# with gs:// (openpi-style) and explicit weight-file http(s) suffixes.
CHECKPOINT_URL_PATTERNS = (
    re.compile(r"(gs://[\w./_-]+)"),
    re.compile(
        r"\b((?:moojink|openvla|stabilityai|google|meta-llama|huggingface|"
        r"haosulab|physical-intelligence|ARISE-Initiative)/[\w._-]+)"
    ),
    re.compile(
        r"(https?://[\w./?=&_-]+(?:\.zip|\.tar|\.pt|\.ckpt|\.safetensors))"
    ),
)


def _extract_training_info(repo: Path) -> Dict[str, Any]:
    """Phase 1 best-effort scrape of training history + released checkpoints.

    Two outputs:
      * ``trained_on_benchmarks`` — sorted list of lowercase benchmark family
        names. Sourced from (a) per-benchmark anchor docs at repo root
        (LIBERO.md / ALOHA.md / ...) and (b) checkpoint URL infix matching.
      * ``released_checkpoints`` — list of ``{name, url, format, [benchmark]}``
        objects scraped from the README plus any per-benchmark .md files.
        ``format`` is one of huggingface / gcs / http; ``benchmark`` is filled
        only when the URL infix unambiguously matches one of BENCHMARK_DOC_FILES.

    Both are descriptive metadata — the renderer never reads them. The user
    sees them on first inspection of the draft so they don't have to grep
    READMEs themselves.
    """
    benchmarks: List[str] = []
    checkpoints: List[Dict[str, Any]] = []

    # Signal 1: per-benchmark anchor doc files at repo root.
    for bench, fname in BENCHMARK_DOC_FILES.items():
        if (repo / fname).is_file():
            benchmarks.append(bench)

    # Signal 2: README + per-benchmark anchor docs grep for ckpt URLs.
    readme_files = [repo / "README.md"]
    for b in benchmarks:
        readme_files.append(repo / BENCHMARK_DOC_FILES[b])

    for f in readme_files:
        if not f.is_file():
            continue
        try:
            text = f.read_text(errors="ignore")
        except OSError:
            continue
        for pat in CHECKPOINT_URL_PATTERNS:
            for m in pat.finditer(text):
                url = m.group(1)
                if url.startswith("gs:"):
                    fmt = "gcs"
                elif url.startswith(("http://", "https://")):
                    fmt = "http"
                else:
                    fmt = "huggingface"
                # Best-effort benchmark inference from URL infix.
                infix = url.lower()
                bench_match = next(
                    (b for b in BENCHMARK_DOC_FILES if b in infix), None
                )
                if bench_match and bench_match not in benchmarks:
                    benchmarks.append(bench_match)
                entry: Dict[str, Any] = {
                    "name": url.rsplit("/", 1)[-1],
                    "url": url,
                    "format": fmt,
                }
                if bench_match:
                    entry["benchmark"] = bench_match
                checkpoints.append(entry)

    # Dedupe checkpoints by url, preserve insertion order.
    seen_urls: set = set()
    unique: List[Dict[str, Any]] = []
    for c in checkpoints:
        if c["url"] not in seen_urls:
            seen_urls.add(c["url"])
            unique.append(c)

    return {
        "trained_on_benchmarks": sorted(set(benchmarks)),
        "released_checkpoints": unique,
    }


def extract(repo: Path) -> Dict[str, Any]:
    candidates = _scan_files(repo)
    inference_callables: List[str] = []
    init_callables: List[str] = []
    checkpoints: List[str] = []
    inference_script: Optional[Path] = None

    for f in candidates:
        text = f.read_text(errors="ignore")
        cands = _grep_all(INFERENCE_FN_PATTERNS, text)
        if cands and inference_script is None:
            inference_script = f
        inference_callables.extend(cands)
        init_callables.extend(_grep_all(INIT_FN_PATTERNS, text))
        checkpoints.extend(_grep_all(CHECKPOINT_PATTERNS, text))

    # Pick best guesses (first occurrences win).
    callable_name = inference_callables[0] if inference_callables else "<UNKNOWN>"
    init_callables_unique = list(dict.fromkeys(init_callables))
    checkpoint_default = checkpoints[0] if checkpoints else "<UNKNOWN>"

    module = _module_path_for_callable(repo, callable_name) if callable_name != "<UNKNOWN>" else "<UNKNOWN>"

    training = _extract_training_info(repo)

    return {
        "candidate_scripts": [str(f.relative_to(repo)) for f in candidates],
        "inference_script": str(inference_script.relative_to(repo)) if inference_script else None,
        "inference_callable": callable_name,
        "inference_module": module,
        "init_callables": init_callables_unique,
        "checkpoint_default": checkpoint_default,
        "trained_on_benchmarks": training["trained_on_benchmarks"],
        "released_checkpoints": training["released_checkpoints"],
    }


def build_draft(repo: Path, model_name: str, found: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "model_name": model_name,
        "schema_version": 1,
        "captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "captured_from": {
            "repo_path": str(repo.resolve()),
            "inference_script": found.get("inference_script") or "<UNKNOWN>",
            "checkpoint_default": found.get("checkpoint_default") or "<UNKNOWN>",
        },
        "inference_entry": {
            "module": found.get("inference_module") or "<UNKNOWN>",
            "callable": found.get("inference_callable") or "<UNKNOWN>",
            "init_callables": found.get("init_callables") or [],
            "init_kwargs": {},
        },
        # Per-camera image keys may carry an optional `"preprocess"` list of
        # training-time tags that the renderer applies before the model sees
        # the image — e.g. `"preprocess": ["rotate_180"]` to fliplr+flipud
        # regardless of what the benchmark physically renders. Recognised tags
        # live in render_policy_server.py:_KNOWN_PREPROCESS_TAGS. Omit (or
        # leave empty) when the model expects raw benchmark frames.
        "expected_obs": {
            "<UNKNOWN_PRIMARY>": {"dtype": "uint8", "shape": [224, 224, 3], "required": True, "kind": "image_primary", "preprocess": []},
            "<UNKNOWN_WRIST>":   {"dtype": "uint8", "shape": [224, 224, 3], "required": True, "kind": "image_wrist",   "preprocess": []},
            "<UNKNOWN_STATE>":   {"dtype": "float64", "shape": [8], "required": False, "kind": "proprio_state"},
            "task_description":  {"dtype": "str", "required": True, "kind": "task_text"},
        },
        "action_output": {
            "shape": [7],
            "dtype": "float64",
            "controller": "<UNKNOWN>",
            # T11-001: don't claim a default for chunked-action fields — those are
            # policy-specific (OpenVLA-OFT chunks 8 steps, OpenPI 50, ACT 100…) and
            # silently writing False/1/1 lets the LLM skip them.  Force the human or
            # downstream LLM to pick a value.  render_policy_server.py:_require_filled
            # bails out cleanly if these are still "<UNKNOWN>" at render time.
            "is_chunk": "<UNKNOWN>",
            "chunk_horizon": "<UNKNOWN>",
            "execute_steps_default": "<UNKNOWN>",
            "gripper_convention": {"open": "<UNKNOWN>", "close": "<UNKNOWN>", "binary": "<UNKNOWN>"},
        },
        "compatible_benchmarks": [],
        "trained_on_benchmarks": found.get("trained_on_benchmarks") or [],
        "released_checkpoints": found.get("released_checkpoints") or [],
        "extra_notes": (
            "DRAFT — fill <UNKNOWN> fields, replace placeholder expected_obs keys with "
            "what the model actually consumes, and rename .draft.json -> .json before "
            "running render_policy_server.py."
        ),
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("repo", type=Path)
    p.add_argument("--model-name", required=True)
    p.add_argument("--registry-dir",
                   default=Path("~/.claude/skills/policy-generator/registry").expanduser(),
                   type=Path)
    p.add_argument("--print", dest="print_only", action="store_true",
                   help="print draft to stdout instead of writing to registry")
    args = p.parse_args()

    if not args.repo.is_dir():
        print(f"ERROR: {args.repo} not a directory", file=sys.stderr)
        return 1

    found = extract(args.repo)
    draft = build_draft(args.repo, args.model_name, found)

    if args.print_only:
        json.dump(draft, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0

    args.registry_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.registry_dir / f"{args.model_name}.draft.json"
    out_path.write_text(json.dumps(draft, indent=2) + "\n")
    print(f"✓ wrote {out_path}")
    print("\nNext steps:")
    print(f"  1. Review and edit {out_path}; fill every <UNKNOWN> and replace <UNKNOWN_*> keys.")
    print(f"  2. Rename to {args.model_name}.json once verified.")
    print(f"  3. Run render_policy_server.py --model-spec {args.registry_dir}/{args.model_name}.json --repo {args.repo}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
