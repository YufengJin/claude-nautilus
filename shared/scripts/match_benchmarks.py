#!/usr/bin/env python3
"""Phase 2 — auto-derive `compatible_benchmarks` for a policy spec.

Reads a `<name>.{draft.,}json` policy spec and the local benchmark spec
registry (`~/.claude/skills/benchmark-env-generator/registry/*.json`).
Returns a list of benchmark names whose obs/action contracts are compatible
with the policy, by three hard rules. The user reviews this list at Phase 3
(rename .draft.json → .json) and may add/remove manually.

Hard-rule compatibility (all three must hold):

  1. action_dim agrees:
     policy.action_output.shape[-1] == benchmark.action_spec.shape[-1]

  2. controller agrees (if both declare one):
     policy.action_output.controller == benchmark.action_spec.controller
     If policy controller is "<UNKNOWN>", the rule is skipped (permissive).

  3. benchmark exposes a primary image:
     ∃ key k in benchmark.obs_spec with kind == "image_primary"

Soft mismatches (gripper convention reversed, image-key naming differs,
proprio dim differs) do NOT block compatibility — they are surfaced as
"adapter handles this" notes in the optional --report output. The renderer
already emits the right adapter logic.

Usage:
    match_benchmarks.py <policy_spec.json>
        [--registry ~/.claude/skills/benchmark-env-generator/registry]
        [--write]                # patch compatible_benchmarks back into the spec
        [--report mismatch.md]   # write a human-readable diff per benchmark

Exit codes:
  0  succeeded (always 0 if the spec was loadable)
  1  bad input (missing spec, malformed JSON)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple


DEFAULT_BENCH_REGISTRY = Path("~/.claude/skills/benchmark-env-generator/registry").expanduser()


def _shape_matches(policy_shape: List[int], bench_shape: List[int]) -> bool:
    if not policy_shape or not bench_shape:
        return False
    return int(policy_shape[-1]) == int(bench_shape[-1])


def _has_image_primary(obs_spec: Dict[str, Any]) -> bool:
    for v in obs_spec.values():
        if isinstance(v, dict) and v.get("kind") == "image_primary":
            return True
    return False


def _check_compatibility(policy: Dict[str, Any], bench: Dict[str, Any]
                         ) -> Tuple[bool, List[str]]:
    """Return (is_compatible, mismatch_notes)."""
    notes: List[str] = []

    # Rule 1: action dim
    p_shape = (policy.get("action_output") or {}).get("shape") or []
    b_shape = (bench.get("action_spec") or {}).get("shape") or []
    if not _shape_matches(p_shape, b_shape):
        return False, [f"action dim mismatch: policy {p_shape} vs benchmark {b_shape}"]

    # Rule 2: controller (skip if policy unknown)
    p_ctrl = (policy.get("action_output") or {}).get("controller", "")
    b_ctrl = (bench.get("action_spec") or {}).get("controller", "")
    if p_ctrl and p_ctrl != "<UNKNOWN>" and b_ctrl and p_ctrl != b_ctrl:
        return False, [f"controller mismatch: policy `{p_ctrl}` vs benchmark `{b_ctrl}`"]

    # Rule 3: image_primary present in benchmark obs
    if not _has_image_primary(bench.get("obs_spec") or {}):
        return False, ["benchmark has no obs key with kind=image_primary"]

    # Soft mismatches — informational, do not block
    p_grip = (policy.get("action_output") or {}).get("gripper_convention") or {}
    b_grip = (bench.get("action_spec") or {}).get("gripper_convention") or {}
    if p_grip and b_grip:
        if (p_grip.get("open") != b_grip.get("open")
                or p_grip.get("close") != b_grip.get("close")):
            notes.append(
                f"gripper reversed: policy open={p_grip.get('open')}/close={p_grip.get('close')}"
                f" vs benchmark open={b_grip.get('open')}/close={b_grip.get('close')}"
                " (renderer auto-injects invert/normalize)"
            )

    p_obs = policy.get("expected_obs") or {}
    p_image_keys = sorted(k for k, v in p_obs.items()
                          if isinstance(v, dict) and (v.get("kind") or "").startswith("image_"))
    b_image_keys = sorted(k for k, v in (bench.get("obs_spec") or {}).items()
                          if isinstance(v, dict) and (v.get("kind") or "").startswith("image_"))
    if p_image_keys and b_image_keys and set(p_image_keys) != set(b_image_keys):
        notes.append(
            f"image keys differ: policy {p_image_keys} vs benchmark {b_image_keys}"
            " (renderer renames + resizes)"
        )

    for k, v in (bench.get("obs_spec") or {}).items():
        if isinstance(v, dict) and (v.get("notes") or "") and "upside" in v["notes"].lower():
            notes.append(f"benchmark `{k}` rendered upside-down (renderer flips)")
            break

    return True, notes


def _render_report(report: Dict[str, Tuple[bool, List[str]]]) -> str:
    out: List[str] = []
    out.append("# match_benchmarks — compatibility report\n")
    compatible = sorted(b for b, (ok, _) in report.items() if ok)
    incompatible = sorted(b for b, (ok, _) in report.items() if not ok)

    out.append(f"compatible: {compatible or '(none)'}")
    out.append(f"incompatible: {incompatible or '(none)'}\n")

    if compatible:
        out.append("## ✅ Compatible (with adapter notes)\n")
        for b in compatible:
            _, notes = report[b]
            if notes:
                out.append(f"### {b}")
                for n in notes:
                    out.append(f"- {n}")
                out.append("")
            else:
                out.append(f"### {b}\n- clean match")
                out.append("")

    if incompatible:
        out.append("## ❌ Incompatible (hard rule failed)\n")
        for b in incompatible:
            _, notes = report[b]
            out.append(f"### {b}")
            for n in notes:
                out.append(f"- {n}")
            out.append("")

    return "\n".join(out) + "\n"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("policy_spec", type=Path)
    p.add_argument("--registry", type=Path, default=DEFAULT_BENCH_REGISTRY,
                   help="benchmark-env-generator/registry directory")
    p.add_argument("--write", action="store_true",
                   help="patch derived compatible_benchmarks into policy_spec in place")
    p.add_argument("--report", type=Path, default=None,
                   help="write human-readable mismatch report to this file")
    args = p.parse_args()

    if not args.policy_spec.is_file():
        print(f"ERROR: not a file: {args.policy_spec}", file=sys.stderr)
        return 1
    try:
        policy = json.loads(args.policy_spec.read_text())
    except json.JSONDecodeError as e:
        print(f"ERROR: bad JSON in {args.policy_spec}: {e}", file=sys.stderr)
        return 1

    if not args.registry.is_dir():
        print(f"ERROR: benchmark registry not found at {args.registry}", file=sys.stderr)
        return 1

    report: Dict[str, Tuple[bool, List[str]]] = {}
    for bench_path in sorted(args.registry.glob("*.json")):
        if bench_path.name.startswith("_"):
            continue
        try:
            bench = json.loads(bench_path.read_text())
        except json.JSONDecodeError:
            continue
        bench_name = bench_path.stem
        report[bench_name] = _check_compatibility(policy, bench)

    compatible = sorted(b for b, (ok, _) in report.items() if ok)
    print(json.dumps({"compatible_benchmarks": compatible}, indent=2))

    if args.write:
        existing = list(policy.get("compatible_benchmarks") or [])
        merged = sorted(set(existing) | set(compatible))
        policy["compatible_benchmarks"] = merged
        args.policy_spec.write_text(json.dumps(policy, indent=2) + "\n")
        print(f"✓ patched compatible_benchmarks={merged} into {args.policy_spec}",
              file=sys.stderr)

    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(_render_report(report))
        print(f"✓ wrote {args.report}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
