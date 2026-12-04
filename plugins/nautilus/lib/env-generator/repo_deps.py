"""What a repo declares, read the same way by render_base.py and smoke_test.py."""
from __future__ import annotations

import ast
import configparser
import json
import re
from pathlib import Path

DEPENDENCY_FILES = ("pyproject.toml", "requirements.txt", "uv.lock", "setup.py", "setup.cfg")

# A quoted string, kept, or a comment. pip and TOML both allow a `#` inside a value
# (`...git#egg=x`), so a comment starts a line or follows a space or a closed item.
_STRING_OR_COMMENT = re.compile(
    r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|(?:^|(?<=[\s,\])}]))\#.*""", re.MULTILINE)


def dependency_texts(repo: Path) -> dict[str, str]:
    """{dependency file: its text without comments}, for the files the repo has."""
    texts = {}
    for name in DEPENDENCY_FILES:
        try:
            text = (repo / name).read_text(errors="replace")
        except OSError:
            continue
        texts[name] = _STRING_OR_COMMENT.sub(lambda m: m[1] or "", text)
    return texts


def read_install_plan_json(repo: Path) -> dict | None:
    """Load <repo>/.nautilus/install_plan.json if present; return None otherwise.

    The plan is written by the dockerize-repo skill after reading README + markdown
    (see skills/dockerize-repo/references/install-plan.md). When absent, the
    renderer falls back to an install block derived from the probe alone.
    """
    try:
        return json.loads((repo / ".nautilus" / "install_plan.json").read_text())
    except (OSError, ValueError):
        return None


def plan_commands(repo: Path) -> str:
    """Everything the install plan runs, and none of its evidence."""
    plan = read_install_plan_json(repo) or {}
    return json.dumps([plan.get(key) or [] for key in
                       ("installation_steps", "third_party_clones", "post_install_hooks")])


def declared_requirements(repo: Path) -> tuple[set[str], set[str]]:
    """Requirement strings of the default install, and those of extras and groups.

    uv.lock is not read: it does not say which of its packages a given install selects.
    """
    default: set[str] = set()
    optional: set[str] = set()
    texts = dependency_texts(repo)

    for line in map(str.strip, texts.get("requirements.txt", "").splitlines()):
        if line and not re.match(r"-(?!e\b|-editable\b)", line):  # an option, not a package
            default.add(line)

    # Read line by line: tomllib needs Python 3.11, and the host's python3 may be older.
    table, found = "", None
    for line in texts.get("pyproject.toml", "").splitlines():
        if header := re.match(r"\s*\[\[?([^][]+)\]\]?\s*$", line):
            table, found = header[1].strip(), None
            continue
        if found is None and (key := re.match(r"""\s*["']?([\w.-]+)["']?\s*=""", line)):
            if re.fullmatch(r"tool\.poetry(\..+)?\.(dev-)?dependencies", table):
                is_default = (table == "tool.poetry.dependencies"
                              and not re.search(r"\boptional\s*=\s*true", line))
                (default if is_default else optional).add(key[1])
            elif f"{table}.{key[1]}".lstrip(".") == "project.dependencies":
                found = default
            elif (key[1] in ("dependencies", "optional-dependencies")
                  or table in ("project.optional-dependencies", "dependency-groups")):
                found = optional
            if "[" not in line:  # no array, so it ends here
                found = None
        if found is not None:
            found.update(a or b for a, b in re.findall(r'"([^"]*)"|\'([^\']*)\'', line))
            if "]" in re.sub(r'"[^"]*"|\'[^\']*\'', "", line):
                found = None

    cfg = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cfg.read_string(texts.get("setup.cfg", ""))
    except configparser.Error:
        pass
    default.update(cfg.get("options", "install_requires", fallback="").split("\n"))
    if cfg.has_section("options.extras_require"):
        optional.update("\n".join(dict(cfg["options.extras_require"]).values()).split("\n"))

    try:
        tree = ast.parse((repo / "setup.py").read_text(errors="replace"))
    except (OSError, SyntaxError, ValueError):
        tree = ast.Module(body=[], type_ignores=[])
    nodes = list(ast.walk(tree))
    assigned = {target.id: node.value for node in nodes if isinstance(node, ast.Assign)
                for target in node.targets if isinstance(target, ast.Name)}
    for keyword in (n for n in nodes if isinstance(n, ast.keyword)):
        into = {"install_requires": default, "extras_require": optional}.get(keyword.arg)
        if into is None:
            continue
        value = keyword.value
        if isinstance(value, ast.Name):
            value = assigned.get(value.id, value)
        into.update(n.value for n in ast.walk(value)
                    if isinstance(n, ast.Constant) and isinstance(n.value, str))

    return default - {""}, optional - {""}


def pyproject_lists_dependencies(repo: Path) -> bool:
    """Whether `uv pip install -r pyproject.toml` reads the dependencies without building.

    uv reads them from a `[project]` table whose `dynamic` names neither `dependencies`
    nor `optional-dependencies`; otherwise, a `[tool.poetry]`-only file included, it asks
    the build backend, which needs files that /build does not hold.
    """
    table, has_project, dynamic, in_dynamic = "", False, [], False
    for line in dependency_texts(repo).get("pyproject.toml", "").splitlines():
        if header := re.match(r"\s*\[\[?([^][]+)\]\]?\s*$", line):
            table, in_dynamic = header[1].strip(), False
            has_project |= table == "project"
            continue
        if table == "project" and re.match(r"""\s*["']?dynamic["']?\s*=""", line):
            in_dynamic = True
        if in_dynamic:
            dynamic += [a or b for a, b in re.findall(r'"([^"]*)"|\'([^\']*)\'', line)]
            in_dynamic = "]" not in re.sub(r'"[^"]*"|\'[^\']*\'', "", line)
    return has_project and not {"dependencies", "optional-dependencies"} & set(dynamic)
