"""Tests for the four lifecycle hooks.

A hook fails where nobody is looking: it is handed JSON on stdin by the host,
its stdout is consumed by the host, and its exit status is swallowed. The
previous set had three separate silent failures -- one passed every oversized
output straight through when `jq` was missing, one discarded the reason it was
blocking, one appended text that was not JSON -- and none of them was visible in
a transcript. So the properties asserted here are mostly *negative*: never exit
non-zero, never print something that is not JSON, never degrade without saying
so out loud.

Hooks run on Claude Code and OpenCode only. Nothing in the plugin may depend on
them, which is why these tests assert behaviour and not effect.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
HOOKS = PLUGIN_ROOT / "hooks"


def run(script: str, payload, *, env=None, raw: str | None = None):
    """Invoke a hook the way the host does: JSON on stdin, JSON on stdout."""
    environment = dict(os.environ)
    environment["CLAUDE_PLUGIN_ROOT"] = str(PLUGIN_ROOT)
    environment.update(env or {})
    result = subprocess.run(
        [sys.executable, str(HOOKS / script)],
        input=raw if raw is not None else json.dumps(payload),
        capture_output=True, text=True, env=environment, timeout=30,
    )
    assert result.returncode == 0, f"{script} exited {result.returncode}: {result.stderr}"
    if not result.stdout.strip():
        return None
    return json.loads(result.stdout)  # raises if a hook ever emits non-JSON


# ------------------------------------------------------------------- manifest

def test_hooks_json_points_at_files_that_exist():
    manifest = json.loads((HOOKS / "hooks.json").read_text())
    referenced = set()
    for entries in manifest["hooks"].values():
        for entry in entries:
            for handler in entry["hooks"]:
                command = handler["command"]
                assert command.startswith("python3 "), command
                name = command.split("/hooks/")[1].rstrip('"')
                referenced.add(name)
                assert (HOOKS / name).is_file(), f"{name} is wired up but absent"
    on_disk = {p.name for p in HOOKS.glob("*.py")}
    assert on_disk == referenced, f"unwired hook scripts: {on_disk - referenced}"


# --------------------------------------------------------------- SessionStart

def test_session_start_names_the_router():
    out = run("session_start_router_note.py",
              {"hook_event_name": "SessionStart", "source": "startup"})
    assert out["hookSpecificOutput"]["hookEventName"] == "SessionStart"
    assert "nautilus-router" in out["hookSpecificOutput"]["additionalContext"]


def test_session_start_warns_rather_than_naming_a_missing_skill():
    out = run("session_start_router_note.py", {"hook_event_name": "SessionStart"},
              env={"CLAUDE_PLUGIN_ROOT": "/nonexistent/plugin"})
    assert "not installed" in out["systemMessage"]
    assert "hookSpecificOutput" not in out


# ----------------------------------------------------------------- PreToolUse

def guard(command: str, **kwargs):
    return run("pretool_bash_guard.py",
               {"hook_event_name": "PreToolUse", "tool_name": "Bash",
                "tool_input": {"command": command}}, **kwargs)


@pytest.mark.parametrize("command", [
    "rm -rf /",
    "sudo rm -rf /*",
    "rm -rf ~",
    "cd /app && rm -rf /app/LIBERO && git clone https://github.com/x/LIBERO",
    "rm -rf /app/LIBERO; git clone https://github.com/x/LIBERO /app/LIBERO",
    ":(){ :|:& };:",
    "mkfs.ext4 /dev/sdb1",
    "dd if=/dev/zero of=/dev/sda bs=1M",
    "echo hi > /dev/sdb",
    "docker system prune -a --volumes -f",
    "docker volume prune -f",
    "chmod -R 777 /",
])
def test_guard_denies_with_a_reason(command):
    out = guard(command)
    decision = out["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    # The reason is the whole point: the previous hook exited 2, which makes the
    # host ignore stdout, so every block arrived with no explanation attached.
    assert len(decision["permissionDecisionReason"]) > 60
    assert out["decision"] == "block"


@pytest.mark.parametrize("command", [
    "docker compose -f docker/docker-compose.headless.yaml up -d",
    "rm -rf ./build",
    "rm -rf /app/.venv",
    "git clone https://github.com/x/y /tmp/y",
    "rm -rf /tmp/scratch && echo done",
    "git clone https://github.com/x/y && rm -rf y/.git",
    "pytest -q plugins/nautilus/tests",
    "docker system prune -f",
])
def test_guard_stays_out_of_the_way(command):
    assert guard(command) is None


def test_reclone_denial_states_the_three_outcome_rule():
    out = guard("rm -rf /app/LIBERO && git clone https://github.com/x/LIBERO /app/LIBERO")
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    assert "no `.git`" in reason and "three outcomes" in reason


def test_guard_warns_when_it_cannot_read_the_payload():
    out = run("pretool_bash_guard.py", None, raw="not json at all")
    assert "unchecked" in out["systemMessage"]


def test_guard_still_blocks_after_salvaging_a_broken_payload():
    out = run("pretool_bash_guard.py", None, raw='garbage "command": "rm -rf /" trailing')
    assert out["decision"] == "block"


def test_guard_is_silent_on_a_non_bash_payload():
    assert run("pretool_bash_guard.py",
               {"hook_event_name": "PreToolUse", "tool_name": "Read",
                "tool_input": {"file_path": "/x"}}) is None


# ---------------------------------------------------------------- PostToolUse

def fold(command: str, stdout: str, *, env=None, response=None):
    payload = {
        "hook_event_name": "PostToolUse", "tool_name": "Bash",
        "session_id": "sess-abcdef123456", "tool_use_id": "toolu_0123456789",
        "tool_input": {"command": command},
        "tool_response": response if response is not None
        else {"stdout": stdout, "stderr": "", "interrupted": False, "isImage": False},
    }
    return run("posttool_fold_output.py", payload, env=env)


BIG = "\n".join(f"#{i} building layer {i}" for i in range(2000))


def test_fold_replaces_a_long_build_log(tmp_path):
    text = BIG + "\nERROR: failed to solve: process did not complete successfully"
    out = fold("docker compose build", text, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    updated = out["hookSpecificOutput"]["updatedToolOutput"]
    # Shape must match the tool's own output schema, or the host discards it and
    # uses the original. Copying the incoming response is what guarantees that.
    assert set(updated) == {"stdout", "stderr", "interrupted", "isImage"}
    assert updated["stderr"] == ""
    folded = updated["stdout"]
    assert len(folded) < 9000, "host caps hook output strings at 10,000 characters"
    assert "#0 building layer 0" in folded and "ERROR: failed to solve" in folded


def test_fold_keeps_the_full_output_on_disk(tmp_path):
    out = fold("docker build .", BIG, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    folded = out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]
    line = next(ln for ln in folded.splitlines() if "Full output kept at" in ln)
    saved = Path(line.split("Full output kept at ")[1].split(" ")[0])
    assert saved.read_text() == BIG
    assert str(saved).startswith(str(tmp_path))


def test_fold_surfaces_an_error_buried_in_the_middle(tmp_path):
    text = "\n".join(
        ["head"] * 70
        + ["ImportError: libEGL.so.1: cannot open shared object file"]
        + ["filler"] * 400 + ["tail"] * 70
    )
    out = fold("pytest tests/", text, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    assert "libEGL.so.1" in out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]


def test_fold_leaves_a_deliberate_read_alone(tmp_path):
    assert fold("cat notes.md", BIG[:20000],
                env={"CLAUDE_PLUGIN_DATA": str(tmp_path)}) is None


def test_fold_leaves_short_output_alone(tmp_path):
    assert fold("docker compose build", "Successfully built\n",
                env={"CLAUDE_PLUGIN_DATA": str(tmp_path)}) is None


def test_fold_applies_a_hard_cap_to_any_command(tmp_path):
    out = fold("find / -name '*.so'", BIG * 3, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    assert "updatedToolOutput" in out["hookSpecificOutput"]


def test_fold_handles_a_string_tool_response(tmp_path):
    out = fold("docker build .", "", response=BIG,
               env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    assert isinstance(out["hookSpecificOutput"]["updatedToolOutput"], str)


def test_fold_warns_on_a_response_shape_it_cannot_rebuild(tmp_path):
    out = fold("docker build .", "", response=[1, 2, 3],
               env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    assert "systemMessage" in out


def test_fold_admits_when_the_full_output_is_lost():
    out = fold("docker compose build", BIG, env={"CLAUDE_PLUGIN_DATA": "/proc/nope/nope"})
    assert "could not save" in out["systemMessage"]
    assert "could NOT be saved" in out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]


def test_fold_warns_rather_than_silently_passing_a_bad_payload():
    out = run("posttool_fold_output.py", None, raw="{not json")
    assert "unfolded" in out["systemMessage"]


# ------------------------------------------------------------------ audit log

def test_audit_writes_one_valid_json_line_per_event(tmp_path):
    events = [
        {"hook_event_name": "SubagentStart", "session_id": "s1", "agent_id": "a-1",
         "agent_type": "nautilus-dockerize-repo", "cwd": "/app"},
        {"hook_event_name": "SubagentStop", "session_id": "s1", "agent_id": "a-1",
         "agent_type": "nautilus-dockerize-repo", "stop_reason": "end_turn",
         "last_assistant_message": "x" * 5000},
        {"hook_event_name": "Stop", "session_id": "s1", "stop_reason": "end_turn"},
    ]
    for event in events:
        assert run("agent_audit_log.py", event,
                   env={"CLAUDE_PLUGIN_DATA": str(tmp_path)}) is None

    logs = list(tmp_path.rglob("*.jsonl"))
    assert len(logs) == 1
    records = [json.loads(line) for line in logs[0].read_text().splitlines()]
    assert [r["hook_event_name"] for r in records] == \
        ["SubagentStart", "SubagentStop", "Stop"]
    # The question this log exists to answer: which subagent ran, and how often.
    assert records[0]["agent_type"] == "nautilus-dockerize-repo"
    # A whole assistant turn in a greppable log makes it ungreppable.
    assert "last_assistant_message" not in records[1]
    assert all("ts" in r for r in records)


def test_audit_warns_when_it_cannot_write():
    out = run("agent_audit_log.py", {"hook_event_name": "Stop"},
              env={"CLAUDE_PLUGIN_DATA": "/proc/nope/nope", "HOME": "/proc/nope"})
    assert "not recorded" in out["systemMessage"]


def test_audit_warns_on_a_bad_payload():
    assert "systemMessage" in run("agent_audit_log.py", None, raw="]not json[")
