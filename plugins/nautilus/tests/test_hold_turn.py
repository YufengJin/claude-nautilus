"""Explicit, per-session turn holds: hold.py -> posttool_hold.py -> stop_hold_turn.py.

Every hook is driven the way the host drives it: a JSON payload on stdin, JSON on
stdout. CLAUDE_PLUGIN_DATA points at a temporary directory, so nothing here touches
real state.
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
HOLD = HOOKS / "hold.py"
sys.path.insert(0, str(HOOKS))
from stop_hold_turn import BLOCK_CAP  # noqa: E402


@pytest.fixture
def env(tmp_path):
    e = dict(os.environ)
    e["CLAUDE_PLUGIN_ROOT"] = str(PLUGIN_ROOT)
    e["CLAUDE_PLUGIN_DATA"] = str(tmp_path / "data")
    e.pop("CLAUDE_CODE_SESSION_ID", None)
    return e


def hook(script, payload, env):
    r = subprocess.run([sys.executable, str(HOOKS / script)], input=json.dumps(payload),
                       capture_output=True, text=True, env=env, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout) if r.stdout.strip() else None


def hold_cmd(env, *args, session="s1", agent=None, cwd="/w"):
    """Run hold.py as the Bash tool would, then the PostToolUse hook on its result."""
    command = f'python3 "{HOLD}" ' + " ".join(f"'{a}'" for a in args)
    r = subprocess.run(["bash", "-c", command], capture_output=True, text=True, env=env,
                       timeout=30)
    if r.returncode != 0:  # PostToolUse does not fire for a failed command
        return r, None
    payload = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": session,
               "cwd": cwd, "tool_input": {"command": command},
               "tool_response": {"stdout": r.stdout, "stderr": r.stderr}}
    if agent:
        payload["agent_id"] = agent
    return r, hook("posttool_hold.py", payload, env)


def stop(env, session="s1", agent=None, cwd="/w"):
    payload = {"hook_event_name": "SubagentStop" if agent else "Stop", "session_id": session,
               "cwd": cwd, "stop_hook_active": False}
    if agent:
        payload["agent_id"] = agent
    return hook("stop_hold_turn.py", payload, env)


def guard(env, command, *, background=False, session="s1", cwd):
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "session_id": session,
               "cwd": str(cwd), "tool_input": {"command": command}}
    if background:
        payload["tool_input"]["run_in_background"] = True
    return hook("pretool_bash_guard.py", payload, env)


def held(out):
    return bool(out) and out.get("decision") == "block"


# ------------------------------------------------------------- explicit add / done

def test_add_then_stop_blocks_with_the_wait_and_the_release_command(env):
    _, post = hold_cmd(env, "add", "smoke rc-x | done when: runs/smoke/DONE exists")
    assert "registered" in post["hookSpecificOutput"]["additionalContext"]
    out = stop(env)
    assert held(out)
    assert "runs/smoke/DONE" in out["reason"]
    assert "hold.py" in out["reason"] and "done" in out["reason"]
    assert f"block 1 of {BLOCK_CAP}" in out["reason"]


def test_same_cwd_other_session_is_not_held(env, tmp_path):
    hold_cmd(env, "add", "eval | done when: results.json", session="s1", cwd=str(tmp_path))
    assert held(stop(env, session="s1", cwd=str(tmp_path)))
    assert stop(env, session="s2", cwd=str(tmp_path)) is None
    assert not (tmp_path / ".nautilus").exists(), "nothing is written into the working dir"


def test_done_all_releases_and_clears_the_counter(env, tmp_path):
    hold_cmd(env, "add", "a | done when: A")
    for _ in range(3):
        assert held(stop(env))
    hold_cmd(env, "done", "all")
    assert stop(env) is None
    assert not list((tmp_path / "data").rglob("*.json")), "resolving every hold removes the file"
    hold_cmd(env, "add", "b | done when: B")
    assert "block 1 of" in stop(env)["reason"], "a new hold starts from a fresh count"


def test_done_by_number_keeps_the_rest(env):
    hold_cmd(env, "add", "a | done when: A")
    hold_cmd(env, "add", "b | done when: B")
    hold_cmd(env, "done", "1")
    out = stop(env)
    assert held(out) and "done when: B" in out["reason"] and "done when: A" not in out["reason"]
    hold_cmd(env, "done", "1")
    assert stop(env) is None


def test_hold_py_alone_registers_nothing(env, tmp_path):
    """Without the PostToolUse hook (command refused, never run, host without hooks)."""
    r = subprocess.run([sys.executable, str(HOLD), "add", "x | done when: y"],
                       capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "nautilus-hold-op: " in r.stdout
    assert not (tmp_path / "data").exists()
    assert stop(env) is None


@pytest.mark.parametrize("args", [[], ["add"], ["done"], ["done", "x"], ["bogus"]])
def test_hold_py_rejects_bad_arguments(env, args):
    r, post = hold_cmd(env, *args)
    assert r.returncode == 2 and post is None


def test_list_reads_this_sessions_holds(env):
    hold_cmd(env, "add", "a | done when: A")
    hold_cmd(env, "add", "c | done when: C", agent="ag1")
    r = subprocess.run([sys.executable, str(HOLD), "list"], capture_output=True, text=True,
                       env={**env, "CLAUDE_CODE_SESSION_ID": "s1"})
    assert "main thread" in r.stdout and "subagent ag1" in r.stdout and "done when: C" in r.stdout
    r = subprocess.run([sys.executable, str(HOLD), "list"], capture_output=True, text=True,
                       env={**env, "CLAUDE_CODE_SESSION_ID": "s2"})
    assert "no open holds" in r.stdout


def test_marker_in_output_of_another_command_is_ignored(env):
    payload = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "session_id": "s1",
               "tool_input": {"command": "cat old.log"},
               "tool_response": {"stdout": 'nautilus-hold-op: {"op": "add", "text": "x"}\n'}}
    assert hook("posttool_hold.py", payload, env) is None
    assert stop(env) is None


def test_empty_state_file_does_not_block(env, tmp_path):
    d = tmp_path / "data" / "holds"
    d.mkdir(parents=True)
    (d / "s1.json").write_text('{"waits": [], "blocks": 5}\n')
    assert stop(env) is None
    assert not (d / "s1.json").exists()


def test_cap_lifts_drops_the_hold_and_warns(env):
    hold_cmd(env, "add", "a | done when: A")
    for _ in range(BLOCK_CAP):
        assert held(stop(env))
    out = stop(env)
    assert "decision" not in out and "NOT been reported" in out["systemMessage"]
    assert stop(env) is None


# ------------------------------------------------------------------ subagents

def test_main_thread_hold_does_not_block_a_subagent(env):
    hold_cmd(env, "add", "main wait | done when: M")
    assert stop(env, agent="ag1") is None
    assert held(stop(env))


def test_subagent_hold_blocks_only_that_subagent(env):
    hold_cmd(env, "add", "sub wait | done when: S", agent="ag1")
    assert held(stop(env, agent="ag1"))
    assert stop(env, agent="ag2") is None
    assert stop(env) is None
    hold_cmd(env, "done", "all", agent="ag1")
    assert stop(env, agent="ag1") is None


def test_subagent_stop_without_agent_id_is_never_held(env):
    hold_cmd(env, "add", "main wait | done when: M")
    out = hook("stop_hold_turn.py", {"hook_event_name": "SubagentStop", "session_id": "s1"}, env)
    assert out is None


# ------------------------------------------- the bash guard no longer registers

@pytest.mark.parametrize("command", [
    "nohup codex exec --sandbox read-only 'review this' > review.log 2>&1 &",
    "setsid nohup flock /tmp/gpu.lock -c 'docker wait rc-train' > h.log 2>&1 &",
    "flock /tmp/gpu.lock -c 'docker wait rc-train'",
    "sbatch --dependency=afterany:123 train.sbatch",
    "docker wait rc-train",
    'grep -n -iE "nohup|flock|sbatch|setsid|docker wait" hooks/pretool_bash_guard.py',
])
def test_keyword_commands_register_nothing(env, tmp_path, command):
    guard(env, command, cwd=tmp_path)
    assert stop(env) is None
    assert not (tmp_path / ".nautilus").exists()
    assert not (tmp_path / "data" / "holds").exists()


def test_run_in_background_registers_nothing(env, tmp_path):
    out = guard(env, "docker build -t x:local .", background=True, cwd=tmp_path)
    assert out is None
    assert stop(env) is None
    assert not (tmp_path / ".nautilus").exists()


def test_background_wait_only_warns_and_registers_nothing(env, tmp_path):
    out = guard(env, "until [ -f DONE ]; do sleep 30; done", background=True, cwd=tmp_path)
    assert out.get("hookSpecificOutput", {}).get("permissionDecision") != "deny"
    assert "background" in out["systemMessage"] and ".nautilus" not in out["systemMessage"]
    assert stop(env) is None


# ------------------------------------------------- dangerous-command guard intact

@pytest.mark.parametrize("command", [
    "rm -rf /",
    "rm -rf ~/*",
    "docker compose -f docker/compose.yaml up -d",
])
def test_dangerous_commands_are_still_refused(env, tmp_path, command):
    out = guard(env, command, cwd=tmp_path)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_undetached_blocking_flock_still_warns(env, tmp_path):
    out = guard(env, "flock /tmp/gpu.lock -c 'docker wait rc-train'", cwd=tmp_path)
    assert "permissionDecision" not in json.dumps(out)
    assert "setsid nohup" in out["systemMessage"]
