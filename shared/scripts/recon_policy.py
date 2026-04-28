#!/usr/bin/env python3
"""A2 — policy repo recon. Shallow-clones (or reads existing dir), produces recon.json.

Reuses ~/.claude/skills/policy-env-generator/scripts/extract_inference.py for the
inference / checkpoint / trained_on_benchmarks fields. Adds:
  - canonical_eval_cmd (first fenced bash under Evaluation/Inference)
  - special_flags (e.g. --center_crop True)
  - py_version / torch_version / custom_pip
  - gpu_mem_required_gb
  - claimed_benchmark_source (per benchmark — what URL the repo tells you to clone)
  - released_checkpoints[].task_suite (parsed from --task_suite_name flags + ID infix)
  - inference_entry.file (e.g. experiments/robot/libero/run_libero_eval.py)

Schema documented in references/recon-spec.md.

Usage:
    recon_policy.py <repo_url_or_path> [--out /tmp/.../recon.json] [--commit <ref>]
                                       [--workdir /tmp/policy-eval/<sha>]
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SKILLS_ROOT = Path(__file__).resolve().parents[2]
PEG_SCRIPTS = SKILLS_ROOT / "policy-env-generator" / "scripts"
BENCH_DOCS = {
    "libero":   "LIBERO.md",
    "aloha":    "ALOHA.md",
    "droid":    "DROID.md",
    "robocasa": "ROBOCASA.md",
    "rlbench":  "RLBENCH.md",
    "calvin":   "CALVIN.md",
}


def _import_extract_inference():
    if str(PEG_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(PEG_SCRIPTS))
    import extract_inference  # type: ignore
    return extract_inference


def _shallow_clone(url: str, dest: Path, commit: Optional[str]) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        return
    cmd = ["git", "clone", "--depth", "1", url, str(dest)]
    subprocess.run(cmd, check=True)
    if commit:
        subprocess.run(["git", "-C", str(dest), "fetch", "--depth", "1", "origin", commit], check=True)
        subprocess.run(["git", "-C", str(dest), "checkout", commit], check=True)


def _git_head_sha(repo: Path) -> str:
    try:
        out = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True)
        return out.strip()
    except Exception:
        return "<unknown>"


# --- README / docs scraping ---------------------------------------------------


_FENCED_BASH = re.compile(r"```(?:bash|sh|shell)?\s*\n(.*?)\n```", re.DOTALL | re.IGNORECASE)
_HEADING_LINE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def _find_headings(text: str) -> List[Tuple[int, str]]:
    """Find markdown heading positions, skipping any `#` lines inside ``` fences.

    Bash comments (e.g. `# Launch LIBERO-Spatial evals`) would otherwise be
    mis-identified as level-1 headings and slice the surrounding section apart,
    breaking fenced-bash detection.
    """
    out: List[Tuple[int, str]] = []
    pos = 0
    in_fence = False
    for line in text.splitlines(keepends=True):
        line_stripped = line.strip()
        if line_stripped.startswith("```"):
            in_fence = not in_fence
            pos += len(line)
            continue
        if not in_fence:
            m = _HEADING_LINE.match(line.rstrip("\n"))
            if m:
                out.append((pos, m.group(2).lower()))
        pos += len(line)
    out.append((len(text), ""))
    return out


def _section_blocks(text: str, heading_keywords: Tuple[str, ...]) -> List[str]:
    """Return raw markdown chunks under any heading whose title contains a keyword."""
    headings = _find_headings(text)
    blocks: List[str] = []
    for i in range(len(headings) - 1):
        pos, title = headings[i]
        if not title or not any(kw in title for kw in heading_keywords):
            continue
        next_pos = headings[i + 1][0]
        nl = text.find("\n", pos)
        start = (nl + 1) if nl >= 0 else pos
        blocks.append(text[start:next_pos])
    return blocks


def _score_eval_cmd(cmd: str) -> int:
    """Higher = more like an actual eval command. Negative = looks like setup."""
    score = 0
    if "--pretrained_checkpoint" in cmd or "--checkpoint" in cmd:
        score += 10
    if re.search(r"run_\w+_eval\.py", cmd):
        score += 5
    if "--task_suite_name" in cmd or "--task" in cmd:
        score += 3
    if re.search(r"\bpython\b", cmd):
        score += 2
    pure_setup = (
        re.search(r"\bpip\s+install\b", cmd)
        or re.search(r"\bconda\s+(create|activate)\b", cmd)
        or cmd.strip().startswith(("git clone", "cd ", "mkdir", "export "))
    )
    if pure_setup and score == 0:
        score -= 5
    return score


def _best_fenced_bash(blocks: List[str]) -> Optional[str]:
    """Pick the highest-scoring bash block across the supplied markdown chunks."""
    best: Optional[str] = None
    best_score = -1000
    for blk in blocks:
        for m in _FENCED_BASH.finditer(blk):
            cmd = m.group(1).strip()
            s = _score_eval_cmd(cmd)
            if s > best_score:
                best_score = s
                best = cmd
    return best if best_score > 0 else None


def _all_flags_in_block(block: str) -> List[str]:
    """Extract `--flag value` tokens from a bash block. Dedup by flag name."""
    out: List[str] = []
    seen_names: set = set()
    for line in block.splitlines():
        line = line.strip().rstrip("\\").strip()
        toks = line.split()
        i = 0
        while i < len(toks):
            t = toks[i]
            if t.startswith("--"):
                if i + 1 < len(toks) and not toks[i + 1].startswith("--"):
                    flag = f"{t} {toks[i + 1]}"
                    i += 2
                else:
                    flag = t
                    i += 1
                name = flag.split()[0]
                if name in seen_names:
                    continue
                seen_names.add(name)
                out.append(flag)
            else:
                i += 1
    return out


_PROSE_FLAG_RE = re.compile(r"`(--[a-z_][\w]*(?:[ =]\S+)?)`")


def _flags_in_prose(blocks: List[str]) -> List[str]:
    """Pick up `--flag X` mentioned in markdown prose (e.g. NOTE callouts)."""
    out: List[str] = []
    seen_names: set = set()
    for blk in blocks:
        no_fence = _FENCED_BASH.sub("", blk)
        for m in _PROSE_FLAG_RE.finditer(no_fence):
            flag = m.group(1).replace("=", " ").strip()
            name = flag.split()[0]
            if name in seen_names:
                continue
            seen_names.add(name)
            out.append(flag)
    return out


_GPU_MEM_RE = re.compile(r"(\d{1,3})\s*GB?\s*(?:of\s*)?VRAM", re.IGNORECASE)
_PY_PIN_PATTERNS = (
    re.compile(r"python\s*=\s*([23]\.\d+(?:\.\d+)?)", re.IGNORECASE),
    re.compile(r"Python\s+([23]\.\d+(?:\.\d+)?)"),
    re.compile(r"requires-python\s*=\s*[\"']>=\s*([23]\.\d+)", re.IGNORECASE),
)
_TORCH_PIN_PATTERNS = (
    re.compile(r"torch\s*==\s*([\d.]+)", re.IGNORECASE),
    re.compile(r"PyTorch\s+([\d.]+)"),
)
_PIP_INSTALL_RE = re.compile(
    r"pip\s+install\s+(?:--?[-\w=]+\s+)*"
    r"[\"']?(git\+\S+|[\w.\-/]+\.git(?:@\S+)?|[\w.\-]+==[\d.]+(?:[a-z][\w.]*)?)[\"']?",
    re.IGNORECASE,
)
_GIT_CLONE_RE = re.compile(r"git\s+clone\s+(?:--\S+\s+)*(?:[\"']?)(https?://[\w.\-/]+|git@[\w.\-/:]+)")


def _scrape_readmes(repo: Path) -> Dict[str, Any]:
    """Read README.md, SETUP.md, and per-benchmark anchor docs; return scraped fields."""
    readmes: List[Tuple[str, str]] = []  # (rel, text)
    for fname in ("README.md", "SETUP.md", "INSTALL.md"):
        p = repo / fname
        if p.is_file():
            try:
                readmes.append((fname, p.read_text(errors="ignore")))
            except OSError:
                pass
    for bench, fname in BENCH_DOCS.items():
        p = repo / fname
        if p.is_file():
            try:
                readmes.append((fname, p.read_text(errors="ignore")))
            except OSError:
                pass

    canonical_eval_cmd: Optional[str] = None
    all_blocks: List[str] = []
    for fname, text in readmes:
        if fname not in ("README.md",) and not any(fname == BENCH_DOCS[b] for b in BENCH_DOCS):
            continue
        all_blocks.extend(_section_blocks(text, (
            "evaluation", "evaluating", "launching", "rollout", "eval", "inference", "running"
        )))
    canonical_eval_cmd = _best_fenced_bash(all_blocks)

    special_flags: List[str] = []
    seen_names: set = set()
    if canonical_eval_cmd:
        for f in _all_flags_in_block(canonical_eval_cmd):
            name = f.split()[0]
            if name in seen_names:
                continue
            seen_names.add(name)
            special_flags.append(f)
    for f in _flags_in_prose(all_blocks):
        name = f.split()[0]
        if name in seen_names:
            continue
        seen_names.add(name)
        special_flags.append(f)

    py_version: Optional[str] = None
    torch_version: Optional[str] = None
    custom_pip: List[str] = []
    gpu_mem_required_gb: Optional[int] = None

    for fname, text in readmes:
        if py_version is None:
            for pat in _PY_PIN_PATTERNS:
                m = pat.search(text)
                if m:
                    py_version = m.group(1)
                    break
        if torch_version is None:
            for pat in _TORCH_PIN_PATTERNS:
                m = pat.search(text)
                if m:
                    torch_version = m.group(1)
                    break
        for m in _PIP_INSTALL_RE.finditer(text):
            ref = m.group(1).strip().strip("\"'")
            if ref in custom_pip:
                continue
            if ref.endswith(".git") or ".git@" in ref or "==" in ref or ref.startswith("git+"):
                custom_pip.append(ref)
        if gpu_mem_required_gb is None:
            for m in _GPU_MEM_RE.finditer(text):
                try:
                    gpu_mem_required_gb = int(m.group(1))
                    break
                except ValueError:
                    pass

    pyproject = repo / "pyproject.toml"
    if py_version is None and pyproject.is_file():
        try:
            for pat in _PY_PIN_PATTERNS:
                m = pat.search(pyproject.read_text(errors="ignore"))
                if m:
                    py_version = m.group(1)
                    break
        except OSError:
            pass

    claimed_sources: Dict[str, str] = {}
    repo_basename = repo.name.lower()
    for bench, fname in BENCH_DOCS.items():
        p = repo / fname
        if not p.is_file():
            continue
        try:
            text = p.read_text(errors="ignore")
        except OSError:
            continue
        for m in _GIT_CLONE_RE.finditer(text):
            url = m.group(1).strip().strip("`'\"").rstrip("/")
            if not url.startswith("http") and "github.com" not in url:
                continue
            tail = url.rsplit("/", 1)[-1].lower().rstrip(".git")
            if tail == repo_basename or tail.startswith(repo_basename):
                continue
            if bench.lower() in tail or tail in bench.lower():
                claimed_sources[bench] = url.rstrip(".git")
                break

    return {
        "canonical_eval_cmd": canonical_eval_cmd,
        "special_flags": special_flags,
        "py_version": py_version,
        "torch_version": torch_version,
        "custom_pip": custom_pip,
        "gpu_mem_required_gb": gpu_mem_required_gb,
        "claimed_benchmark_source": claimed_sources,
    }


# --- checkpoint suite inference ------------------------------------------------


_TASK_SUITE_RE = re.compile(r"--task_suite_name\s+(\S+)")
_HF_GATED_RE = re.compile(r"\b(gated|requires?\s+access|approval|access\s+token)\b", re.IGNORECASE)

# Tail-substring blacklist: HF refs that are clearly NOT model checkpoints.
_NON_MODEL_HINTS = (
    "data", "dataset", "rlds", "traj", "episodes", "rlds_dataset_builder",
    "transformers-", "_builder",
)
# Tail-substring whitelist: definitive model checkpoint hints. If present, keep.
_MODEL_HINTS = (
    "finetuned", "-7b", "-3b", "-1b", "-instruct", "-chat",
    "-base", "-pretrained", "-vla", "-policy", "-checkpoint", "-rt-",
)


def _infer_checkpoint_suites(repo: Path, checkpoints: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    suite_pairs: List[Tuple[str, str]] = []
    docs: List[str] = []
    for fname in ("README.md",) + tuple(BENCH_DOCS.values()):
        p = repo / fname
        if p.is_file():
            try:
                docs.append(p.read_text(errors="ignore"))
            except OSError:
                pass
    for text in docs:
        for m in re.finditer(
            r"--pretrained_checkpoint\s+(\S+)\s+\\?\s*\n\s*--task_suite_name\s+(\S+)",
            text,
        ):
            suite_pairs.append((m.group(1).strip(), m.group(2).strip()))

    out: List[Dict[str, Any]] = []
    seen_ids: set = set()
    for c in checkpoints:
        url = c.get("url", "") or c.get("name", "")
        # Drop git clone targets (these are not HF model checkpoints).
        if url.endswith(".git"):
            continue
        tail = url.lower().rsplit("/", 1)[-1]
        # Filter: must look like a model. Skip if blacklisted hint AND no whitelist hint.
        has_model_hint = any(h in tail for h in _MODEL_HINTS)
        has_non_model_hint = any(h in tail for h in _NON_MODEL_HINTS)
        if has_non_model_hint and not has_model_hint:
            continue
        # Also require it to be referenced near a "checkpoint" / "model" / "weights"
        # context, OR appear as the value of --pretrained_checkpoint / --checkpoint.
        is_referenced = False
        full_id = c.get("url") or c.get("name", "")
        for text in docs:
            i = text.find(full_id)
            if i < 0:
                continue
            ctx = text[max(0, i - 250): i + 250].lower()
            if any(w in ctx for w in ("checkpoint", "weights", "fine-tuned", "finetuned", "model:")):
                is_referenced = True
                break
            if "--pretrained_checkpoint" in ctx or "--checkpoint" in ctx:
                is_referenced = True
                break
        if not is_referenced and not has_model_hint:
            continue

        if full_id in seen_ids:
            continue
        seen_ids.add(full_id)

        suite = None
        for ck, ts in suite_pairs:
            if ck.endswith(c.get("name", "")) or ck == url:
                suite = ts
                break
        if suite is None:
            tlow = url.lower().rsplit("/", 1)[-1]
            for hint in ("libero_spatial_object_goal_10", "libero_spatial", "libero_object",
                         "libero_goal", "libero_10", "libero-spatial", "libero-object",
                         "libero-goal", "libero-10"):
                if hint in tlow:
                    suite = hint.replace("-", "_")
                    break
        host = c.get("format")
        host_norm = {"huggingface": "huggingface", "gcs": "gcs", "http": "http"}.get(host or "", host or "unknown")
        gated = False
        for text in docs:
            if c.get("name", "") and c["name"] in text:
                ctx = text[max(0, text.find(c["name"]) - 200): text.find(c["name"]) + 200]
                if _HF_GATED_RE.search(ctx):
                    gated = True
                    break
        out.append({
            "id": full_id,
            "name": c.get("name", ""),
            "task_suite": suite,
            "host": host_norm,
            "gated": gated,
            "size_estimate_gb": None,
            "benchmark": c.get("benchmark"),
        })
    return out


# --- main ---------------------------------------------------------------------


def recon(repo_path: Path, repo_url: Optional[str]) -> Dict[str, Any]:
    extract_inference = _import_extract_inference()
    found = extract_inference.extract(repo_path)
    scraped = _scrape_readmes(repo_path)

    checkpoints = _infer_checkpoint_suites(repo_path, found.get("released_checkpoints") or [])

    inference_entry: Dict[str, Any] = {
        "module": found.get("inference_module"),
        "callable": found.get("inference_callable"),
        "init_callables": found.get("init_callables") or [],
        "file": found.get("inference_script"),
    }

    eval_script = None
    for cand in repo_path.rglob("run_*_eval.py"):
        rel = cand.relative_to(repo_path)
        if "experiments" in rel.parts or "scripts" in rel.parts:
            eval_script = str(rel)
            break
    if eval_script and not inference_entry["file"]:
        inference_entry["file"] = eval_script

    return {
        "schema_version": 1,
        "captured_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "policy_repo": repo_url,
        "repo_path": str(repo_path.resolve()),
        "commit": _git_head_sha(repo_path),
        "model_class": repo_path.name,
        "trained_on_benchmarks": found.get("trained_on_benchmarks") or [],
        "released_checkpoints": checkpoints,
        "inference_entry": inference_entry,
        "candidate_scripts": found.get("candidate_scripts") or [],
        "canonical_eval_cmd": scraped["canonical_eval_cmd"],
        "special_flags": scraped["special_flags"],
        "py_version": scraped["py_version"],
        "torch_version": scraped["torch_version"],
        "custom_pip": scraped["custom_pip"],
        "gpu_mem_required_gb": scraped["gpu_mem_required_gb"],
        "claimed_benchmark_source": scraped["claimed_benchmark_source"],
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("source", help="git URL or local path to the policy repo")
    p.add_argument("--out", type=Path, default=None, help="write recon.json here (default: stdout)")
    p.add_argument("--commit", default=None, help="git ref to check out after shallow clone")
    p.add_argument("--workdir", type=Path, default=None,
                   help="when source is a URL, clone target dir (default /tmp/policy-eval/<ts>/policy)")
    args = p.parse_args()

    src = args.source
    if src.startswith(("http://", "https://", "git@", "git+")) or src.endswith(".git"):
        if args.workdir is None:
            ts = dt.datetime.now().strftime("%Y%m%dT%H%M%S")
            workdir = Path(f"/tmp/policy-eval/{ts}/policy")
        else:
            workdir = args.workdir
        url = src[4:] if src.startswith("git+") else src
        _shallow_clone(url, workdir, args.commit)
        repo_path = workdir
        repo_url = url
    else:
        repo_path = Path(src).expanduser().resolve()
        if not repo_path.is_dir():
            print(f"ERROR: not a directory: {repo_path}", file=sys.stderr)
            return 1
        repo_url = None
        if (repo_path / ".git").exists():
            for remote in ("upstream", "origin"):
                try:
                    url = subprocess.check_output(
                        ["git", "-C", str(repo_path), "remote", "get-url", remote],
                        text=True, stderr=subprocess.DEVNULL,
                    ).strip()
                    if url:
                        repo_url = url
                        break
                except subprocess.CalledProcessError:
                    continue

    result = recon(repo_path, repo_url)
    payload = json.dumps(result, indent=2, default=str)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(payload + "\n")
        print(f"✓ wrote {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(payload + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
