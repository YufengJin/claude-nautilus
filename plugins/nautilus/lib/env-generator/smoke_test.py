#!/usr/bin/env python3
"""Two-tier smoke probe for the docker/ that render_base.py wrote.

Neither tier runs before /tmp/entrypoint_done exists in the container.

Tier 1 — basic env:
    `nvidia-smi -L` lists a GPU, and one framework sees one. gpu_runtime names
    the framework probed, from those that the container has
    (installed_frameworks) or that the default install, without extras, or the
    install plan declares (declared_frameworks). With both it is jax if
    probe.json:quirks has is_jax_repo, else torch.
      torch: torch.cuda.is_available() and device_count() >= 1
      jax:   jax.default_backend() == 'gpu' and device_count() >= 1
      none:  neither is declared or installed. Both probes are
             "not_applicable", which is not a pass: the tier then shows only
             that nvidia-smi sees the GPUs that device_count counts.

Tier 2 — project imports:
    Takes the module-level imports of the repo's 12 most informative Python
    files that have third-party ones (tested_files), and imports their root
    modules in one process. On failure it records that error, then tries each
    module alone to name the ones that fail (imports_failed), or, when each
    passes alone, the batch as "<modules> (together)"; only the batch can
    pass, so the tier is then at most "partial". A module imported only
    inside a block or function is not tested. unlocked_sim_deps lists those of
    pytorch3d, kaolin, nvdiffrast, warp and curobo that the source imports, at
    any indentation, and that no dependency file names as they are imported; one
    declared under another distribution name is listed too. No other package is
    scanned.

Usage:
    python smoke_test.py <repo_path> [--container <name>] [--build] [--up]

Output: structured JSON verdict to stdout.
Exit code: 0 if overall == "pass", 1 if "partial", 2 if "fail".
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

from repo_deps import declared_requirements, plan_commands

# Stdlib top-level names, filtered out of tier 2 (always "pass", they only inflate
# imports_total). A literal, not sys.stdlib_module_names: this runs on the host's
# python3, which may predate 3.10.
STDLIB_MODULES = {
    "abc", "argparse", "array", "ast", "asyncio", "atexit", "base64", "binascii",
    "bdb", "bisect", "builtins", "bz2", "cProfile", "calendar", "cmath", "cmd",
    "code", "codecs", "codeop", "collections", "colorsys", "compileall",
    "concurrent", "configparser", "contextlib", "contextvars", "copy", "curses",
    "dbm", "ensurepip", "ftplib", "grp", "opcode", "poplib", "pyexpat",
    "readline", "rlcompleter",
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

READY_SENTINEL = "/tmp/entrypoint_done"  # touched by entrypoint.sh when it succeeds
READY_TIMEOUT_S = 600

# {framework: the packages that need it}
FRAMEWORKS = {
    "torch": r"\b(?:torch|torchvision|torchaudio)\b",
    "jax": r"\b(?:jax|jaxlib|flax|optax)\b",
}


@dataclass
class Tier1Result:
    verdict: str = "skipped"           # pass | fail | skipped
    nvidia_smi: str = "skipped"        # pass | fail
    torch_cuda: str = "skipped"        # pass | fail | skipped (jax probed) | not_applicable
    jax_cuda: str = "skipped"          # pass | fail | skipped (torch probed) | not_applicable
    gpu_runtime: str = ""              # torch | jax | none; "" when that was not determined
    declared_frameworks: list = field(default_factory=list)   # by the default install or the plan
    installed_frameworks: list = field(default_factory=list)  # in the container
    device_count: int = 0              # as the framework counts; as nvidia-smi does for "none"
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
    unlocked_sim_deps: list = field(default_factory=list)  # imported in source, absent from deps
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
        pkgs = cfg.get("packages") or []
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


def _rank_top_level_files(repo: Path) -> list[Path]:
    """The repo's Python files, the most informative for the AST scan first.

    1. Main package's __init__.py (forces evaluation of the whole package).
    2. Entry scripts by score (have main + __main__, prefer scripts/bin/examples/demos).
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

    # Entry scripts: rglob for *.py, score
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
    return chosen + [p for _, p in candidates]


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


