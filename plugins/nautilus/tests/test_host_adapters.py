"""Tests for the Claude Code adapter layer: `commands/` and `agents/`.

Only Claude Code reads these files; every other host uses the skills directly.
That is why they rot unnoticed: a command can point at a skill that no longer
exists, or grow a body that duplicates it. `lib/ci/check_frontmatter.py` catches
unparseable frontmatter repo-wide and `check_description_budget.py` the length;
what is asserted here is the shape on top of that.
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


@pytest.mark.parametrize("path", COMMANDS, ids=lambda p: p.name)
def test_command_leaves_delegation_to_the_router(path):
    # Who runs a stage is one rule, under "Delegation" in the router.
    assert "delegate" not in body(path).lower(), f"{path.name} states its own delegation rule"


def test_the_router_states_the_delegation_rule():
    assert "\n## Delegation\n" in (PLUGIN_ROOT / "skills/nautilus-router/SKILL.md").read_text()


@pytest.mark.parametrize("path", AGENTS, ids=lambda p: p.name)
def test_agent_frontmatter(path):
    meta = frontmatter(path)
    assert meta.get("name") == path.stem, \
        f"{path.name}: frontmatter name must equal the file stem"
    assert meta.get("description")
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
    """Delegation and nesting are allowed; prose arguing against them suppressed dispatch entirely."""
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
    """Instructions name actions, not tools: only Claude Code has a `Read`/`Bash`/`Task` vocabulary."""
    text = path.read_text(encoding="utf-8")
    for phrase in ("Read tool", "Bash tool", "Write tool", "Task(", "Skill(",
                   "Agent(", "subagent_type", "AskUserQuestion"):
        assert phrase not in text, f"{path.name} names a tool: {phrase!r}"


@pytest.mark.parametrize("path", COMMANDS, ids=lambda p: p.name)
def test_router_names_every_command(path):
    # Commands are hidden from the model, so the router is where a plain-words
    # question about the plugin's entry points learns they exist.
    router = (PLUGIN_ROOT / "skills/nautilus-router/SKILL.md").read_text(encoding="utf-8")
    assert f"/nautilus:{path.stem}" in router, f"router does not name /nautilus:{path.stem}"
