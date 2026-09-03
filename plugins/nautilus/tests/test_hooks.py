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
    "docker compose -p rc-x -f docker/docker-compose.headless.yaml up -d",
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


# --- the destructive-command guard must cover the shell's own spellings -----
#
# From the Codex audit's `plugin-surface` shard. Two rules matched only the
# most literal form of what they exist to stop:
#
#   `rm -rf ~(\s|$|/\s*$)`      let `rm -rf ~/*` through -- the `/` had to be
#                               the END of the argument, and a glob is not --
#                               and never saw `"$HOME"/*` at all
#   `chmod -R 0?777 /(\s|$)`    let `chmod -R 777 /*` through, while its own
#                               sibling rule for `rm` already read
#                               `/(\s|$|\*)`
#
# Both spellings expand to exactly what the rule is for. Parameterised in
# both directions, because a guard that only ever sees the case it blocks is
# indistinguishable from one that blocks everything -- and one that blocks
# ordinary cleanup gets worked around, which costs more than it saves.

import importlib.util as _ilu

_GUARD_SPEC = _ilu.spec_from_file_location(
    "_bash_guard", Path(__file__).resolve().parents[1] / "hooks" / "pretool_bash_guard.py"
)
_BASH_GUARD = _ilu.module_from_spec(_GUARD_SPEC)
_GUARD_SPEC.loader.exec_module(_BASH_GUARD)


def _guard_blocks(command: str) -> bool:
    return any(rx.search(command) for rx, _label, _why in _BASH_GUARD.RULES)


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf ~",
        "rm -rf ~/",
        "rm -rf ~/*",
        'rm -rf "$HOME"/*',
        "rm -rf $HOME",
        "rm -rf ${HOME}/*",
        "chmod -R 777 /",
        "chmod -R 777 /*",
        "chmod -R 0777 /*",
    ],
)
def test_the_guard_blocks_destructive_spellings(command):
    assert _guard_blocks(command), f"slipped through: {command}"


@pytest.mark.parametrize(
    "command",
    [
        "rm -rf ~/scratch",
        "rm -rf $HOME/.cache/tmp",
        "rm -rf ./build",
        "chmod -R 777 /app/data",
        "chmod -R 755 /",
    ],
)
def test_the_guard_leaves_scoped_commands_alone(command):
    assert not _guard_blocks(command), f"over-blocked: {command}"


# --- a CI gate that cannot fail is worse than no gate -----------------------

def _check_frontmatter_mod():
    spec = _ilu.spec_from_file_location(
        "_cf", Path(__file__).resolve().parents[1] / "lib" / "ci" / "check_frontmatter.py"
    )
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_unterminated_frontmatter_fails_even_when_it_parses(tmp_path):
    """`---` with no closing delimiter, and valid YAML after it.

    `split_frontmatter` handed the rest of the file to PyYAML "so the YAML
    parser reports it", and PyYAML did not: `title: foo` is a perfectly good
    mapping, so the gate exited 0 on malformed frontmatter. The guarantee
    was in the docstring and in nothing else.
    """
    m = _check_frontmatter_mod()
    f = tmp_path / "bad.md"
    f.write_text("---\ntitle: foo\nlayout: bar\n")
    status, detail = m.check_file(f)
    assert status == "fail", (status, detail)
    assert "never closes" in (detail or "")


def test_well_formed_frontmatter_still_passes(tmp_path):
    """The other direction: the new refusal must not fire on a good file."""
    m = _check_frontmatter_mod()
    f = tmp_path / "good.md"
    f.write_text("---\nname: x\ndescription: y\n---\n\nbody\n")
    assert m.check_file(f)[0] == "ok"


def test_a_file_with_no_frontmatter_is_not_a_failure(tmp_path):
    m = _check_frontmatter_mod()
    f = tmp_path / "plain.md"
    f.write_text("# just a heading\n")
    assert m.check_file(f)[0] == "none"


# --- the one degraded path that stayed quiet --------------------------------
#
# posttool_fold_output's module docstring: "Every degraded path emits a
# `systemMessage`, because a silent no-op here is invisible until the context
# is already gone." The `tool_response is None` branch returned 0 and said
# nothing -- and it is the exact path a host-side payload change would take.
# Drop `tool_response` from Bash PostToolUse and folding stops for every tool
# at once, silently, until a pytest log has already filled the window.