def _collect_imports_for_repo(repo: Path, max_files: int = 12) -> tuple[list[Path], set[str]]:
    """The imports to test, from the `max_files` best-ranked files that have any."""
    files: list[Path] = []
    imports: set[str] = set()
    for f in _rank_top_level_files(repo):
        roots = _filter_local_to_file_imports(f, repo, _collect_module_level_imports(f))
        if roots := roots - STDLIB_MODULES:
            files.append(f)
            imports |= roots
            if len(files) == max_files:
                break
    return files, imports


# ---------------------------------------------------------------------------
# Container execution
# ---------------------------------------------------------------------------

def _run(cmd: list[str], timeout: int, cwd: Path | None = None) -> tuple[int, str, str]:
    """Run a host command. Returns (returncode, stdout, stderr), also when it
    times out: an exception would exit 1, which means "partial"."""
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s"
    except FileNotFoundError:
        return 127, "", f"{cmd[0]}: command not found on host"


def _docker_exec(container: str, py_code: str, timeout: int = 60) -> tuple[int, str, str]:
    """Run python code inside the container. Returns (returncode, stdout, stderr)."""
    return _run(["docker", "exec", "-i", container, "python", "-c", py_code], timeout)


def _container_state(container: str) -> str:
    """`<status> <restart count>` of the container with exactly this name, or ""."""
    return _run(["docker", "container", "inspect", "-f",
                 "{{.State.Status}} {{.RestartCount}}", container], 10)[1].strip()


def _container_running(container: str) -> bool:
    return _container_state(container).startswith("running ")


def _is_ready(container: str) -> bool:
    return _run(["docker", "exec", container, "test", "-f", READY_SENTINEL], 30)[0] == 0


def wait_until_ready(container: str) -> str:
    """Wait for entrypoint.sh to finish. Returns "", or why it did not."""
    first = _container_state(container)
    deadline = time.monotonic() + READY_TIMEOUT_S
    while time.monotonic() < deadline:
        time.sleep(2)
        state = _container_state(container)
        if state != first or not state.startswith("running "):
            return (f"container {container!r} exited or restarted before {READY_SENTINEL} existed: "
                    f"status and restart count went from {first!r} to {state!r}; see `docker logs`")
        if _is_ready(container):
            return ""
    return f"container {container!r} has no {READY_SENTINEL} after {READY_TIMEOUT_S}s; see `docker logs`"


# ---------------------------------------------------------------------------
# Tier execution
# ---------------------------------------------------------------------------

# Heavy CUDA sim deps often imported but never declared. Several upstream repos
# (RoboTwin, IsaacLab benchmarks) swallow the ImportError in retry loops, so a
# guarded import that tier 2 skips can still sink a run.
SIM_DEPS_TO_CHECK = ("pytorch3d", "kaolin", "nvdiffrast", "warp", "curobo")  # matched case-blind


def _read_locked_packages(repo: Path) -> set[str]:
    """Lowercase set of the package names that any dependency file declares."""
    locked: set[str] = set()
    uv_lock = repo / "uv.lock"
    if uv_lock.is_file():
        try:
            for m in re.finditer(r'^name = "([^"]+)"', uv_lock.read_text(), re.MULTILINE):
                locked.add(m.group(1).lower())
        except OSError:
            pass
    for requirement in set().union(*declared_requirements(repo)):
        locked.add(re.split(r"[<>=!~ \[;@]", requirement)[0].lower())
    return locked


