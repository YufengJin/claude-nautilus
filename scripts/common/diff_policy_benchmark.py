#!/usr/bin/env python3
"""A3 — diff policy spec × benchmark spec → mismatch.md (three-tier severity).

Inputs:
  - recon.json               (from recon_policy.py)
  - benchmark name           (used to load benchmark-generator/registry/<name>.json)

Optional:
  - --policy-spec PATH       explicit path to policy-generator spec
                             (default: ~/.claude/skills/policy-generator/registry/<repo_basename>.json)
  - --gpu-mem-local-gb N     local GPU memory in GB (used to flag undersize)

Severity tiers (ALL emit warnings; NONE abort — per user policy):
  RED    — action_dim mismatch, benchmark-not-in-trained_on, no released checkpoints
  YELLOW — image-key set diff, gripper convention disagreement, claimed source URL ≠ registry,
           is_chunk + horizon non-divisible, upside-down-image notes
  BLUE   — python/torch pin drift, GPU mem shortfall, special-flag-not-canonical

Output:
  mismatch.md to stdout (or --out file). Exit code is always 0 unless inputs are malformed.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SKILLS_ROOT = Path(__file__).resolve().parents[2]
# T14-001: registry layout migrated from skills/benchmark-generator/registry/
# (plus policy-generator + benchmark) to mcp/nautilus/specs/{benchmarks,policies}/
# and mcp/nautilus/data/. Keep legacy paths as fallback for any pre-migration repos.
_NEW_BENCH_DIR  = SKILLS_ROOT / "mcp" / "nautilus" / "specs" / "benchmarks"
_NEW_POLICY_DIR = SKILLS_ROOT / "mcp" / "nautilus" / "specs" / "policies"
_NEW_BENCH_YAML = SKILLS_ROOT / "mcp" / "nautilus" / "data" / "benchmarks.yaml"
_OLD_BENCH_DIR  = SKILLS_ROOT / "benchmark-generator" / "registry"
_OLD_POLICY_DIR = SKILLS_ROOT / "policy-generator" / "registry"
_OLD_BENCH_YAML = SKILLS_ROOT / "benchmark" / "registry.yaml"
BENCHMARK_REGISTRY  = _NEW_BENCH_DIR  if _NEW_BENCH_DIR.is_dir()   else _OLD_BENCH_DIR
POLICY_REGISTRY     = _NEW_POLICY_DIR if _NEW_POLICY_DIR.is_dir()  else _OLD_POLICY_DIR
BENCH_REGISTRY_YAML = _NEW_BENCH_YAML if _NEW_BENCH_YAML.is_file() else _OLD_BENCH_YAML


def _load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text())


def _load_benchmark_registry_yaml(path: Path) -> List[Dict[str, str]]:
    """Tiny YAML reader for ../benchmark/registry.yaml."""
    out: List[Dict[str, str]] = []
    if not path.is_file():
        return out
    text = path.read_text()
    cur: Optional[Dict[str, str]] = None
    in_benchmarks = False
    for raw in text.splitlines():
        line = raw.rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if indent == 0 and stripped == "benchmarks:":
            in_benchmarks = True
            continue
        if not in_benchmarks:
            continue
        if stripped.startswith("- "):
            cur = {}
            out.append(cur)
            stripped = stripped[2:]
            if not stripped:
                continue
        if cur is None or ":" not in stripped:
            continue
        k, _, v = stripped.partition(":")
        v = v.strip().strip('"').strip("'")
        cur[k.strip()] = v
    return out


def _kinds_in_obs(obs_spec: Dict[str, Any]) -> Dict[str, List[str]]:
    """Map kind → list of keys having that kind."""
    by_kind: Dict[str, List[str]] = {}
    for k, v in obs_spec.items():
        kind = v.get("kind", "unknown") if isinstance(v, dict) else "unknown"
        by_kind.setdefault(kind, []).append(k)
    return by_kind


# --- diff helpers ---------------------------------------------------------------


def _diff_action_dim(policy: Optional[Dict], bench: Dict) -> Optional[Tuple[str, str]]:
    if policy is None:
        return None
    pshape = policy.get("action_output", {}).get("shape")
    bshape = bench.get("action_spec", {}).get("shape")
    if pshape and bshape and tuple(pshape) != tuple(bshape):
        return (
            "RED",
            f"Action dim mismatch: policy outputs `{pshape}`, benchmark expects `{bshape}`. "
            "A8 handshake will likely fail; the policy_server adapter cannot reshape this.",
        )
    return None


def _diff_trained_on(recon: Dict, bench_name: str) -> Optional[Tuple[str, str]]:
    trained = [b.lower() for b in recon.get("trained_on_benchmarks") or []]
    if not trained:
        return None
    if bench_name.lower() not in trained:
        return (
            "RED",
            f"Policy README does not mention training on `{bench_name}` (declared: {trained}). "
            "This is a zero-shot transfer — performance is not the repo's claim.",
        )
    return None


def _diff_no_checkpoints(recon: Dict, bench_name: str) -> Optional[Tuple[str, str]]:
    cks = recon.get("released_checkpoints") or []
    if not cks:
        return ("RED", "No released checkpoints detected — repo appears training-only. "
                       "A7 (checkpoint download) and A8/A9 will not produce meaningful results.")
    matching = [c for c in cks if (c.get("benchmark") or "").lower() == bench_name.lower() or
                (c.get("task_suite") or "").lower().startswith(bench_name.lower())]
    if not matching:
        return ("RED", f"Released checkpoints exist but none target `{bench_name}` "
                       f"({len(cks)} total). Pick another benchmark or another repo.")
    return None


def _diff_image_keys(policy: Optional[Dict], bench: Dict) -> List[Tuple[str, str]]:
    if policy is None:
        return []
    pkinds = _kinds_in_obs(policy.get("expected_obs", {}))
    bkinds = _kinds_in_obs(bench.get("obs_spec", {}))
    issues: List[Tuple[str, str]] = []
    for kind in ("image_primary", "image_wrist"):
        pks = pkinds.get(kind, [])
        bks = bkinds.get(kind, [])
        if pks and bks and set(pks) != set(bks):
            pshape = policy["expected_obs"][pks[0]].get("shape")
            bshape = bench["obs_spec"][bks[0]].get("shape")
            issues.append((
                "YELLOW",
                f"`{kind}` key/shape disagree: policy expects `{pks[0]} @ {pshape}`, "
                f"benchmark provides `{bks[0]} @ {bshape}`. "
                "policy-generator's obs adapter will rename + (if shapes differ) resize.",
            ))
        elif pks and not bks:
            issues.append(("YELLOW", f"Policy needs `{kind}` (`{pks[0]}`) but benchmark exposes none."))
    return issues


def _diff_proprio(policy: Optional[Dict], bench: Dict) -> List[Tuple[str, str]]:
    if policy is None:
        return []
    p_state_keys = [k for k, v in policy.get("expected_obs", {}).items()
                    if isinstance(v, dict) and v.get("kind") in ("proprio_state", "proprio_other")]
    if not p_state_keys:
        return []
    b_proprio = {k: v for k, v in bench.get("obs_spec", {}).items()
                 if isinstance(v, dict) and (v.get("kind") or "").startswith("proprio_")}
    if not b_proprio:
        return [("YELLOW", f"Policy needs proprio (`{p_state_keys[0]}`) but benchmark has no proprio_* keys.")]
    p_dim = sum((policy["expected_obs"][k].get("shape", [0])[0] for k in p_state_keys))
    b_dim = sum((v.get("shape", [0])[0] for v in b_proprio.values() if v.get("kind") != "image_primary"))
    if p_dim and b_dim and p_dim != b_dim:
        return [(
            "YELLOW",
            f"Proprio total dim policy={p_dim} vs benchmark={b_dim}. "
            "policy-generator's adapter must concatenate / project (e.g. eef_pos+quat→8) "
            "— verify the rendered prepare_obs_from_<bench>() does the right thing.",
        )]
    return []


def _diff_gripper(policy: Optional[Dict], bench: Dict) -> Optional[Tuple[str, str]]:
    if policy is None:
        return None
    p = policy.get("action_output", {}).get("gripper_convention", {})
    b = bench.get("action_spec", {}).get("gripper_convention", {})
    if not p or not b:
        return None
    if p.get("open") == b.get("open") and p.get("close") == b.get("close"):
        return None
    return (
        "YELLOW",
        f"Gripper convention reversed: policy `open={p.get('open')}, close={p.get('close')}` vs "
        f"benchmark `open={b.get('open')}, close={b.get('close')}`. "
        "policy-generator injects a remap into postprocess_action_for_env() — verify it's there.",
    )


def _diff_chunk(policy: Optional[Dict], bench: Dict) -> Optional[Tuple[str, str]]:
    if policy is None:
        return None
    if not policy.get("action_output", {}).get("is_chunk"):
        return None
    horizon = policy["action_output"].get("chunk_horizon") or 0
    return (
        "YELLOW",
        f"Policy outputs action chunks (horizon={horizon}). policy-generator wraps in "
        "ActionChunkBroker — confirm the rendered server uses execute_steps_default and that "
        "it doesn't desync with benchmark step rate.",
    )


def _diff_image_orientation(bench: Dict) -> Optional[Tuple[str, str]]:
    for k, v in bench.get("obs_spec", {}).items():
        notes = (v.get("notes") if isinstance(v, dict) else "") or ""
        if "upside" in notes.lower() or "flipud" in notes.lower():
            return (
                "YELLOW",
                f"Benchmark obs key `{k}` is rendered upside-down ({notes!r}). "
                "Policy was almost certainly trained on upright images — adapter must flip.",
            )
    return None


def _diff_benchmark_source(recon: Dict, bench_name: str,
                          registry_entries: List[Dict[str, str]]) -> Optional[Tuple[str, str]]:
    claimed = (recon.get("claimed_benchmark_source") or {}).get(bench_name)
    if not claimed:
        return None
    registered = next((e.get("github") for e in registry_entries
                       if e.get("name") == bench_name), None) or ""
    if registered and claimed.rstrip("/") != registered.rstrip("/"):
        return (
            "YELLOW",
            f"Benchmark source URL drift: policy README says `{claimed}` but verified image was "
            f"built from fork `{registered}`. obs/action contracts may differ — handshake (A8) will tell.",
        )
    return None


def _diff_pyversion(recon: Dict) -> Optional[Tuple[str, str]]:
    py = recon.get("py_version")
    if not py:
        return None
    return (
        "BLUE",
        f"Policy repo pins Python `{py}`. Verify base docker/ matches; mismatch usually leads to "
        "transformer/torch ABI errors at runtime.",
    )


def _diff_torch(recon: Dict) -> Optional[Tuple[str, str]]:
    t = recon.get("torch_version")
    if not t:
        return None
    return ("BLUE", f"Policy repo pins torch `{t}`. Mismatch with image torch can produce silent "
                    "numerical drift; confirm `torch.__version__` in container.")


def _diff_custom_pip(recon: Dict) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    for ref in recon.get("custom_pip") or []:
        if "git+" in ref or ref.endswith(".git"):
            out.append((
                "BLUE",
                f"Policy depends on a custom git fork: `{ref}`. The base image's pip layer "
                "must include this — env-generator usually does, double-check Dockerfile.",
            ))
    return out


def _diff_gpu_mem(recon: Dict, local_gb: Optional[int]) -> Optional[Tuple[str, str]]:
    need = recon.get("gpu_mem_required_gb")
    if not need or local_gb is None:
        return None
    if local_gb < need:
        return ("BLUE", f"Local GPU has {local_gb}GB VRAM but policy claims {need}GB needed. "
                        "OOM is likely; consider a smaller checkpoint or shard model.")
    return None


def _diff_special_flags(recon: Dict) -> List[Tuple[str, str]]:
    flags = recon.get("special_flags") or []
    notable = [f for f in flags if any(k in f.lower() for k in
               ("center_crop", "temporal_ensembling", "use_film", "num_open_loop_steps", "horizon"))]
    if not notable:
        return []
    return [(
        "BLUE",
        f"Canonical eval cmd uses non-default flags: {notable}. "
        "These will be auto-piped into A9 mini eval; do NOT silently drop them.",
    )]


# --- main ---------------------------------------------------------------------


def diff(recon: Dict, bench_name: str, policy_spec: Optional[Dict],
         registry_entries: List[Dict[str, str]], gpu_mem_local: Optional[int]) -> List[Tuple[str, str]]:
    bench_spec_path = BENCHMARK_REGISTRY / f"{bench_name}.json"
    if not bench_spec_path.is_file():
        return [("BLUE", f"No benchmark spec at {bench_spec_path}; mismatch analysis degraded. "
                          f"Run benchmark-generator's capture_spec.py for `{bench_name}` first.")]
    bench = _load_json(bench_spec_path)

    findings: List[Tuple[str, str]] = []
    for fn in (
        lambda: _diff_action_dim(policy_spec, bench),
        lambda: _diff_trained_on(recon, bench_name),
        lambda: _diff_no_checkpoints(recon, bench_name),
        lambda: _diff_gripper(policy_spec, bench),
        lambda: _diff_chunk(policy_spec, bench),
        lambda: _diff_image_orientation(bench),
        lambda: _diff_benchmark_source(recon, bench_name, registry_entries),
        lambda: _diff_pyversion(recon),
        lambda: _diff_torch(recon),
        lambda: _diff_gpu_mem(recon, gpu_mem_local),
    ):
        result = fn()
        if result:
            findings.append(result)

    findings.extend(_diff_image_keys(policy_spec, bench))
    findings.extend(_diff_proprio(policy_spec, bench))
    findings.extend(_diff_custom_pip(recon))
    findings.extend(_diff_special_flags(recon))

    severity_order = {"RED": 0, "YELLOW": 1, "BLUE": 2}
    findings.sort(key=lambda x: severity_order.get(x[0], 3))
    return findings


def render_md(findings: List[Tuple[str, str]], recon: Dict, bench_name: str) -> str:
    icons = {"RED": "🔴", "YELLOW": "🟡", "BLUE": "🔵"}
    lines: List[str] = []
    lines.append(f"# mismatch — {recon.get('model_class', '?')} × {bench_name}")
    lines.append("")
    if not findings:
        lines.append("✅ No mismatches detected. policy-generator's adapter should produce "
                     "a working server straight away.")
        return "\n".join(lines) + "\n"

    counts = {"RED": 0, "YELLOW": 0, "BLUE": 0}
    for sev, _ in findings:
        if sev in counts:
            counts[sev] += 1
    lines.append(f"summary: {icons['RED']}×{counts['RED']}  "
                 f"{icons['YELLOW']}×{counts['YELLOW']}  {icons['BLUE']}×{counts['BLUE']}")
    lines.append("")
    lines.append("> Per user policy, **all warnings — none abort**. Read the brief, decide.")
    lines.append("")

    for sev in ("RED", "YELLOW", "BLUE"):
        items = [m for s, m in findings if s == sev]
        if not items:
            continue
        lines.append(f"## {icons[sev]} {sev}")
        lines.append("")
        for m in items:
            lines.append(f"- {m}")
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("recon_json", type=Path)
    p.add_argument("benchmark_name")
    p.add_argument("--policy-spec", type=Path, default=None)
    p.add_argument("--gpu-mem-local-gb", type=int, default=None)
    p.add_argument("--out", type=Path, default=None)
    args = p.parse_args()

    if not args.recon_json.is_file():
        print(f"ERROR: not a file: {args.recon_json}", file=sys.stderr)
        return 2
    recon = _load_json(args.recon_json)

    if args.policy_spec and args.policy_spec.is_file():
        policy_spec = _load_json(args.policy_spec)
    else:
        candidate = POLICY_REGISTRY / f"{recon.get('model_class', '')}.json"
        if candidate.is_file():
            policy_spec = _load_json(candidate)
        else:
            policy_spec = None

    registry = _load_benchmark_registry_yaml(BENCH_REGISTRY_YAML)

    findings = diff(recon, args.benchmark_name, policy_spec, registry, args.gpu_mem_local_gb)
    md = render_md(findings, recon, args.benchmark_name)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md)
        print(f"✓ wrote {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
