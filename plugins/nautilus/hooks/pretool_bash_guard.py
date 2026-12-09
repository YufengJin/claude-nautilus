#!/usr/bin/env python3
"""PreToolUse on Bash: refuse a short list of unrecoverable commands.

A refusal exits 0 with `permissionDecision: "deny"` and a reason the model can act
on (exit 2 would make the host discard stdout and with it the reason). It also warns
about a *background* wait (a poll loop, `docker wait`, a blocking `flock` ... with
`run_in_background`): waiting is one foreground command that blocks until the
completion marker exists. It registers no turn holds; those are explicit
(`hold.py add`), see `hold_state.py`.

This is a guard against accidents, not a sandbox. It exists on Claude Code and
OpenCode and nowhere else, so nothing may depend on it.

Exit status is always 0: allow silently, or allow with a warning, or return a
deny decision. It never fails closed and never fails silently. A warning goes to the
user (`systemMessage`) and to the model (`additionalContext`): the advice is for the
model to act on.
"""

from __future__ import annotations

import json
import re
import sys

# Each entry is (compiled pattern, what was matched in plain words, what to do
# instead). The advice matters more than the refusal -- a block with no
# alternative just gets retried -- and a regex quoted back says nothing the model
# can act on.
RULES: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"\brm\s+-[a-z]*r[a-z]*f?\s+/(\s|$|\*)"),
        "a recursive delete of the filesystem root",
        "Deleting from the filesystem root is never recoverable. Name the "
        "directory you actually mean.",
    ),
    (
        # `~`, `$HOME`, `${HOME}`, quoted or not, bare or with a trailing
        # `/` or `/*` (a glob expands to exactly what the rule exists to stop).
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
        # Every prune, not only the ones that name volumes: none can tell whose
        # resources it removes, and `docker system prune -f` deletes every stopped
        # container with whatever was written inside it. A backslash-newline
        # continues the command; a bare newline, `;`, `&` or `|` ends it. The gaps
        # are bounded because an unbounded pair is quadratic per match start, and
        # a hook that times out on a long command checks nothing.
        re.compile(
            r"\bdocker(?:[^\n;&|\\]|\\\n){0,120}?\s(?:system|container|image|volume|network|builder|buildx)"
            r"(?:\s|\\\n)(?:[^\n;&|\\]|\\\n){0,120}?(?<=\s)prune\b"
        ),
        "a docker prune",
        "A prune deletes unused resources across the whole host: other people's "
        "stopped containers, images, volumes and build cache. Remove only what "
        "this session created, one by one, by name. If the disk is full, stop and "
        "report it.",
    ),
    (
        # `/*` too: the shell expands it to every top-level directory.
        re.compile(r"\bchmod\s+-R\s+0?777\s+/(\s|$|\*)"),
        "a recursive world-writable chmod of the filesystem root",
        "That makes the whole filesystem world-writable. Scope it to the path "
        "that actually needs it.",
    ),
]

PREFIX = "nautilus safety hook: "

# `flock` where a program name stands, with or without its directory: at the start, after
# a separator, `{`, `!` or a shell keyword, or first in an `sh -c '...'` script; optionally
# behind assignments and launchers with their options (`sudo -u bob`, `nice -n 10`,
# `timeout -k 5 600`, `env A=1`, `ssh host`). Not as a word inside another program's
# arguments.
LAUNCH_ARG = r"""(?:-\S+(?:\s+[^\s'"\d=-][^\s=]*)?|\d\S*|\w+=\S*)"""
LAUNCHER = (
    r"(?:(?:sudo|exec|nohup|setsid|timeout|nice|time|env|stdbuf|command)(?:\s+" + LAUNCH_ARG + r")*"
    r"|ssh(?:\s+" + LAUNCH_ARG + r""")*\s+[^\s'"-]\S*)\s+"""
)
FLOCK = (
    r"""(?:^|[;&|({!]\s*|\n\s*|\b(?:if|then|do|else|elif|while|until)\s+|-\w*c\s+['"])"""
    r"(?:[A-Za-z_]\w*=\S+\s+)*(?:" + LAUNCHER + r")*(?:\S*/)?flock(?![\w.-])"
)

# A command whose whole purpose is to wait. Backgrounding one of these delegates
# the session's liveness to a task with its own lifetime, so the session can end
# while training runs.
WAIT_SHAPED = re.compile(
    r"\buntil\s|\bwhile\s[^\n]*\bsleep\b|(?:^|[;&|(]\s*)sleep\s+\d|"
    r"\bdocker\s+wait\b|" + FLOCK + r"(?![^\n]*\s-n\b)|\btail\s+-[a-zA-Z]*[fF]\b|"
    r"\binotifywait\b|\bwait\s+(?:\$|\d|%)|\bsqueue\b|\bsacct\b"
)
# `docker compose` names its project after the compose file's parent directory unless told
# otherwise. Two checkouts of the same repo both have a `docker/` directory, so `up` from a
# copy finds the *other* checkout's containers (same project + service labels) and recreates
# or removes them. A lifecycle verb without an explicit project name is refused.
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
    "belong to another checkout. The project name is what keeps your containers yours."
)
# A blocking lease taken inside a tool call dies with the call's timeout and with the
# session, while the job it guards keeps running. Only warn: the command may be short.
BLOCKING_FLOCK = re.compile(FLOCK + r"(?![^\n]*\s-[nw]\b)")
DETACHED = re.compile(r"\bsetsid\b|\bnohup\b|\bdisown\b|\bsystemd-run\b|\btmux\b|\bscreen\b")
UNDETACHED_LEASE_ADVICE = (
    "this command takes a blocking `flock` inside the tool call. A tool call's process group "
    "is killed at the call's timeout and when the session ends, so the lease dies while the "
    "job it guards keeps running. For a lease that must outlast this call, start the holder detached "
    "(`setsid nohup flock <lock> -c 'docker wait <ctr>' > holder.log 2>&1 &`) and poll it "
    "in the foreground."
)
BACKGROUND_WAIT_ADVICE = (
    "A wait runs in the FOREGROUND (sft-campaign skill, step 4). If this turn "
    "needs the result, re-issue this command without run_in_background, as one command "
    "that blocks until the completion marker exists, with the longest timeout the host "
    "allows (600000 ms here). If the work runs for hours, do not wait at all: report the "
    "start evidence, log path and completion marker, and let a later session pick it up."
)


HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(?:.*?\n)*?\s*\2\s*(?=\n|$)", re.DOTALL)


def executable_text(command: str) -> str:
    """The command with heredoc bodies removed: a heredoc that *describes* a compose
    command or a `flock` is documentation, not an action."""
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
        text = " ".join(messages)
        emit({"systemMessage": text,
              "hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text}})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