def _run_hook(payload: dict) -> tuple[int, str]:
    import json
    import subprocess
    import sys

    hook = Path(__file__).resolve().parents[1] / "hooks" / "posttool_fold_output.py"
    p = subprocess.run([sys.executable, str(hook)], input=json.dumps(payload),
                       capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


def test_a_missing_tool_response_key_is_announced():
    """Absent means the payload is not the shape this hook expects."""
    rc, out = _run_hook({"tool_name": "Bash"})
    assert rc == 0                      # PostToolUse can never block
    assert "systemMessage" in out, out
    assert "tool_response" in out


def test_an_explicit_null_tool_response_stays_quiet():
    """Present-and-null means the tool produced nothing, which is ordinary.

    Without this half the fix would announce on every empty result, and a
    hook that talks constantly is one whose messages stop being read.
    """
    rc, out = _run_hook({"tool_name": "Bash", "tool_response": None})
    assert rc == 0
    assert "systemMessage" not in out, out


def test_output_too_small_to_fold_stays_quiet():
    rc, out = _run_hook({"tool_name": "Bash", "tool_response": "hello"})
    assert rc == 0
    assert "systemMessage" not in out, out


# ------------------------------------------------- bash guard: waits and holds

def _bash(command, *, cwd=None, background=False):
    payload = {"tool_name": "Bash", "tool_input": {"command": command}}
    if background:
        payload["tool_input"]["run_in_background"] = True
    if cwd is not None:
        payload["cwd"] = str(cwd)
    return run("pretool_bash_guard.py", payload)


@pytest.mark.parametrize("command", [
    "until [ -d ckpt/000060 ]; do sleep 30; done; echo done",
    "while ! grep -q '=== end' train.log; do sleep 300; done",
    "sleep 600; nvidia-smi",
    "docker wait rc-dp-train",
    "flock /tmp/gpu.lock -c 'docker run --rm train:local python train.py'",
    "tail -F logs/train.log | grep --line-buffered loss",
    "inotifywait -m ckpt/",
])
def test_guard_refuses_a_background_wait_and_registers_the_hold(tmp_path, command):
    out = _bash(command, cwd=tmp_path, background=True)
    decision = out["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    reason = decision["permissionDecisionReason"]
    assert "FOREGROUND" in reason and "run_in_background" in reason and "600000" in reason
    hold = tmp_path / ".nautilus" / "hold-turn"
    assert hold.is_file(), "a refused background wait must still register what was awaited"
    assert command.split()[0] in hold.read_text()


def test_guard_registers_a_readable_first_line_for_a_script(tmp_path):
    script = "setsid nohup flock /tmp/gpu.lock -c 'docker wait rc-train' bash -lc '\n  python train.py \\\n    --steps 60000 --very-long-flag-list " + "x" * 200 + "'"
    _bash(script, cwd=tmp_path)
    line = (tmp_path / ".nautilus" / "hold-turn").read_text().strip()
    assert line.startswith("awaiting: setsid nohup flock /tmp/gpu.lock")
    assert len(line.split(" | done when:")[0]) <= len("awaiting: ") + 100


@pytest.mark.parametrize("command", [
    "until [ -d ckpt/000060 ]; do sleep 30; done; echo done",
    "docker wait rc-dp-train",
    "flock -n /tmp/gpu.lock -c true && echo free",
])
def test_guard_allows_the_same_wait_in_the_foreground(tmp_path, command):
    out = _bash(command, cwd=tmp_path)
    assert out is None or "permissionDecision" not in json.dumps(out)


@pytest.mark.parametrize("command", [
    "flock /tmp/gpu.lock -c 'docker wait rc-train'",
    "sbatch --dependency=afterany:123 train.sbatch",
    "setsid nohup bash launch.sh > session.log 2>&1 < /dev/null &",
])
def test_guard_registers_a_hold_for_long_work_and_lets_it_run(tmp_path, command):
    out = _bash(command, cwd=tmp_path)
    assert out is None or "permissionDecision" not in json.dumps(out)
    hold = tmp_path / ".nautilus" / "hold-turn"
    assert hold.is_file()
    text = hold.read_text()
    assert text.startswith("awaiting: ") and "done when:" in text
    assert "\n" not in text.strip(), "one line per registered wait"
    # Re-running the same command must not duplicate the line.
    _bash(command, cwd=tmp_path)
    assert hold.read_text().count("awaiting: ") == 1


def test_guard_registers_a_hold_for_any_background_command(tmp_path):
    _bash("docker build -t x:local .", cwd=tmp_path, background=True)
    assert (tmp_path / ".nautilus" / "hold-turn").is_file()


@pytest.mark.parametrize("command", [
    "ls -la ckpt/",
    "docker ps --format '{{.Names}}'",
    "python3 scripts/measure_dataset.py",
    "docker run --rm busybox chown -R 1001:1001 /w",
    "docker run -d --name rc-tools --gpus all bench:local tail -f /dev/null",
    "docker compose -p rc-x -f docker/compose.yaml up -d rc-serve",
])
def test_guard_writes_no_hold_for_ordinary_commands(tmp_path, command):
    out = _bash(command, cwd=tmp_path)
    assert out is None
    assert not (tmp_path / ".nautilus").exists()


def test_guard_registers_nowhere_without_a_cwd(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = _bash("docker wait rc-train")
    assert out is None
    assert not (tmp_path / ".nautilus").exists()


# ------------------------------------------------------------ stop hold-turn

def _stop(cwd, **extra):
    payload = {"hook_event_name": "Stop", "session_id": "s1", "cwd": str(cwd),
               "stop_hook_active": False}
    payload.update(extra)
    return run("stop_hold_turn.py", payload)


def test_stop_is_silent_without_a_hold_file(tmp_path):
    assert _stop(tmp_path) is None


def test_stop_blocks_while_the_hold_file_has_lines(tmp_path):
    hold = tmp_path / ".nautilus" / "hold-turn"
    hold.parent.mkdir()
    hold.write_text("training rc-dp-train -> ckpt/060000 exists\n")
    out = _stop(tmp_path)
    assert out["decision"] == "block"
    reason = out["reason"]
    assert "rc-dp-train" in reason, "the model must be handed what it is waiting for"
    assert "FOREGROUND" in reason and "run_in_background" in reason
    assert str(hold) in reason, "the override must be one command away"
    assert "block 1 of" in reason


def test_stop_keeps_blocking_when_stop_hook_active(tmp_path):
    hold = tmp_path / ".nautilus" / "hold-turn"
    hold.parent.mkdir()
    hold.write_text("eval -> results.json\n")
    assert _stop(tmp_path, stop_hook_active=True)["decision"] == "block"
    assert _stop(tmp_path, stop_hook_active=True)["decision"] == "block"
    assert (hold.parent / "hold-turn.blocks").read_text().strip() == "2"


def test_stop_cap_lifts_with_a_warning(tmp_path):
    hold = tmp_path / ".nautilus" / "hold-turn"
    hold.parent.mkdir()
    hold.write_text("training\n")
    (hold.parent / "hold-turn.blocks").write_text("72\n")
    out = _stop(tmp_path)
    assert "decision" not in out
    assert "cap lifted" in out["systemMessage"] and "NOT been reported" in out["systemMessage"]


def test_stop_releases_once_the_file_is_deleted(tmp_path):
    hold = tmp_path / ".nautilus" / "hold-turn"
    hold.parent.mkdir()
    hold.write_text("training\n")
    assert _stop(tmp_path)["decision"] == "block"
    hold.unlink()
    assert _stop(tmp_path) is None


def test_stop_warns_rather_than_failing_on_a_bad_payload():
    out = run("stop_hold_turn.py", None, raw="not json")
    assert "systemMessage" in out and "not checked" in out["systemMessage"]


def test_guard_warns_on_an_undetached_blocking_flock(tmp_path):
    out = _bash("flock /tmp/gpu.lock -c 'docker wait rc-train'", cwd=tmp_path)
    assert "permissionDecision" not in json.dumps(out), "a warning, never a refusal"
    assert "setsid nohup" in out["systemMessage"] and "timeout" in out["systemMessage"]


@pytest.mark.parametrize("command", [
    "setsid nohup flock /tmp/gpu.lock -c 'docker wait rc-train' > holder.log 2>&1 &",
    "flock -n /tmp/gpu.lock -c true && echo free",
    "flock -w 60 /tmp/gpu.lock -c 'nvidia-smi'",
])
def test_guard_does_not_warn_on_detached_or_nonblocking_flock(tmp_path, command):
    out = _bash(command, cwd=tmp_path)
    assert out is None or "blocking `flock`" not in json.dumps(out)


# ---------------------------------------------- bash guard: compose project

@pytest.mark.parametrize("command", [
    "docker compose -f docker/docker-compose.headless.yaml up -d",
    "cd work/LIBERO && docker compose up -d libero",
    "docker compose -f docker/compose.yaml down",
    "docker compose -f x.yaml run --rm -d --name rc-serve rc-serve",
    "docker-compose up -d",
    "docker compose -f docker/compose.yaml stop && echo done",
])
def test_guard_refuses_compose_lifecycle_without_a_project_name(tmp_path, command):
    out = _bash(command, cwd=tmp_path)
    decision = out["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    assert "--project-name" in decision["permissionDecisionReason"] or "-p <campaign" in decision["permissionDecisionReason"]
    assert "libero-headless" in decision["permissionDecisionReason"]


@pytest.mark.parametrize("command", [
    "docker compose -p rc-oft-libero -f docker/docker-compose.headless.yaml up -d",
    "docker compose --project-name rc-dp-serve -f docker/compose.yaml run --rm rc-dp-serve",
    "COMPOSE_PROJECT_NAME=rc-act-serve docker compose -f docker/compose.yaml up -d",
    "docker compose -f docker/compose.yaml config",
    "docker compose -f docker/compose.yaml ps",
    "docker compose -p rc-x -f docker/compose.yaml down",
])
def test_guard_allows_compose_with_a_project_name_or_read_only_verbs(tmp_path, command):
    out = _bash(command, cwd=tmp_path)
    assert out is None or "permissionDecision" not in json.dumps(out)


# ------------------------------------------- bash guard: prose is not a command

@pytest.mark.parametrize("command", [
    "cat >> docs/problems.md <<'EOF'\n## P8 -- `docker compose up` in my copy deleted a container\nEvidence: docker compose -f docker/x.yaml up -d\nEOF",
    "python3 - <<'PY'\ns = open('m.md').read() + 'never bare `docker compose up`; use flock and docker wait'\nopen('m.md','w').write(s)\nPY",
    "cat > scripts/lease.sh <<'SH'\nflock /tmp/gpu.lock -c 'docker wait rc-train'\nuntil [ -f DONE ]; do sleep 5; done\nSH\nchmod +x scripts/lease.sh",
])
def test_guard_ignores_commands_quoted_inside_heredocs(tmp_path, command):
    out = _bash(command, cwd=tmp_path)
    assert out is None, out
    assert not (tmp_path / ".nautilus").exists(), "a script being written is not a wait being started"


def test_guard_still_sees_the_command_after_a_heredoc(tmp_path):
    command = "cat > note.md <<'EOF'\nhello\nEOF\ndocker compose -f docker/x.yaml up -d"
    out = _bash(command, cwd=tmp_path)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_guard_does_not_register_a_hold_for_a_lock_probe(tmp_path):
    out = _bash("flock -n /tmp/gpu.lock -c true && echo FREE || echo HELD", cwd=tmp_path)
    assert out is None
    assert not (tmp_path / ".nautilus").exists(), "a non-blocking probe is not long work"


@pytest.mark.parametrize("command", [
    "pgrep -af flock | head; cat /tmp/gpu.lock.holder",
    "echo 'the lease is held by flock, see docker wait in gpu_lease.sh'",
    "grep -n 'docker wait' scripts/*.sh",
    "ps -p 123 -o cmd= | grep -c sbatch",
])
def test_guard_does_not_register_a_hold_for_a_mention_of_a_wait_command(tmp_path, command):
    out = _bash(command, cwd=tmp_path)
    assert out is None or "permissionDecision" not in json.dumps(out)
    assert not (tmp_path / ".nautilus").exists()


@pytest.mark.parametrize("command", [
    "LOCK_WAIT=600 setsid nohup flock /tmp/gpu.lock -c 'docker wait rc-train' > h.log 2>&1 &",
    "cd work && docker wait rc-train",
    "timeout 600 flock /tmp/gpu.lock -c true; echo got",
])
def test_guard_still_registers_a_real_wait_command(tmp_path, command):
    _bash(command, cwd=tmp_path)
    assert (tmp_path / ".nautilus" / "hold-turn").is_file(), command
