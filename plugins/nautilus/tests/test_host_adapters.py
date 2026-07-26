"""Tests for the Claude Code adapter layer: `commands/` and `agents/`.

These files are additive: only Claude Code reads them, and on every other host
the skills work without them. That is exactly why they rot unnoticed -- a
command can point at a skill that no longer exists, or grow a body that
duplicates the skill it was supposed to be a shortcut to, and nothing fails.

The one defect these gates exist for: `commands/benchmark.md` and
`commands/policy.md` once carried an unquoted `argument-hint` whose `[` opened a
YAML flow sequence, so the frontmatter did not parse and the command loaded with
*empty metadata*. It kept working when a human typed it; the model simply never
saw a description to select on. `lib/ci/check_frontmatter.py` catches the parse
failure repo-wide -- what is asserted here is the shape on top of it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
COMMANDS = sorted((PLUGIN_ROOT / "commands").glob("*.md"))
AGENTS = sorted((PLUGIN_ROOT / "agents").glob("*.md"))
SKILLS = {p.parent.name for p in (PLUGIN_ROOT / "skills").glob("*/SKILL.md")}

COMMAND_MAX_LINES = 30
AGENT_MAX_LINES = 40
DESCRIPTION_MAX_CHARS = 1024


def frontmatter(path: Path) -> dict:
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines and lines[0].strip() == "---", f"{path.name} has no frontmatter"
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    data = yaml.safe_load("\n".join(lines[1:end]))
    assert isinstance(data, dict), f"{path.name} frontmatter is not a mapping"
    return data


def body(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    return text.split("---", 2)[2]


def test_there_are_commands_and_agents():
    assert COMMANDS and AGENTS


@pytest.mark.parametrize("path", COMMANDS, ids=lambda p: p.name)
def test_command_frontmatter(path):
    meta = frontmatter(path)
    assert meta.get("description"), f"{path.name} has no description"
    assert len(meta["description"]) <= DESCRIPTION_MAX_CHARS
    # A command is a typed shortcut to a skill. Leaving it model-invocable puts
    # a second, thinner description of the same job in front of the model and
    # invites it to run the shortcut instead of opening the skill.
    assert meta.get("disable-model-invocation") is True, \
        f"{path.name} must be user-invocable only"
    unknown = set(meta) - {
        "description", "argument-hint", "disable-model-invocation",
        "allowed-tools", "model", "arguments",
    }
    assert not unknown, f"{path.name} carries unrecognised keys {unknown}"


@pytest.mark.parametrize("path", COMMANDS, ids=lambda p: p.name)
def test_command_is_thin(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= COMMAND_MAX_LINES, \
        f"{path.name} is {len(lines)} lines; a command hands off, it does not instruct"


@pytest.mark.parametrize("path", COMMANDS, ids=lambda p: p.name)
def test_command_hands_off_to_something_that_exists(path):
    # Either by name, for a command that loads a skill, or by path, for
    # `registry`, which routes into two skills' reference files instead.
    named = {skill for skill in SKILLS if skill in body(path)}
    assert named, f"{path.name} names no installed skill"


@pytest.mark.parametrize("path", AGENTS, ids=lambda p: p.name)
def test_agent_frontmatter(path):
    meta = frontmatter(path)
    assert meta.get("name") == path.stem, \
        f"{path.name}: frontmatter name must equal the file stem"
    assert meta.get("description")
    assert len(meta["description"]) <= DESCRIPTION_MAX_CHARS
    unknown = set(meta) - {
        "name", "description", "model", "effort", "maxTurns", "tools",
        "disallowedTools", "skills", "memory", "background", "isolation",
    }
    assert not unknown, f"{path.name} carries unrecognised keys {unknown}"


@pytest.mark.parametrize("path", AGENTS, ids=lambda p: p.name)
def test_agent_is_thin(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) <= AGENT_MAX_LINES, \
        f"{path.name} is {len(lines)} lines; the skill it loads holds the procedure"


@pytest.mark.parametrize("path", AGENTS, ids=lambda p: p.name)
def test_agent_loads_an_installed_skill(path):
    text = body(path)
    named = {skill for skill in SKILLS if f"`{skill}`" in text}
    assert len(named) == 1, \
        f"{path.name} should delegate to exactly one skill, names {named or 'none'}"


@pytest.mark.parametrize("path", COMMANDS + AGENTS, ids=lambda p: p.name)
def test_no_anti_delegation_prose(path):
    """The measured defect this rewrite removes.

    "Subagents do not nest" appeared eleven times across seven files while the
    instruction to dispatch appeared four times, all inside one command's
    conditional steps. The subagent dispatch count in every archived run of the
    condition defined by these entry points was zero. Claude Code has permitted
    nesting to depth 3 by default since v2.1.219 in any case.
    """
    text = path.read_text(encoding="utf-8").lower()
    for phrase in ("do not nest", "nest-dispatch", "does not nest",
                   "main thread orchestrates", "no nesting"):
        assert phrase not in text, f"{path.name} still argues against delegating: {phrase!r}"


@pytest.mark.parametrize("path", COMMANDS + AGENTS, ids=lambda p: p.name)
def test_no_changelog_prose(path):
    """A prompt is not a changelog; `P0-3 fix` and dated banners belong in git."""
    text = path.read_text(encoding="utf-8")
    for phrase in ("P0-0", "P0-1", "P0-2", "P0-3", "meta-bug", "L1-0", "fix)"):
        assert phrase not in text, f"{path.name} carries a patch marker: {phrase!r}"


@pytest.mark.parametrize("path", COMMANDS + AGENTS, ids=lambda p: p.name)
def test_talks_about_actions_not_tool_names(path):
    """Codex and OpenHands models have no `Read`/`Bash`/`Task` vocabulary.

    Commands and agents are Claude-Code-only, so this is a house-style rule
    rather than a portability one -- but the four spellings of "dispatch a
    subagent" that accumulated in the previous version (`Skill(...)`,
    `Task(...)`, `Agent(subagent_type=...)`, bare prose) are precisely what a
    tool-name vocabulary invites.
    """
    text = path.read_text(encoding="utf-8")
    for phrase in ("Read tool", "Bash tool", "Write tool", "Task(", "Skill(",
                   "Agent(", "subagent_type", "AskUserQuestion"):
        assert phrase not in text, f"{path.name} names a tool: {phrase!r}"
