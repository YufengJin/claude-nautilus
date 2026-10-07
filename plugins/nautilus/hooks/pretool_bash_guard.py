#!/usr/bin/env python3
"""PreToolUse on Bash: refuse a short list of unrecoverable commands.

Two things about the previous version were wrong and are worth stating, because
both look like they work.

* It emitted its reason as JSON *and* exited 2. Exit 2 makes Claude Code ignore
  stdout and read stderr, so the reason was discarded on every block, whether or
  not `jq` was installed. The documented way to deny with a reason the model can
  act on is to exit 0 and return `permissionDecision: "deny"`.
* It built that JSON with `jq`, which is not installed in the eval images, so the
  fallback branch replaced the matched pattern with the words "jq unavailable".
  The model was told it had been blocked but not what to change.

It also warns about a *background* wait (a poll loop, `docker wait`, a blocking
`flock` ... with `run_in_background`): waiting is one foreground command that
blocks until the completion marker exists. It no longer registers turn holds:
until 2.5.0 it did, from keywords (`nohup`, `flock`, `sbatch`, ...) and from any
background command, into a `<cwd>/.nautilus/hold-turn` shared by every session in
that directory -- which held unrelated sessions and fired on read-only commands
that merely mentioned the words. Holds are now explicit (`hold.py add`) and
per-session; see `hold_state.py`.

This is a guard against accidents, not a sandbox. It exists on Claude Code and
OpenCode and nowhere else, so nothing may depend on it.

Exit status is always 0: allow silently, or allow with a warning, or return a
deny decision. It never fails closed and never fails silently.
"""

from __future__ import annotations

import json
import re
import sys

# Each entry is (compiled pattern, what was matched in plain words, what to do
# instead). The advice matters more than the refusal -- a block with no
# alternative just gets retried -- and the label is there because quoting the
# regex back at the model, as the previous version did, says nothing it can act
# on.
RULES: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"\brm\s+-[a-z]*r[a-z]*f?\s+/(\s|$|\*)"),
        "a recursive delete of the filesystem root",
        "Deleting from the filesystem root is never recoverable. Name the "
        "directory you actually mean.",
    ),
    (
        # `~`, `$HOME`, `${HOME}`, quoted or not, bare or with a trailing
        # `/` or `/*`. The old pattern was `~(\s|$|/\s*$)`, which let
        # `rm -rf ~/*` through -- the `/` had to be the END of the argument,
        # and a glob is not. `"$HOME"/*` was never matched at all. Both
        # expand to exactly what the rule exists to stop.
        #
        # A NAMED subdirectory still passes: `rm -rf ~/scratch` is not this
        # rule's business, and a guard that blocks ordinary cleanup gets
        # worked around, which costs more than it saves.
        re.compile(
            r"""\brm\s+-[a-z]*r[a-z]*f?\s+"""
            r"""["']?(?:~|\$\{?HOME\}?)["']?"""
            r"""(?:/["']?)?(?:\*)?\s*(?:$|[;&|])"""
        ),
        "a recursive delete of the home directory",
        "That removes the whole home directory, including the container caches "
        "a rebuild would otherwise reuse. Name the directory you actually mean.",
    ),
    (
        re.compile(r"\brm\s+-[a-z]*r[a-z]*f?\b[^\n]*(?:&&|\|\||;)[^\n]*\bgit\s+clone\b"),
        "a delete followed by a re-clone",
        "Wiping a checkout and re-cloning destroys the user's working tree, "
        "including anything not yet committed. A source-pin check has three "
        "outcomes: the pin matches, the pin differs, or the repo has no `.git` "
        "-- and in the last case the check is skipped with a warning. None of "
        "the three is a re-clone. Report the mismatch instead.\n\n"
        "If instead you are retrying a clone this session itself interrupted, "
        "that is not a pin check and there is a way through: look first "
        "(`ls <dir>`, `git -C <dir> log -1`) to prove nothing is being lost, "
        "then run the delete and the clone as two separate commands. This rule "
        "only refuses the two joined into one, precisely so the deletion is a "
        "decision you take after seeing what is there.",
    ),
    (
        re.compile(r":\s*\(\s*\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:"),
        "a fork bomb",
        "That spawns processes until the host stops responding, which takes "
        "every other container on the machine down with it.",
    ),
    (
        re.compile(r"\bmkfs\.[a-z0-9]+\s+/dev/"),
        "a filesystem format of a block device",
        "That formats a block device. Nothing in this workflow needs one.",
    ),
    (
        re.compile(r"\bdd\b[^\n]*\bof=/dev/(sd|nvme|vd)"),
        "a raw write to a disk device",
        "That writes raw bytes over a disk. Nothing in this workflow needs one.",
    ),
    (
        re.compile(r">\s*/dev/(sd|nvme|vd)[a-z0-9]"),
        "a redirect onto a disk device",
        "That redirects output onto a disk device. Redirect to a file instead.",
    ),
    (
        re.compile(r"\bdocker\s+system\s+prune\b[^\n]*--volumes\b"),
        "a host-wide docker prune including volumes",
        "That deletes every unused volume on the host, including other people's "
        "model caches and datasets. Remove the specific containers and images "
        "this session created, by name.",
    ),
    (
        re.compile(r"\bdocker\s+volume\s+prune\b[^\n]*(-f|--force)\b"),
        "a forced prune of every unused docker volume",
        "That deletes every unused volume on the host. Remove the specific "
        "volumes this session created, by name.",
    ),
    (
        # `/*` too. Its sibling rule for `rm` already reads `/(\s|$|\*)`;
        # this one stopped at `/(\s|$)`, so `chmod -R 777 /*` -- which the
        # shell expands to every top-level directory -- was allowed by the
        # guard that exists to stop exactly that.
        re.compile(r"\bchmod\s+-R\s+0?777\s+/(\s|$|\*)"),
        "a recursive world-writable chmod of the filesystem root",
        "That makes the whole filesystem world-writable. Scope it to the path "
        "that actually needs it.",
    ),
]

