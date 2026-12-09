"""Tests for the lifecycle hooks (turn holds are in test_hold_turn.py).

A hook fails where nobody is looking: it is handed JSON on stdin by the host,
its stdout is consumed by the host, and its exit status is swallowed. So the
properties asserted here are mostly *negative*: never exit non-zero, never print
something that is not JSON, never degrade without saying so out loud.

Hooks run on Claude Code and OpenCode only. Nothing in the plugin may depend on
them, which is why these tests assert behaviour and not effect.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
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
    helpers = {"hold.py", "hold_state.py"}  # a CLI and a module, not hook entry points
    on_disk = {p.name for p in HOOKS.glob("*.py")} - helpers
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

def guard(command: str, *, background: bool = False):
    tool_input = {"command": command}
    if background:
        tool_input["run_in_background"] = True
    return run("pretool_bash_guard.py",
               {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": tool_input})


# Both directions, with the shell's own spellings: a guard that only ever sees the
# case it blocks is indistinguishable from one that blocks everything, and one that
# blocks ordinary cleanup gets worked around.


@pytest.mark.parametrize("command", [
    "rm -rf /",
    "sudo rm -rf /*",
    "rm -rf ~",
    "rm -rf ~/",
    "rm -rf ~/*",
    'rm -rf "$HOME"/*',
    "rm -rf $HOME",
    "rm -rf ${HOME}/*",
    "cd /app && rm -rf /app/LIBERO && git clone https://github.com/x/LIBERO",
    "rm -rf /app/LIBERO; git clone https://github.com/x/LIBERO /app/LIBERO",
    ":(){ :|:& };:",
    "mkfs.ext4 /dev/sdb1",
    "dd if=/dev/zero of=/dev/sda bs=1M",
    "echo hi > /dev/sdb",
    "docker system prune -a --volumes -f",
    "docker volume prune -f",
    "docker system prune -f",
    "docker builder prune -af",
    "docker image prune",
    "docker container prune -f --filter until=24h",
    "sudo docker network prune -f",
    "docker --context default system prune -f",
    "docker -H unix:///run/docker.sock image prune -a",
    "docker buildx --builder default prune -f",
    "docker buildx prune",
    "docker system \\\n  prune -f",
    "df -h; yes | docker system prune",
    "bash -c 'docker builder prune -f'",
    "chmod -R 777 /",
    "chmod -R 777 /*",
    "chmod -R 0777 /*",
])
def test_guard_denies_with_a_reason(command):
    out = guard(command)
    decision = out["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    # The reason is the point: a block with no explanation just gets retried.
    assert len(decision["permissionDecisionReason"]) > 60
    assert out["decision"] == "block"


@pytest.mark.parametrize("command", [
    "docker compose -p rc-x -f docker/docker-compose.headless.yaml up -d",
    "rm -rf ./build",
    "rm -rf /app/.venv",
    "rm -rf ~/scratch",
    "rm -rf $HOME/.cache/tmp",
    "chmod -R 777 /app/data",
    "chmod -R 755 /",
    "git clone https://github.com/x/y /tmp/y",
    "rm -rf /tmp/scratch && echo done",
    "git clone https://github.com/x/y && rm -rf y/.git",
    "pytest -q plugins/nautilus/tests",
    "docker system df",
    "docker rmi rc-x:latest",
    "docker rm rc-x && git remote prune origin",
    "docker image ls; git prune",
    "docker builder ls\ngit worktree prune",
])
def test_guard_stays_out_of_the_way(command):
    assert guard(command) is None


def test_guard_answers_a_long_command_well_inside_its_timeout():
    """hooks.json allows 10 s; past that the host runs the command unchecked."""
    start = time.monotonic()
    out = guard("docker image " * 4000 + "\ndocker system prune -f")
    assert out["decision"] == "block"
    assert time.monotonic() - start < 5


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


# Over the soft limit and under the hard one, so only the command decides.
MEDIUM = "\n".join(f"line {i}" for i in range(500))

READS = [
    "cat setup.py docker/docker-compose.headless.yaml",
    "P=/plugin/skills/package-benchmark; cat $P/assets/run_eval.py.template",
    "cd /x && git status --short; ls docker; cat README.md setup.py # it's the docs",
    "for f in train.py setup.py; do sed -n 1,400p $f; done",
    "cat assets/{Dockerfile,docker-compose.x11.yaml,entrypoint.sh}.template",
    "grep -rn 'pip install\\|make' docs | head -400",
    'grep -nE "(pytest|make|ninja)" notes.md',
    "git diff setup.py",
    "python3 tools/show.py run_eval.py",
    "python3 -c 'print(open(\"setup.py\").read())'",
    "timeout 20 sed -n 1,400p scripts/run_eval.py",
    "docker exec -w /ws some-ctr cat scripts/run_eval.py",
    "docker exec ctr bash -lc 'cd /ws && cat setup.py'",
    "docker logs train.py",
    "cat > notes.md <<'EOF'\npip install x\nmake\nEOF\ncat notes.md",
    'F=setup.py; MSG="make it"; cat "$F"; echo "$(cat ${F})"',
    "git commit -m \"$(cat <<'EOF'\nfix\n\nmake check passes\nEOF\n)\" && git show setup.py",
]


@pytest.mark.parametrize("command", READS)
def test_fold_ignores_a_noisy_name_that_is_only_an_argument(tmp_path, command):
    assert fold(command, MEDIUM, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)}) is None


@pytest.mark.parametrize("command", [
    "docker build -t x .",
    "docker compose -p rc-x -f docker/docker-compose.headless.yaml up -d 2>&1 | tail -400",
    "cd /x && DOCKER_BUILDKIT=1 docker build .",
    "cat notes.md; pytest -q",
    "uv run --locked python -m pytest -q",
    "python3 -m pip install -e .",
    "/opt/venv/bin/python -u scripts/run_eval.py --episodes 1",
    "python setup.py install",
    "bash scripts/run_train.sh",
    "timeout 600 make -j8 > /dev/stderr",
    "sudo apt-get install ffmpeg",
    "if ! make; then echo failed; fi",
    "out=$(pip install x 2>&1); echo \"$out\"",
    "torchrun --nproc_per_node 2 train.py",
    "docker exec -it -w /ws some-ctr pytest tests",
    "docker run --rm --gpus all -v $PWD:/ws img:latest python train.py",
    "docker exec some-ctr bash -lc 'cd /ws && pip install -e .'",
    "docker exec some-ctr bash -lc 'cat setup.py; pip install -e .'",
    "docker exec -i some-ctr bash <<'EOF'\ncd /ws\npip install -e .\nEOF",
    "nohup setsid python train.py \\\n  --steps 10",
    "# don't stop here\ngit clone https://github.com/x/y",
    'COMPOSE="docker compose -p rc-x -f docker/y.yaml"\n$COMPOSE up -d --build',
    'export PY=/opt/venv/bin/python; "${PY}" -m pytest -q',
    'OUT="$(make check 2>&1)"; echo "$OUT"',
])
def test_fold_still_folds_every_way_of_running_a_noisy_program(tmp_path, command):
    out = fold(command, MEDIUM, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    assert "500 lines" in out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]
    assert [p.read_text() for p in (tmp_path / "tool-output").iterdir()] == [MEDIUM]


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


HOST_CAP = 30_000  # what the host passes in `stdout` once it has kept the output itself


def host_capped(tmp_path, whole: str, *, keep: bool = True):
    """A tool_response shaped like the host's for an output past its cap: `stdout`
    cut at the cap, the whole text in `persistedOutputPath`."""
    kept = tmp_path / "tool-results" / "b5wy0ymcj.txt"
    if keep:
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(whole)
    return kept, {"stdout": whole[:HOST_CAP], "stderr": "", "interrupted": False,
                  "isImage": False, "noOutputExpected": False,
                  "persistedOutputPath": str(kept), "persistedOutputSize": len(whole)}


SEQ = "\n".join(str(i) for i in range(1, 60001)) + "\n"


def test_fold_of_a_host_capped_output_shows_the_real_tail_and_a_whole_file(tmp_path):
    kept, response = host_capped(tmp_path, SEQ)
    out = fold("seq 1 60000", "", response=response, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    updated = out["hookSpecificOutput"]["updatedToolOutput"]
    assert set(updated) == set(response)
    folded = updated["stdout"]
    tail = folded.split("=== last 60 lines ===\n")[1].split("\n===")[0].split()
    assert tail == [str(i) for i in range(59941, 60001)]
    named = [ln.split("Full output kept at ")[1].split(" ")[0]
             for ln in folded.splitlines() if "Full output kept at" in ln]
    assert named and all(os.path.getsize(p) == len(SEQ) for p in named)


def test_fold_never_calls_a_host_capped_prefix_the_full_output(tmp_path):
    _, response = host_capped(tmp_path, SEQ, keep=False)
    out = fold("seq 1 60000", "", response=response, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    folded = out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]
    assert "Full output kept at" not in folded
    assert response["persistedOutputPath"] in folded


def test_fold_thresholds_apply_to_the_whole_output_not_the_capped_part(tmp_path):
    wide = "\n".join(f"{i:04d} " + "x" * 400 for i in range(100))  # ~40 KB, 100 lines
    _, response = host_capped(tmp_path, wide)
    out = fold("docker build .", "", response=response, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    assert out is not None and "100 lines" in out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]


PREVIEW = 2048  # once the host keeps an output, the model sees this much of the replacement


def test_fold_of_a_host_kept_output_fits_what_the_host_shows(tmp_path):
    """Long lines: the head alone would fill the preview."""
    lines = [f"{i:05d} compiling " + "x" * 200 for i in range(3000)]
    lines[1500] = "ImportError: libEGL.so.1: cannot open shared object file"
    lines[-1] = "LAST LINE exit 3"
    kept, response = host_capped(tmp_path, "\n".join(lines))
    out = fold("docker build .", "", response=response, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    folded = out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]
    assert len(folded) <= PREVIEW, len(folded)
    for needed in (str(kept), "3000 lines", "libEGL.so.1", "LAST LINE exit 3"):
        assert needed in folded, needed


def test_fold_does_not_read_a_huge_kept_file_whole(tmp_path):
    """A kept file past the read limit is not loaded; the fold says what it shows instead."""
    kept, response = host_capped(tmp_path, "", keep=False)
    kept.parent.mkdir(parents=True, exist_ok=True)
    with open(kept, "wb") as f:
        f.truncate(256 << 20)  # sparse: no disk, but 256 MiB to a reader
    response.update(stdout=BIG, persistedOutputSize=256 << 20)
    out = fold("docker build .", "", response=response, env={"CLAUDE_PLUGIN_DATA": str(tmp_path)})
    folded = out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]
    assert "Full output kept at" not in folded
    assert str(kept) in folded and "not the command's last lines" in folded
    assert "#1999 building layer 1999" in folded


def test_fold_warns_rather_than_silently_passing_a_bad_payload():
    out = run("posttool_fold_output.py", None, raw="{not json")
    assert "unfolded" in out["systemMessage"]


def test_a_missing_tool_response_key_is_announced():
    """Absent means the payload is not the shape this hook expects."""
    out = run("posttool_fold_output.py", {"tool_name": "Bash"})
    assert "tool_response" in out["systemMessage"]


def test_an_explicit_null_tool_response_stays_quiet():
    """Present-and-null means the tool produced nothing, which is ordinary; a hook
    that talks constantly is one whose messages stop being read."""
    assert run("posttool_fold_output.py", {"tool_name": "Bash", "tool_response": None}) is None


# ------------------------------------------------- bash guard: background waits

@pytest.mark.parametrize("command", [
    "until [ -d ckpt/000060 ]; do sleep 30; done; echo done",
    "while ! grep -q '=== end' train.log; do sleep 300; done",
    "sleep 600; nvidia-smi",
    "docker wait rc-dp-train",
    "flock /tmp/gpu.lock -c 'docker run --rm train:local python train.py'",
    "tail -F logs/train.log | grep --line-buffered loss",
    "inotifywait -m ckpt/",
])
def test_guard_warns_on_a_background_wait(command):
    # A warning, not a refusal: the host's own guidance backgrounds `until` loops for
    # one-shot completion notices.
    out = guard(command, background=True)
    assert "hookSpecificOutput" not in out or out["hookSpecificOutput"].get("permissionDecision") != "deny"
    assert "background" in out["systemMessage"]


@pytest.mark.parametrize("command", [
    "until [ -d ckpt/000060 ]; do sleep 30; done; echo done",
    "docker wait rc-dp-train",
    "flock -n /tmp/gpu.lock -c true && echo free",
])
def test_guard_allows_the_same_wait_in_the_foreground(command):
    out = guard(command)
    assert out is None or "permissionDecision" not in json.dumps(out)


@pytest.mark.parametrize("command", [
    "ls -la ckpt/",
    "docker ps --format '{{.Names}}'",
    "python3 scripts/measure_dataset.py",
    "docker run --rm busybox chown -R 1001:1001 /w",
    "docker run -d --name rc-tools --gpus all bench:local tail -f /dev/null",
    "docker compose -p rc-x -f docker/compose.yaml up -d rc-serve",
    "sed -i 's/ flock util-linux//' docker/Dockerfile",
    "grep -rn flock scripts/ docs/",
    "sudo sed -i 's/ flock util-linux//' docker/Dockerfile",
    "sudo apt-get install -y util-linux flock",
    "cat /etc/flock.conf",
])
def test_guard_is_silent_on_ordinary_commands(command):
    assert guard(command) is None


@pytest.mark.parametrize("command", [
    "flock /tmp/gpu.lock -c 'docker wait rc-train'",
    "cd /ws && flock /tmp/gpu.lock -c 'docker wait rc-train'",
    "bash -c 'flock /tmp/gpu.lock docker wait rc-train'",
    "/usr/bin/flock /tmp/gpu.lock docker wait rc-train",
    "{ flock 9; docker wait rc-train; } 9>/tmp/gpu.lock",
    "if flock /tmp/gpu.lock true; then docker wait rc-train; fi",
    "bash -lc 'flock /tmp/gpu.lock docker wait rc-train'",
    "sudo -u bob flock /tmp/gpu.lock docker wait rc-train",
    "env A=1 flock /tmp/gpu.lock docker wait rc-train",
    "nice flock /tmp/gpu.lock docker wait rc-train",
    "nice -n 10 flock /tmp/gpu.lock docker wait rc-train",
    "timeout -k 5 600 flock /tmp/gpu.lock docker wait rc-train",
    "time flock /tmp/gpu.lock docker wait rc-train",
    "ssh host flock /tmp/gpu.lock docker wait rc-train",
])
def test_guard_warns_on_an_undetached_blocking_flock(command):
    out = guard(command)
    assert "permissionDecision" not in json.dumps(out), "a warning, never a refusal"
    assert "setsid nohup" in out["systemMessage"] and "timeout" in out["systemMessage"]


@pytest.mark.parametrize("command, background", [
    ("flock /tmp/gpu.lock docker wait rc-train", False),
    ("until [ -f DONE ]; do sleep 30; done", True),
])
def test_guard_warning_reaches_the_model(command, background):
    """A warning is advice for the model, so it must be in the model's context,
    not only in the user-facing `systemMessage`."""
    out = guard(command, background=background)
    hso = out["hookSpecificOutput"]
    assert hso["hookEventName"] == "PreToolUse" and "permissionDecision" not in hso
    assert hso["additionalContext"] == out["systemMessage"]


@pytest.mark.parametrize("command, background", [
    ("docker compose -f docker/compose.yaml up -d", False),
    ("flock /tmp/gpu.lock -c 'docker wait rc-train'", False),
    ("until [ -f DONE ]; do sleep 30; done", True),
])
def test_guard_messages_state_the_rule_without_history(command, background):
    """Refusals and warnings give the rule and the permitted form, not past runs."""
    text = json.dumps(guard(command, background=background))
    assert not re.search(r"(?i)measured|a campaign (?:that|'s)|libero-headless|\d,\d{3}/", text), text


@pytest.mark.parametrize("command", [
    "setsid nohup flock /tmp/gpu.lock -c 'docker wait rc-train' > holder.log 2>&1 &",
    "flock -n /tmp/gpu.lock -c true && echo free",
    "flock -w 60 /tmp/gpu.lock -c 'nvidia-smi'",
])
def test_guard_does_not_warn_on_detached_or_nonblocking_flock(command):
    out = guard(command)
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
def test_guard_refuses_compose_lifecycle_without_a_project_name(command):
    out = guard(command)
    decision = out["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    assert "--project-name" in decision["permissionDecisionReason"] or "-p <campaign" in decision["permissionDecisionReason"]


@pytest.mark.parametrize("command", [
    "docker compose -p rc-oft-libero -f docker/docker-compose.headless.yaml up -d",
    "docker compose --project-name rc-dp-serve -f docker/compose.yaml run --rm rc-dp-serve",
    "COMPOSE_PROJECT_NAME=rc-act-serve docker compose -f docker/compose.yaml up -d",
    "docker compose -f docker/compose.yaml config",
    "docker compose -f docker/compose.yaml ps",
    "docker compose -p rc-x -f docker/compose.yaml down",
])
def test_guard_allows_compose_with_a_project_name_or_read_only_verbs(command):
    out = guard(command)
    assert out is None or "permissionDecision" not in json.dumps(out)


# ------------------------------------------- bash guard: prose is not a command

@pytest.mark.parametrize("command", [
    "cat >> docs/problems.md <<'EOF'\n## P8 -- `docker compose up` in my copy deleted a container\nEvidence: docker compose -f docker/x.yaml up -d\nEOF",
    "python3 - <<'PY'\ns = open('m.md').read() + 'never bare `docker compose up`; use flock and docker wait'\nopen('m.md','w').write(s)\nPY",
    "cat > scripts/lease.sh <<'SH'\nflock /tmp/gpu.lock -c 'docker wait rc-train'\nuntil [ -f DONE ]; do sleep 5; done\nSH\nchmod +x scripts/lease.sh",
])
def test_guard_ignores_commands_quoted_inside_heredocs(command):
    out = guard(command)
    assert out is None, out


def test_guard_still_sees_the_command_after_a_heredoc():
    command = "cat > note.md <<'EOF'\nhello\nEOF\ndocker compose -f docker/x.yaml up -d"
    out = guard(command)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


# --- lib/ci/check_frontmatter.py: a CI gate that cannot fail is worse than none

def _check_frontmatter_mod():
    spec = importlib.util.spec_from_file_location(
        "_cf", Path(__file__).resolve().parents[1] / "lib" / "ci" / "check_frontmatter.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_unterminated_frontmatter_fails_even_when_it_parses(tmp_path):
    """`---` with no closing delimiter, and valid YAML after it (PyYAML accepts it)."""
    m = _check_frontmatter_mod()
    f = tmp_path / "bad.md"
    f.write_text("---\ntitle: foo\nlayout: bar\n")
    status, detail = m.check_file(f)
    assert status == "fail", (status, detail)
    assert "never closes" in (detail or "")


def test_well_formed_frontmatter_still_passes(tmp_path):
    """The other direction: the refusal must not fire on a good file."""
    m = _check_frontmatter_mod()
    f = tmp_path / "good.md"
    f.write_text("---\nname: x\ndescription: y\n---\n\nbody\n")
    assert m.check_file(f)[0] == "ok"


def test_a_file_with_no_frontmatter_is_not_a_failure(tmp_path):
    m = _check_frontmatter_mod()
    f = tmp_path / "plain.md"
    f.write_text("# just a heading\n")
    assert m.check_file(f)[0] == "none"
