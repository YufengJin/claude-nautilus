"""The calls written in the agent-facing markdown are calls that exist.

An agent copies a documented command verbatim, so a renamed script, flag, skill,
subagent or MCP tool breaks it at run time and nowhere else.
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
SKILLS = {p.parent.name for p in PLUGIN.glob("skills/*/SKILL.md")}
AGENTS = {p.stem for p in PLUGIN.glob("agents/*.md")}
ENTRY_POINTS = sorted([*PLUGIN.glob("commands/*.md"), *PLUGIN.glob("agents/*.md")])
DOCS = sorted([*PLUGIN.glob("skills/**/*.md"), *ENTRY_POINTS])
MCP_TOOLS = set(re.findall(r"@mcp\.tool\(\)\s+def (\w+)",
                           (PLUGIN / "mcp/nautilus/server.py").read_text()))

SCRIPTS = [p for d in ("lib", "hooks", "skills/*/scripts") for p in PLUGIN.glob(f"{d}/**/*.py")]
# Copied or rendered into the target repo, then run there as scripts/X.py or tests/X.py.
GENERATED = [p for p in PLUGIN.glob("skills/*/assets/**/*.py*")
             if "finetune" not in p.parts and "__pycache__" not in p.parts]

# A fenced block, an indented python command, or an inline code span.
SNIPPET = re.compile(
    r"^[ >]*(?P<fence>```+|~~~+)[^\n]*\n(?P<block>.*?)^[ >]*(?P=fence)[ \t]*$"
    r"|^ {4,}(?P<indented>[^\n`]*\bpython3? [^\n`]*)$"
    r"|(?<!`)`(?P<span>(?:[^`\n]|\n(?!\s*\n))+)`(?!`)", re.M | re.S)
SEPARATORS = {"|", "||", "&&", ";", "&", "--"}


def simple_commands(line: str) -> list[list[str]]:
    # `<this skill's dir>` is one word, and its apostrophe is not a quote.
    line = re.sub(r"<[^<>\n]+>", lambda m: re.sub(r"[\s'\"]", "_", m[0]), line)
    try:
        tokens = shlex.split(line, comments=True)
    except ValueError:  # a quoted string that spans lines
        tokens = line.split()
    commands: list[list[str]] = [[]]
    for token in tokens:
        if token in SEPARATORS:
            commands.append([])
        elif " " in token and ".py" in token:  # sh -c '...'
            commands += [*simple_commands(token), []]
        else:
            commands[-1].append(token.strip("();"))
            if token.endswith(";"):
                commands.append([])
    return commands


def calls(text: str):
    """(line number, launcher or None, script path, arguments) for each python script call."""
    text = text.replace("\\\n", "\v")  # joined, but still countable as a line
    for m in SNIPPET.finditer(text):
        start, body = m.start(m.lastgroup), m[m.lastgroup]
        lines = [body.replace("\n", " ")] if m.lastgroup == "span" else body.split("\n")
        for line in lines:
            for words in simple_commands(line.replace("\v", " ")):
                for i, word in enumerate(words):
                    python = re.search(r"(?:^|[ /])(python3?)(?: -[A-Zu]+)*$", " ".join(words[:i]))
                    if word.endswith(".py") and (i == 0 or python):
                        yield (1 + len(re.findall("[\n\v]", text[:start])),
                               python and python[1], word, words[i + 1:])
                        break
            start += len(line) + 1


def resolve(doc: Path, launcher: str | None, path: str, args: list[str]) -> list[Path] | None:
    """Files the call can mean; [] when it must be ours and is missing, None when it is not ours."""
    parts = doc.relative_to(PLUGIN).parts
    home = PLUGIN / "skills" / parts[1] if parts[0] == "skills" else PLUGIN
    if m := re.match(r"\$\{?CLAUDE_PLUGIN_ROOT\}?/", path):
        return [p for p in [PLUGIN / path[m.end():]] if p.is_file()]
    if m := re.match(r"<(?:[^>]*[^a-z>])?(?:lib|skill|plugin)(?:[^a-z>][^>]*)?>/", path):
        bases = {home, PLUGIN, *PLUGIN.glob("lib/*")}
        return [b / path[m.end():] for b in bases if (b / path[m.end():]).is_file()]
    if "/" not in path:
        return [p for p in SCRIPTS + GENERATED if p.name.split(".py")[0] == path[:-3]] or None
    if hits := [b / path for b in {home, PLUGIN} if (b / path).is_file()]:
        return hits
    if re.search(r"(^|/)(scripts|tests)/[^/]+$", path):
        name = path.rsplit("/", 1)[1]
        if hits := [p for p in GENERATED if p.name.split(".py")[0] == name[:-3]]:
            return hits
    # python3 is the host running our script; python is the target repo's container.
    runs_here = launcher == "python3" or (launcher is None and args)
    ours = re.match(r"(\.\./|lib/|hooks/)", path) or (runs_here and re.match(r"[\w.]", path))
    return [] if ours else None


@lru_cache(maxsize=None)
def interface(script: Path, action: str = "") -> tuple[frozenset[str], frozenset[str]]:
    """(long flags, values of the leading choice positional or subcommand)."""
    if script in GENERATED:  # imports that exist only in the container, or {{slots}}
        literals = re.findall(r"add_argument\(\s*((?:[\"'][^\"']+[\"'][\s,]*)+)", script.read_text())
        return frozenset(re.findall(r"--[a-z][\w-]*", " ".join(literals))), frozenset()
    run = subprocess.run([sys.executable, str(script), *action.split(), "--help"],
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60,
                         env={**os.environ, "NO_COLOR": "1"})
    usage = run.stdout.split("\n\n")[0] if run.returncode == 0 else ""
    flags = re.findall(r"--[a-z][\w-]*", usage)
    flags += re.findall(r"^  -\w.*?(--[a-z][\w-]*)", run.stdout, re.M)  # usage shows only -x
    positional = re.search(r"(?<!\S)\{([^}]+)\}", re.sub(r"-[\w-]+ \{[^}]*\}", "", usage))
    actions = positional[1].split(",") if positional else ()
    if "usage:" not in run.stdout:  # hold.py prints its docstring to stderr
        actions = re.findall(rf'{re.escape(script.name)}"? ([a-z]+)', run.stderr)
    return frozenset(flags), frozenset(actions)


def long_flags(words: list[str]) -> set[str]:
    return {m[0] for w in words if (m := re.match(r"--[a-z][\w-]*", w))}


def rejected(script: Path, args: list[str]) -> set[str]:
    words = [w for a in args for w in re.split(r"[|\[\]]", a) if w]  # a|b, [--optional]
    if not words:
        return set()
    known, actions = interface(script)
    action = next((w for w in words if w in actions), "")
    if actions and not action and not words[0].startswith("-"):
        return {words[0]}
    unknown = long_flags(words) - known
    return unknown and unknown - interface(script, action)[0]


def problems(doc: Path, text: str) -> list[str]:
    found = []
    for line, launcher, path, args in calls(text):
        where = f"{doc.relative_to(PLUGIN)}:{line}: {path}"
        scripts = resolve(doc, launcher, path, args)
        if scripts == []:
            found.append(f"{where} does not exist")
        elif scripts:
            bad = min((rejected(s, args) for s in scripts), key=len)
            if bad:
                found.append(f"{where} does not accept {sorted(bad)}")
    return found


def test_every_documented_script_call_is_accepted():
    bad = [p for doc in DOCS for p in problems(doc, doc.read_text())]
    assert not bad, "\n".join(bad)


def test_the_parser_finds_the_calls():
    """Without this, a parser that matches nothing passes the test above."""
    ours = [(s[0].name, args) for doc in DOCS
            for _, launcher, path, args in calls(doc.read_text())
            if (s := resolve(doc, launcher, path, args)) and args]
    flags = {(name, flag) for name, args in ours for flag in long_flags(args)}
    assert len({name for name, _ in ours}) >= 10, sorted({name for name, _ in ours})
    assert len(flags) >= 30, sorted(flags)


# Flags of docker, uv, sbatch, torchrun and policy-websocket-probe that the text names alone.
FOREIGN_FLAGS = {
    "--action-dim", "--active", "--camera", "--dependency", "--gui", "--index-strategy",
    "--master_addr", "--master_port", "--nnodes", "--node_rank", "--standalone", "--state", "--token",
}


def test_a_flag_named_without_its_script_exists_somewhere():
    """`re-run with --factory` has no script to check it against."""
    known = FOREIGN_FLAGS.union(*(interface(s)[0] for s in SCRIPTS + GENERATED if "ci" not in s.parts))
    named = {(flag, str(doc.relative_to(PLUGIN))) for doc in DOCS
             for flag in re.findall(r"(?<!`)`(--[a-z][\w-]*)[^`]*`", doc.read_text())}
    assert len(named) >= 30
    assert not {(flag, doc) for flag, doc in named if flag not in known}


SKILL = "${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/scripts"


@pytest.mark.parametrize(("text", "expected"), [
    (f'```bash\npython3 "{SKILL}/validate_spec.py" \\\n  x.json --strict\n```', []),
    (f'```bash\npython3 "{SKILL}/validate_spec.py" \\\n  x.json --strictt\n```', ["--strictt"]),
    (f"```\ntrue\npython3 {SKILL}/validate_specs.py x.json\n```", [":3:", "does not exist"]),
    ("Run `scripts/validate_spec.py\n--nope x.json`.", ["--nope"]),
    ("    python3 lib/registry/registry_verify.py --name a|b [--dryrun]", ["--dryrun"]),
    ("`../package-benchmark/scripts/check_pin.py --repo x`", ["does not exist"]),
    ("```\npython3 <this skill's dir>/scripts/gone.py\n```", ["does not exist"]),
    ("```\npython3 <lib>/render_base.py rendr <repo>\n```", ["rendr"]),
    ("```\npython3 ${CLAUDE_PLUGIN_ROOT}/hooks/hold.py ad 'x | done when: y'\n```", ["ad"]),
    ("```\npython3 ${CLAUDE_PLUGIN_ROOT}/hooks/hold.py done <n|all>\n```", []),
    ("```\nuv run python3 -u scripts/gone.py\n```", ["does not exist"]),
    ("```\n$C exec x sh -c 'python scripts/run_eval.py --episode 1'\n```", ["--episode"]),
    ("```\npython train.py --task x && python <repo>/scripts/own.py --x\n```", []),
])
def test_a_wrong_call_is_reported(text, expected):
    found = problems(PLUGIN / "skills/package-benchmark/SKILL.md", text)
    assert len(found) == bool(expected), found
    assert all(e in found[0] for e in expected)


@pytest.mark.parametrize("path", ENTRY_POINTS, ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_entry_points_name_a_skill_that_exists(path):
    text = path.read_text()
    named = set(re.findall(r"`(?:nautilus:)?([\w-]+)`\s+skill|skills/([\w-]+)/", text))
    skills = {a or b for a, b in named}
    assert skills, f"{path.name} names no skill"
    assert skills <= SKILLS, f"no such skill: {sorted(skills - SKILLS)}"


def test_named_subagents_exist():
    named = {n for doc in DOCS for n in re.findall(r"`(nautilus-[a-z-]+)`", doc.read_text())}
    assert named & AGENTS
    assert named <= AGENTS | SKILLS, sorted(named - AGENTS - SKILLS)


def test_named_mcp_tools_exist():
    tool = re.compile(r"\bmcp__\w+?__([a-z_]+)\b"
                      r"|\b((?:list|lookup|get)_(?:benchmark|polic|robot|dataset)\w*)\b")
    named = {a or b for doc in DOCS for a, b in tool.findall(doc.read_text())}
    assert named
    assert named <= MCP_TOOLS, sorted(named - MCP_TOOLS)