PREFIX = "nautilus safety hook: "

# A command whose whole purpose is to wait. Backgrounding one of these delegates
# the session's liveness to a task with its own lifetime -- the mechanism behind
# every "ended while training runs" campaign on record.
WAIT_SHAPED = re.compile(
    r"\buntil\s|\bwhile\s[^\n]*\bsleep\b|(?:^|[;&|(]\s*)sleep\s+\d|"
    r"\bdocker\s+wait\b|\bflock\b(?![^\n]*\s-n\b)|\btail\s+-[a-zA-Z]*[fF]\b|"
    r"\binotifywait\b|\bwait\s+(?:\$|\d|%)|\bsqueue\b|\bsacct\b"
)
# `docker compose` names its project after the compose file's parent directory unless told
# otherwise. Two checkouts of the same repo both have a `docker/` directory, so `up` from a
# copy finds the *other* checkout's containers (same project + service labels) and recreates
# or removes them -- measured: a campaign's `compose up` from its own LIBERO copy replaced
# the user's `libero-headless`. A lifecycle verb without an explicit project name is refused.
# Anchored at a command position (start of text or after a separator, optionally behind
# VAR=value assignments): prose that mentions the command is not the command.
COMPOSE_LIFECYCLE = re.compile(
    r"(?:^|[;&|(]\s*|\n\s*)(?:[A-Z_]+=\S+\s+)*docker(?:\s+compose|-compose)\b[^\n;&|]*?"
    r"\s(?:up|run|start|create|restart|down|rm|stop|kill)\b"
)
COMPOSE_PROJECT_GIVEN = re.compile(
    r"(?:^|\s)(?:-p|--project-name)(?:\s|=)\S|\bCOMPOSE_PROJECT_NAME=\S"
)
COMPOSE_ADVICE = (
    "Pass an explicit project name: `docker compose -p <campaign-prefix>-<repo> -f <file> "
    "<verb> ...` (or set COMPOSE_PROJECT_NAME). Without it compose names the project after "
    "the compose file's parent directory -- usually `docker` -- and two checkouts of the same "
    "repo share that name, so `up` recreates and `down`/`rm`/`stop` remove containers that "
    "belong to another checkout. Measured on a shared host: a campaign's `compose up` from "
    "its own copy of a benchmark tree replaced the user's `libero-headless` container. The "
    "project name is what keeps your containers yours."
)
# A blocking lease taken inside a tool call dies with the call's timeout and with the
# session, while the job it guards keeps running. Only warn: the command may be short.
BLOCKING_FLOCK = re.compile(r"\bflock\b(?![^\n]*\s-[nw]\b)")
DETACHED = re.compile(r"\bsetsid\b|\bnohup\b|\bdisown\b|\bsystemd-run\b|\btmux\b|\bscreen\b")
UNDETACHED_LEASE_ADVICE = (
    "this command takes a blocking `flock` inside the tool call. A tool call's process group "
    "is killed at the call's timeout and when the session ends, so the lease dies while the "
    "job it guards keeps running (measured: lock free, training at 6,979/60,000 steps, 7.4 GB "
    "still resident). For a lease that must outlast this call, start the holder detached "
    "(`setsid nohup flock <lock> -c 'docker wait <ctr>' > holder.log 2>&1 &`) and poll it "
    "in the foreground."
)
BACKGROUND_WAIT_ADVICE = (
    "A wait runs in the FOREGROUND (sft-campaign skill, step 4): a campaign that put its "
    "wait in a background task ended before its checkpoint was evaluated. If this turn "
    "needs the result, re-issue this command without run_in_background, as one command "
    "that blocks until the completion marker exists, with the longest timeout the host "
    "allows (600000 ms here). If the work runs for hours, do not wait at all: report the "
    "start evidence, log path and completion marker, and let a later session pick it up."
)


HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(?:.*?\n)*?\s*\2\s*(?=\n|$)", re.DOTALL)


def executable_text(command: str) -> str:
    """The command with heredoc bodies removed.

    A `cat > problems.md <<'EOF' ... EOF` that *describes* a compose command or a
    `flock` is documentation, not an action; matching it refused the write-up of the very
    incident the rule exists for.
    """
    return HEREDOC.sub("<<HEREDOC", command)


def emit(obj: dict) -> None:
    json.dump(obj, sys.stdout)
    sys.stdout.write("\n")


def read_command() -> tuple[str | None, str | None, dict]:
    """Return (command, warning, tool_input). The first two may be None."""
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        # Last resort so a payload shape change degrades to *some* checking
        # rather than none. If even this fails we say so out loud.
        match = re.search(r'"command"\s*:\s*"((?:[^"\\]|\\.)*)"', raw)
        if match:
            try:
                return json.loads(f'"{match.group(1)}"'), (
                    PREFIX + "the hook payload was not valid JSON; the command "
                    "was recovered by pattern match and checked anyway."
                ), {}
            except ValueError:
                pass
        return None, PREFIX + (
            "the hook payload could not be read, so this command ran unchecked."
        ), {}

    if not isinstance(payload, dict):
        return None, PREFIX + "the hook payload was not an object; command ran unchecked.", {}

    tool_input = payload.get("tool_input")
    if not isinstance(tool_input, dict):
        # Not a Bash-shaped call. The matcher should have prevented this; there
        # is nothing to check and nothing to warn about.
        return None, None, {}
    command = tool_input.get("command")
    if not isinstance(command, str):
        return None, None, {}
    return command, None, tool_input


def deny(reason: str) -> None:
    emit(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            },
            # Legacy spelling of the same decision, for hosts that read it.
            "decision": "block",
            "reason": reason,
        }
    )


def main() -> int:
    command, warning, tool_input = read_command()

    if command is None:
        if warning:
            emit({"systemMessage": warning})
        return 0

    exe = executable_text(command)

    for pattern, label, advice in RULES:
        if pattern.search(command):
            deny(
                f"{PREFIX}refused this command; it contains {label}.\n\n{advice}\n\n"
                "If this really is what you want, run it from a shell outside the "
                "agent, where you can see what it is about to remove."
            )
            return 0

    if COMPOSE_LIFECYCLE.search(exe) and not COMPOSE_PROJECT_GIVEN.search(exe):
        deny(f"{PREFIX}refused a `docker compose` lifecycle command with no project name.\n\n{COMPOSE_ADVICE}")
        return 0

    messages = []
    if tool_input.get("run_in_background") and WAIT_SHAPED.search(exe):
        # Only a warning: the host's own guidance uses `run_in_background` + an `until` loop
        # for one-shot completion notices, and the user's global rule allows background waits.
        messages.append(f"{PREFIX}this is a wait running in the background.\n\n{BACKGROUND_WAIT_ADVICE}")
    if BLOCKING_FLOCK.search(exe) and not DETACHED.search(exe):
        messages.append(PREFIX + UNDETACHED_LEASE_ADVICE)
    if warning:
        messages.append(warning)
    if messages:
        emit({"systemMessage": " ".join(messages)})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
