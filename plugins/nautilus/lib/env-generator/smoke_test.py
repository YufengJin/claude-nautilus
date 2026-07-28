#!/usr/bin/env python3
"""Two-tier smoke probe for env-generator's rendered docker/.

Tier 1 — basic env (repo-agnostic):
    nvidia-smi + torch.cuda.is_available() + torch.cuda.device_count()

Tier 2 — project imports (repo-specific):
    AST-scan the repo's top-level "important" Python files
    (main package __init__.py + entry scripts + examples/demos), collect
    module-level imports, dedupe to top-level module names, run them inside
    the container in a single batched python -c. On batch failure, fall back
    to per-import probing to identify which one(s) failed.

Tier 2 doubles as an editable-install verifier: if `import <project_name>`
succeeds AND was found in a top-level scan, the editable install is working.

Usage:
    python smoke_test.py <repo_path> [--container <name>] [--build] [--up]

Output: structured JSON verdict to stdout (the env-generator agent reads it).
Exit code: 0 if overall == "pass", 1 if "partial", 2 if "fail".
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import textwrap
from dataclasses import dataclass, field, asdict
from pathlib import Path

# Python stdlib top-level module names (3.10/3.11/3.12). Used to filter
# stdlib imports out of tier 2 — they're noise (always "pass") and would
# inflate imports_total. Comprehensive enough for smoke purposes.
STDLIB_MODULES = {
    "abc", "argparse", "ast", "asyncio", "atexit", "base64", "binascii",
    "bisect", "builtins", "bz2", "cmath", "code", "codecs", "collections",
    "concurrent", "configparser", "contextlib", "contextvars", "copy",
    "copyreg", "csv", "ctypes", "dataclasses", "datetime", "decimal",
    "difflib", "dis", "doctest", "email", "encodings", "enum", "errno",
    "faulthandler", "fcntl", "filecmp", "fileinput", "fnmatch", "fractions",
    "functools", "gc", "getopt", "getpass", "gettext", "glob", "graphlib",
    "gzip", "hashlib", "heapq", "hmac", "html", "http", "imaplib", "imp",
    "importlib", "inspect", "io", "ipaddress", "itertools", "json", "keyword",
    "linecache", "locale", "logging", "lzma", "mailbox", "marshal", "math",
    "mimetypes", "mmap", "modulefinder", "multiprocessing", "netrc", "ntpath",
    "numbers", "operator", "optparse", "os", "pathlib", "pdb", "pickle",
    "pickletools", "pkgutil", "platform", "plistlib", "posix", "posixpath",
    "pprint", "profile", "pstats", "pty", "pwd", "py_compile", "pyclbr",
    "pydoc", "queue", "quopri", "random", "re", "reprlib", "resource",
    "runpy", "sched", "secrets", "select", "selectors", "shelve", "shlex",
    "shutil", "signal", "site", "smtplib", "socket", "socketserver", "sqlite3",
    "ssl", "stat", "statistics", "string", "stringprep", "struct",
    "subprocess", "sunau", "symtable", "sys", "sysconfig", "syslog",
    "tabnanny", "tarfile", "telnetlib", "tempfile", "termios", "test",
    "textwrap", "threading", "time", "timeit", "tkinter", "token", "tokenize",
    "tomllib", "trace", "traceback", "tracemalloc", "tty", "turtle", "types",
    "typing", "unicodedata", "unittest", "urllib", "uu", "uuid", "venv",
    "warnings", "wave", "weakref", "webbrowser", "winreg", "winsound",
    "wsgiref", "xdrlib", "xml", "xmlrpc", "zipapp", "zipfile", "zipimport",
    "zlib", "zoneinfo", "__future__",
}

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv",
             "dist", "build", ".tox", "third_party", "third-party", "vendor",
             ".pytest_cache", ".mypy_cache", ".ruff_cache", "site-packages",
             ".nautilus", "tests", "test", "docs", "doc"}


@dataclass
class Tier1Result:
    verdict: str = "skipped"           # pass | fail | skipped
    nvidia_smi: str = "skipped"        # pass | fail
    torch_cuda: str = "skipped"        # pass | fail | skipped (skipped on JAX-only)
    jax_cuda: str = "skipped"          # pass | fail | skipped (skipped on torch repos) — P1-3
    gpu_runtime: str = "torch"         # torch | jax — which probe ran. P1-3
    device_count: int = 0
    error: str = ""


@dataclass
class FailedImport:
    module: str
    error: str


@dataclass
class Tier2Result:
    verdict: str = "skipped"           # pass | partial | fail | skipped
    tested_files: list = field(default_factory=list)
    imports_total: int = 0
    imports_passed: int = 0
    imports_failed: list = field(default_factory=list)  # list[FailedImport]
    unlocked_sim_deps: list = field(default_factory=list)  # P1-4
    error: str = ""


@dataclass
class SmokeResult:
    host_prereq: str = "skipped"       # pass | fail | skipped
    build: str = "skipped"             # pass | fail | skipped
    container_up: str = "skipped"      # pass | fail | skipped
    tier1_basic_env: Tier1Result = field(default_factory=Tier1Result)
    tier2_project_imports: Tier2Result = field(default_factory=Tier2Result)
    overall: str = "fail"              # pass | partial | fail


# ---------------------------------------------------------------------------
# AST + entry-point discovery
# ---------------------------------------------------------------------------

def _read_pyproject_main_pkg(repo: Path) -> str | None:
    """Best-effort: derive the main package name from pyproject.toml."""
    try:
        import tomllib
    except ImportError:
        return None
    pp = repo / "pyproject.toml"
    if not pp.is_file():
        return None
    try:
        data = tomllib.loads(pp.read_text(errors="replace"))
    except Exception:
        return None
    name = (data.get("project") or {}).get("name")
    if isinstance(name, str):
        return name.replace("-", "_")
    # Try setuptools / hatchling packages config
    for tool in ("setuptools", "hatch", "poetry"):
        cfg = (data.get("tool") or {}).get(tool) or {}
        pkgs = (cfg.get("packages") or cfg.get("packages") or [])
        if isinstance(pkgs, list) and pkgs:
            return str(pkgs[0]).replace("-", "_")
    return None


def _entry_script_score(path: Path) -> int:
    """Higher = more likely to be a user-facing entry point."""
    score = 0
    name = path.name
    parts = path.parts
    if name in ("main.py", "run.py", "train.py", "eval.py", "demo.py"):
        score += 5
    if "scripts" in parts or "bin" in parts:
        score += 3
    if "examples" in parts or "demos" in parts:
        score += 2
    score -= len(parts)  # prefer shallow paths
    try:
        text = path.read_text(errors="replace")
        if 'if __name__ == "__main__"' in text or "if __name__ == '__main__'" in text:
            score += 4
        if re.search(r"^\s*def\s+main\s*\(", text, re.MULTILINE):
            score += 2
    except OSError:
        pass
    return score


def _find_top_level_files(repo: Path, max_files: int = 12) -> list[Path]:
    """Pick the most informative top-level Python files for AST scan.

    Strategy:
      1. Main package's __init__.py (forces evaluation of the whole package).
      2. Top-scoring entry scripts (have main + __main__, prefer scripts/bin/examples/demos).
      3. Stop at max_files.
    """
    chosen: list[Path] = []

    main_pkg = _read_pyproject_main_pkg(repo)
    if main_pkg:
        cand = repo / main_pkg / "__init__.py"
        if cand.is_file():
            chosen.append(cand)

    # Find any directory at repo root whose __init__.py exists — that's likely
    # the main package even if not declared in pyproject.toml.
    for child in sorted(repo.iterdir()):
        if not child.is_dir() or child.name in SKIP_DIRS or child.name.startswith("."):
            continue
        init = child / "__init__.py"
        if init.is_file() and init not in chosen:
            chosen.append(init)
            if len(chosen) >= 3:  # cap multi-package repos to top 3
                break

    # Entry scripts: rglob for *.py, score, take top N
    candidates: list[tuple[int, Path]] = []
    for p in repo.rglob("*.py"):
        if any(part in SKIP_DIRS or part.startswith(".") for part in p.relative_to(repo).parts):
            continue
        if p in chosen:
            continue
        if p.name in ("__init__.py", "_version.py", "version.py", "setup.py", "conftest.py"):
            continue
        candidates.append((_entry_script_score(p), p))
    candidates.sort(key=lambda x: x[0], reverse=True)
    for _, p in candidates:
        if len(chosen) >= max_files:
            break
        chosen.append(p)

    return chosen


def _collect_module_level_imports(path: Path) -> set[str]:
    """AST-parse a Python file; return the set of TOP-LEVEL module roots imported.

    Ignores imports inside `if/try/def/class` blocks (commonly conditional /
    guarded imports that we shouldn't smoke-test). Only `import x.y` and
    `from x.y.z import w` at module level are captured. We collapse to the
    root module (`x`) since that's all that needs to resolve for the import
    line to succeed.
    """
    try:
        tree = ast.parse(path.read_text(errors="replace"), filename=str(path))
    except (OSError, SyntaxError):
        return set()
    roots: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root:
                    roots.add(root)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                root = node.module.split(".")[0]
                if root:
                    roots.add(root)
            # relative imports (level > 0) skipped — they require the package
            # to be installed first; tier2 batched run will hit them via the
            # main __init__.py imports, no need to test directly.
    return roots


def _filter_local_to_file_imports(file: Path, repo: Path, roots: set[str]) -> set[str]:
    """Drop imports that only resolve when cwd is the file's parent dir.

    Example: ``examples/baselines/rfcl/train.py`` does ``from common import utils``.
    `common` only resolves when cwd is `examples/baselines/rfcl/`. Tier 2 runs
    with cwd = `/workspace/<repo>` (the repo root), so testing those imports
    would always fail and pollute the verdict. We drop them.

    Rule: keep an import root if it ALSO resolves at the repo root (i.e.
    the project genuinely re-exports `common` at top level). Otherwise, if
    it only resolves at the file's parent dir, treat as local-only.
    """
    parent = file.parent
    if parent.resolve() == repo.resolve():
        return set(roots)
    out: set[str] = set()
    for root in roots:
        local = (parent / root).is_dir() or (parent / f"{root}.py").is_file()
        top   = (repo   / root).is_dir() or (repo   / f"{root}.py").is_file()
        # Self-referential: `examples/baselines/rfcl/train.py` does `from rfcl import X`.
        # Resolves only if the file's grandparent dir is on sys.path. Tier 2 runs from
        # repo root, so this won't resolve unless `rfcl` is also a top-level package.
        self_ref = (parent.name == root) and not top
        if (local or self_ref) and not top:
            continue
        out.add(root)
    return out


def _collect_imports_for_repo(repo: Path) -> tuple[list[Path], set[str]]:
    files = _find_top_level_files(repo)
    all_imports: set[str] = set()
    for f in files:
        roots = _collect_module_level_imports(f)
        all_imports |= _filter_local_to_file_imports(f, repo, roots)
    # Drop stdlib + the project itself's relative-style root (we test it via
    # __init__.py evaluation already)
    filtered = {m for m in all_imports if m not in STDLIB_MODULES}
    return files, filtered


# ---------------------------------------------------------------------------
# Container execution
# ---------------------------------------------------------------------------

def _docker_exec(container: str, py_code: str, timeout: int = 60) -> tuple[int, str, str]:
    """Run python code inside the container. Returns (returncode, stdout, stderr)."""
    cmd = ["docker", "exec", "-i", container, "python", "-c", py_code]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s"
    except FileNotFoundError:
        return 127, "", "docker: command not found on host"


def _container_running(container: str) -> bool:
    try:
        r = subprocess.run(
            ["docker", "ps", "-q", "-f", f"name={container}"],
            capture_output=True, text=True, timeout=10,
        )
        return bool(r.stdout.strip())
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Tier execution
# ---------------------------------------------------------------------------

# P1-4: known sim deps that are commonly imported but rarely declared in lockfile.
# These pull large CUDA wheels and have a history of being installed ad-hoc by
# users into a venv that doesn't track them. When source code references them
# but lockfile doesn't, the import will fail at runtime — and several upstream
# repos (RoboTwin, IsaacLab benchmarks) silently swallow that ImportError in
# retry loops, masking the root cause.
SIM_DEPS_TO_CHECK = ("pytorch3d", "kaolin", "nvdiffrast", "warp", "curobo", "cuRobo")


def _read_locked_packages(repo: Path) -> set[str]:
    """P1-4: return lowercase set of declared package names from any lockfile present."""
    locked: set[str] = set()
    uv_lock = repo / "uv.lock"
    if uv_lock.is_file():
        try:
            for m in re.finditer(r'^name = "([^"]+)"', uv_lock.read_text(), re.MULTILINE):
                locked.add(m.group(1).lower())
        except OSError:
            pass
    req = repo / "requirements.txt"
    if req.is_file():
        try:
            for ln in req.read_text().splitlines():
                ln = ln.strip()
                if ln and not ln.startswith("#"):
                    pkg = re.split(r"[<>=!~ \[]", ln, 1)[0]
                    if pkg:
                        locked.add(pkg.lower())
        except OSError:
            pass
    pp = repo / "pyproject.toml"
    if pp.is_file():
        try:
            text = pp.read_text()
            in_block = False
            for ln in text.splitlines():
                if re.match(r"^\s*(dependencies|optional-dependencies)\s*=", ln):
                    in_block = True
                    continue
                if in_block:
                    if re.match(r"^\s*\]", ln):
                        in_block = False
                        continue
                    m = re.match(r'^\s*"([^<>=!~ "\[]+)', ln)
                    if m:
                        locked.add(m.group(1).lower())
        except OSError:
            pass
    return locked


def _scan_unlocked_sim_deps(repo: Path) -> list[dict]:
    """P1-4: scan repo .py files for `import <SIM_DEP>` lines and cross-check
    against lockfile/pyproject. Returns dicts {module, in_lockfile,
    occurrences:[{file,line}], occurrence_count} for any SIM_DEPS_TO_CHECK
    that appear in source. Caller filters on in_lockfile=False to surface
    actionable warnings.
    """
    locked = _read_locked_packages(repo)
    pat = re.compile(
        rf"^\s*(?:from|import)\s+({'|'.join(SIM_DEPS_TO_CHECK)})\b",
        re.IGNORECASE | re.MULTILINE,
    )
    findings: dict[str, list[tuple[str, int]]] = {}
    for p in repo.rglob("*.py"):
        rel_parts = p.relative_to(repo).parts
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel_parts):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for m in pat.finditer(text):
            mod = m.group(1).lower()
            line_no = text[:m.start()].count("\n") + 1
            findings.setdefault(mod, []).append((str(p.relative_to(repo)), line_no))

    out = []
    for mod in sorted(findings):
        occs = findings[mod]
        out.append({
            "module": mod,
            "in_lockfile": mod in locked,
            "occurrences": [{"file": f, "line": ln} for f, ln in occs[:5]],
            "occurrence_count": len(occs),
        })
    return out


def _read_quirks(repo: Path) -> list[str]:
    """P1-3 helper: load quirks from <repo>/.nautilus/probe.json if present."""
    probe_path = repo / ".nautilus" / "probe.json"
    if not probe_path.is_file():
        return []
    try:
        return list(json.loads(probe_path.read_text()).get("quirks") or [])
    except (OSError, json.JSONDecodeError):
        return []


def run_tier1(container: str, quirks: list[str] | None = None) -> Tier1Result:
    r = Tier1Result()
    if not _container_running(container):
        r.verdict = "skipped"
        r.error = f"container {container!r} is not running"
        return r

    quirks = quirks or []
    is_jax = "is_jax_repo" in quirks

    # nvidia-smi
    rc = subprocess.run(
        ["docker", "exec", "-i", container, "nvidia-smi"],
        capture_output=True, text=True, timeout=30,
    ).returncode
    r.nvidia_smi = "pass" if rc == 0 else "fail"

    if is_jax:
        # P1-3: JAX-only repo — skip torch probe, run jax cuda check
        r.gpu_runtime = "jax"
        code = (
            "import jax, sys; "
            "from jax.lib import xla_bridge; "
            "be = xla_bridge.get_backend(); "
            "print('platform=', be.platform); "
            "print('device_count=', be.device_count()); "
            "sys.exit(0 if be.platform == 'gpu' else 1)"
        )
        rc, out, err = _docker_exec(container, code, timeout=60)
        r.jax_cuda = "pass" if rc == 0 else "fail"
        m = re.search(r"device_count=\s*(\d+)", out)
        if m:
            r.device_count = int(m.group(1))
        if rc != 0 and not err:
            err = out
        if rc != 0:
            r.error = err.strip().splitlines()[-1] if err.strip() else "jax xla_bridge platform != 'gpu'"
        gpu_probe_pass = r.jax_cuda == "pass"
    else:
        # torch.cuda (default path)
        r.gpu_runtime = "torch"
        code = (
            "import torch, sys; "
            "print('cuda_available=', torch.cuda.is_available()); "
            "print('device_count=', torch.cuda.device_count()); "
            "sys.exit(0 if torch.cuda.is_available() else 1)"
        )
        rc, out, err = _docker_exec(container, code, timeout=60)
        r.torch_cuda = "pass" if rc == 0 else "fail"
        m = re.search(r"device_count=\s*(\d+)", out)
        if m:
            r.device_count = int(m.group(1))
        if rc != 0 and not err:
            err = out
        if rc != 0:
            r.error = err.strip().splitlines()[-1] if err.strip() else "torch.cuda.is_available() returned False"
        gpu_probe_pass = r.torch_cuda == "pass"

    if r.nvidia_smi == "pass" and gpu_probe_pass and r.device_count >= 1:
        r.verdict = "pass"
    else:
        r.verdict = "fail"
    return r


def run_tier2(container: str, repo: Path) -> Tier2Result:
    r = Tier2Result()
    # P1-4: scan for sim deps that are imported but missing from lockfile.
    # Independent of container state — works even if container is down.
    r.unlocked_sim_deps = [
        d for d in _scan_unlocked_sim_deps(repo) if not d["in_lockfile"]
    ]

    if not _container_running(container):
        r.verdict = "skipped"
        r.error = f"container {container!r} is not running"
        return r

    files, imports = _collect_imports_for_repo(repo)
    r.tested_files = [str(f.relative_to(repo)) for f in files]
    r.imports_total = len(imports)

    if not imports:
        r.verdict = "skipped"
        r.error = "no module-level imports found in top-level files"
        return r

    sorted_imports = sorted(imports)

    # First: try the batched import (fast happy path)
    batched = "; ".join(f"import {m}" for m in sorted_imports)
    rc, out, err = _docker_exec(container, batched, timeout=120)

    if rc == 0:
        r.verdict = "pass"
        r.imports_passed = len(sorted_imports)
        return r

    # Batched failed → run individual probes to diagnose
    for mod in sorted_imports:
        irc, iout, ierr = _docker_exec(container, f"import {mod}", timeout=60)
        if irc == 0:
            r.imports_passed += 1
        else:
            err_msg = (ierr or iout).strip().splitlines()
            err_line = err_msg[-1] if err_msg else "unknown error"
            r.imports_failed.append(asdict(FailedImport(module=mod, error=err_line)))

    if r.imports_passed == r.imports_total:
        r.verdict = "pass"
    elif r.imports_passed > 0:
        r.verdict = "partial"
    else:
        r.verdict = "fail"
    return r


# ---------------------------------------------------------------------------
# Optional build / up steps (so the agent can call us as a one-shot)
# ---------------------------------------------------------------------------

def run_host_prereq(repo: Path) -> str:
    """`pass` / `fail` / `missing`.

    `missing` rather than `skipped`, and `main` treats it as fatal. The
    caller asked for this check by passing `--check-prereqs`; a rendered
    repo is supposed to carry `docker/check_prereqs.sh` -- both install.md
    templates tell the user to run it -- so its absence means the render
    did not finish, not that there was nothing to verify.

    Returning `skipped` here made `--check-prereqs --build --up` report
    success on a repo where no host check ran at all. `lib/ci/
    check_skill_size.py` already carries this lesson in its own docstring:
    "Finding nothing to check is a failure, not a pass. A gate that reports
    success because it looked in the wrong place is worse than no gate."
    """
    script = repo / "docker" / "check_prereqs.sh"
    if not script.is_file():
        return "missing"
    rc = subprocess.run(["bash", str(script)], capture_output=True, text=True, timeout=60).returncode
    return "pass" if rc == 0 else "fail"


def run_build(repo: Path, compose_file: Path) -> tuple[str, str]:
    """Returns (verdict, build_log_tail). Tail is last 50 lines on failure."""
    cmd = ["docker", "compose", "-f", str(compose_file), "build"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600, cwd=repo)
    if r.returncode == 0:
        return "pass", ""
    log = (r.stdout + "\n" + r.stderr).strip().splitlines()
    return "fail", "\n".join(log[-50:])


def run_up(repo: Path, compose_file: Path) -> str:
    cmd = ["docker", "compose", "-f", str(compose_file), "up", "-d"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180, cwd=repo)
    return "pass" if r.returncode == 0 else "fail"


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def derive_container_name(repo: Path, compose: Path | None = None) -> str:
    """The name of the container this repo's compose file actually creates.

    Read it out of the rendered compose rather than recomputing it. The old
    version mirrored `render_base._slug()` applied to the *directory* name, but
    `render_base.probe_repo()` prefers `pyproject.toml`'s `[project] name` when
    there is one, so any repo whose directory name differs from its package name
    got a container name that does not exist -- and the probe then reported
    `container_up: fail` on a container that was running fine.

    Falls back to `.nautilus/probe.json`'s captured `project_name`, then to the
    directory name, so a repo that has not been rendered yet still gets an
    answer.
    """
    if compose is None:
        compose = repo / "docker" / "docker-compose.headless.yaml"
    if compose.is_file():
        # A regex, not a YAML parse: PyYAML is not guaranteed inside the agent
        # image, and one scalar does not justify the dependency.
        for line in compose.read_text(encoding="utf-8", errors="replace").splitlines():
            match = re.match(r"\s*container_name:\s*(\S+)\s*$", line)
            if match:
                return match.group(1).strip("'\"")

    name = repo.resolve().name
    probe = repo / ".nautilus" / "probe.json"
    if probe.is_file():
        try:
            captured = json.loads(probe.read_text(encoding="utf-8")).get("project_name")
            if isinstance(captured, str) and captured.strip():
                name = captured.strip()
        except (OSError, ValueError):
            pass
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-") or "app"
    return f"{slug}-headless"


def compute_overall(s: SmokeResult) -> str:
    if s.host_prereq == "fail" or s.build == "fail" or s.container_up == "fail":
        return "fail"
    t1 = s.tier1_basic_env.verdict
    t2 = s.tier2_project_imports.verdict
    if t1 == "fail":
        return "fail"
    if t2 == "fail":
        return "fail"
    if t1 == "pass" and t2 == "pass":
        return "pass"
    if t1 == "pass" and t2 in ("partial", "skipped"):
        return "partial"
    return "fail"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("repo", type=Path)
    p.add_argument(
        "--container",
        help="Container name (default: the compose file's own container_name)",
    )
    p.add_argument("--build", action="store_true", help="Run docker compose build first")
    p.add_argument("--up", action="store_true", help="Run docker compose up -d first")
    p.add_argument("--check-prereqs", action="store_true", help="Run host check_prereqs.sh first")
    p.add_argument("--compose-file", help="Compose file to use (default: docker/docker-compose.headless.yaml)")
    args = p.parse_args()

    repo = args.repo.resolve()
    if not repo.is_dir():
        print(json.dumps({"error": f"repo {repo} is not a directory"}), file=sys.stderr)
        return 2

    compose = repo / (args.compose_file or "docker/docker-compose.headless.yaml")
    container = args.container or derive_container_name(repo, compose)

    s = SmokeResult()

    if args.check_prereqs:
        s.host_prereq = run_host_prereq(repo)
        if s.host_prereq in ("fail", "missing"):
            s.overall = compute_overall(s)
            print(json.dumps({"smoke": _to_dict(s)}, indent=2))
            return 2

    if args.build:
        verdict, tail = run_build(repo, compose)
        s.build = verdict
        if verdict == "fail":
            s.overall = "fail"
            print(json.dumps({"smoke": _to_dict(s), "build_log_tail": tail}, indent=2))
            return 2

    if args.up:
        s.container_up = run_up(repo, compose)
        if s.container_up == "fail":
            s.overall = compute_overall(s)
            print(json.dumps({"smoke": _to_dict(s)}, indent=2))
            return 2
    else:
        # If user didn't ask us to up, assume the container is already running
        s.container_up = "pass" if _container_running(container) else "fail"
        if s.container_up == "fail":
            s.overall = "fail"
            s.tier1_basic_env.error = f"container {container!r} not running; pass --up or `docker compose up -d` first"
            print(json.dumps({"smoke": _to_dict(s)}, indent=2))
            return 2

    s.tier1_basic_env = run_tier1(container, quirks=_read_quirks(repo))
    s.tier2_project_imports = run_tier2(container, repo)
    s.overall = compute_overall(s)

    print(json.dumps({"smoke": _to_dict(s)}, indent=2))

    if s.overall == "pass":
        return 0
    if s.overall == "partial":
        return 1
    return 2


def _to_dict(s: SmokeResult) -> dict:
    return {
        "host_prereq": s.host_prereq,
        "build": s.build,
        "container_up": s.container_up,
        "tier1_basic_env": asdict(s.tier1_basic_env),
        "tier2_project_imports": asdict(s.tier2_project_imports),
        "overall": s.overall,
    }


if __name__ == "__main__":
    sys.exit(main())