def _scan_unlocked_sim_deps(repo: Path) -> list[dict]:
    """Scan repo .py files for `import <SIM_DEP>` lines and cross-check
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
    """Load quirks from <repo>/.nautilus/probe.json if present."""
    probe_path = repo / ".nautilus" / "probe.json"
    if not probe_path.is_file():
        return []
    try:
        return list(json.loads(probe_path.read_text()).get("quirks") or [])
    except (OSError, json.JSONDecodeError):
        return []


def _declared_frameworks(repo: Path) -> set[str]:
    """Frameworks that the default install, without extras, or the install plan needs."""
    text = "\n".join([*declared_requirements(repo)[0], plan_commands(repo)])
    return {name for name, packages in FRAMEWORKS.items() if re.search(packages, text, re.IGNORECASE)}


def _installed_frameworks(container: str) -> list[str] | None:
    """Frameworks the container's python can find, or None when it gave no answer."""
    # `python -c` starts in the repo, whose own directories are not installed packages.
    code = ("import sys; sys.path = [p for p in sys.path if p]; "
            "from importlib.util import find_spec; "
            f"print('installed=', *[m for m in {tuple(FRAMEWORKS)} if find_spec(m)])")
    rc, out, _ = _docker_exec(container, code)
    m = re.search(r"^installed=(.*)$", out, re.MULTILINE)
    return m[1].split() if rc == 0 and m else None


def run_tier1(container: str, quirks: list[str] | None = None,
              declared: set[str] | None = None) -> Tier1Result:
    r = Tier1Result(declared_frameworks=sorted(declared or ()))
    if not _container_running(container):
        r.verdict = "skipped"
        r.error = f"container {container!r} is not running"
        return r

    # Count the GPUs it lists: the exit status alone does not say that there is one.
    rc, out, err = _run(["docker", "exec", "-i", container, "nvidia-smi", "-L"], 30)
    gpus = len(re.findall(r"^GPU \d+:", out, re.MULTILINE))
    r.nvidia_smi = "pass" if rc == 0 and gpus else "fail"
    if r.nvidia_smi == "fail":
        r.error = ((err or out).strip().splitlines() or ["nvidia-smi listed no GPU"])[-1]

    installed = _installed_frameworks(container)
    if installed is None:
        r.verdict = "fail"
        r.error = r.error or "the container's python did not say which frameworks it has"
        return r
    r.installed_frameworks = installed
    needed = {*r.declared_frameworks, *installed}

    if "jax" in needed and ("is_jax_repo" in (quirks or []) or "torch" not in needed):
        r.gpu_runtime = "jax"
        code = (
            "import jax, sys; "
            "print('platform=', jax.default_backend()); "
            "print('device_count=', jax.device_count()); "
            "sys.exit(0 if jax.default_backend() == 'gpu' else 1)"
        )
        refusal = "jax.default_backend() != 'gpu'"
    elif "torch" in needed:
        r.gpu_runtime = "torch"
        code = (
            "import torch, sys; "
            "print('cuda_available=', torch.cuda.is_available()); "
            "print('device_count=', torch.cuda.device_count()); "
            "sys.exit(0 if torch.cuda.is_available() else 1)"
        )
        refusal = "torch.cuda.is_available() returned False"
    else:
        r.gpu_runtime = "none"
        r.torch_cuda = r.jax_cuda = "not_applicable"
        r.device_count = gpus
        r.verdict = r.nvidia_smi
        return r

    rc, out, err = _docker_exec(container, code, timeout=60)
    probe = "pass" if rc == 0 else "fail"
    if r.gpu_runtime == "jax":
        r.jax_cuda = probe
    else:
        r.torch_cuda = probe
    m = re.search(r"device_count=\s*(\d+)", out)
    if m:
        r.device_count = int(m.group(1))
    if rc != 0:
        r.error = ((err or out).strip().splitlines() or [refusal])[-1]

    if r.nvidia_smi == "pass" and probe == "pass" and r.device_count >= 1:
        r.verdict = "pass"
    else:
        r.verdict = "fail"
    return r


def run_tier2(container: str, repo: Path) -> Tier2Result:
    r = Tier2Result()
    # Independent of container state — works even if the container is down.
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

    r.error = ((err or out).strip().splitlines() or [f"exit status {rc}"])[-1]

    # Batched failed → run individual probes to diagnose
    for mod in sorted_imports:
        irc, iout, ierr = _docker_exec(container, f"import {mod}", timeout=60)
        if irc == 0:
            r.imports_passed += 1
        else:
            err_msg = (ierr or iout).strip().splitlines()
            err_line = err_msg[-1] if err_msg else f"exit status {irc}"
            r.imports_failed.append(asdict(FailedImport(module=mod, error=err_line)))

    if not r.imports_failed:  # each passes alone, so the failure is the combination
        r.imports_failed.append(asdict(FailedImport(
            module=f"{', '.join(sorted_imports)} (together)", error=r.error)))

    if r.imports_passed > 0:
        r.verdict = "partial"
    else:
        r.verdict = "fail"
    return r


# ---------------------------------------------------------------------------
# Optional build / up steps (so the agent can call us as a one-shot)
# ---------------------------------------------------------------------------

def run_host_prereq(repo: Path) -> str:
    """`pass` / `fail` / `missing`.

    `missing`, not `skipped`, and `main` treats it as fatal: the caller asked
    for the check, and a rendered repo always carries docker/check_prereqs.sh,
    so its absence means the render did not finish.
    """
    script = repo / "docker" / "check_prereqs.sh"
    if not script.is_file():
        return "missing"
    rc, _, _ = _run(["bash", str(script)], 60)
    return "pass" if rc == 0 else "fail"


def compose_project(repo: Path, compose_file: Path) -> str:
    """The `-p` project for this repo: the slug render_base.py prints in its next steps.

    Without `-p`, compose names the project after the compose file's directory
    (`docker`), so every checkout shares one project and a container brought up
    with `-p <slug>` collides with ours on container_name.
    """
    return re.sub(r"-(headless|gui)$", "", derive_container_name(repo, compose_file))


def run_build(repo: Path, compose_file: Path) -> tuple[str, str]:
    """Returns (verdict, build_log_tail). Tail is last 50 lines on failure."""
    cmd = ["docker", "compose", "-p", compose_project(repo, compose_file),
           "-f", str(compose_file), "build"]
    rc, out, err = _run(cmd, 3600, cwd=repo)
    if rc == 0:
        return "pass", ""
    log = (out + "\n" + err).strip().splitlines()
    return "fail", "\n".join(log[-50:])


def run_up(repo: Path, compose_file: Path) -> str:
    cmd = ["docker", "compose", "-p", compose_project(repo, compose_file),
           "-f", str(compose_file), "up", "-d"]
    rc, _, _ = _run(cmd, 180, cwd=repo)
    return "pass" if rc == 0 else "fail"


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def derive_container_name(repo: Path, compose: Path | None = None) -> str:
    """The name of the container this repo's compose file actually creates.

    Read from the rendered compose, not recomputed: the name follows
    pyproject's `[project] name`, which may differ from the directory name.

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
    p.add_argument("--up", action="store_true", help="Run docker compose up -d first and wait for the entrypoint")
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
        if s.container_up == "pass":
            s.tier1_basic_env.error = wait_until_ready(container)
            if s.tier1_basic_env.error:
                s.container_up = "fail"
        if s.container_up == "fail":
            s.overall = compute_overall(s)
            print(json.dumps({"smoke": _to_dict(s)}, indent=2))
            return 2
    else:
        # If user didn't ask us to up, assume the container is already running
        s.container_up = "pass" if _container_running(container) else "fail"
        if s.container_up == "fail":
            s.overall = "fail"
            s.tier1_basic_env.error = f"container {container!r} not running; pass --up or `docker compose -p <slug> up -d` first"
            print(json.dumps({"smoke": _to_dict(s)}, indent=2))
            return 2
        # Until then, a package that is still to be installed looks like an absent one.
        if not _is_ready(container):
            s.container_up = "fail"
            s.tier1_basic_env.error = f"container {container!r} has no {READY_SENTINEL} yet; see `docker logs`"
            print(json.dumps({"smoke": _to_dict(s)}, indent=2))
            return 2

    s.tier1_basic_env = run_tier1(container, _read_quirks(repo), _declared_frameworks(repo))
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
