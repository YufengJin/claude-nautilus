#!/usr/bin/env python3
"""Build the cross-eval result file from a run log, and only from a run log.

There is deliberately no ``--success-rate`` flag. The only way a number reaches
the result file is for the benchmark to have printed it, because a caller that
can pass a rate can pass a rate nobody measured. Every extracted value is stored
alongside the verbatim log line it came from, so the receipt is auditable
without re-reading the log.

Exit codes:
    0  result written
    2  the run log is missing, empty, or unreadable, or the arguments are invalid
    3  a pass was claimed but the log carries no readable success-rate line
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

SCHEMA = "nautilus.cross-eval.result/1"

# Every pattern is matched within one line, with terminal control codes removed.
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")

# A label stands on its own: `target_success_rate`, `train/success_rate` and
# "Current task success rate" name other metrics. The only word that may come
# right before it is a logger's level or time.
LEAD = (r"(?:^|[^\w\s./-]"
        r"|(?:[./-]|\bINFO|\b\d\d:\d\d:\d\d(?:[.,]\d+)?)(?=\s))\s*")

# Once a line has one label, the same label also counts after another field's value.
AGAIN = rf"(?:{LEAD}|[:=]\s*\S+\s+)"

NUMBER = r"[0-9]*\.?[0-9]+"

NAME = r"[A-Za-z_][\w./-]*"

# What may follow a value without changing it: closing punctuation, or another
# `name=value` field, whose name may hold spaces only after a separator. After
# anything else the value is refused.
TAIL = (r"(?=(?:\s+done)?[\s\"')}\].|*#=-]*$"
        rf"|(?:\s*[,;|]\s*{NAME}(?:\s+{NAME})*\s*|\s+{NAME})[:=])")

# Tried in order. The first label found decides. Every occurrence of it, several on
# one line included, must be readable and state the same value, or there is none.
RATE_LABELS: tuple[tuple[str, str], ...] = (
    (r"(?:Total|Overall)\s+success\s+rate\s*[:=]", "total_or_overall"),
    (r"(?:(?:[Tt]otal|[Oo]verall|[Ff]inal|[Aa]verage|[Mm]ean)[_ ])?success[_ ]rate\s*[:=]",
     "success_rate"),
)

# A rate may be restated in brackets, as `0.76 (76.0%)` or `40% (4/10)`.
RATE_VALUE = re.compile(
    rf"\s*({NUMBER})\s*(%?)(?:\s*\(\s*({NUMBER})\s*(?:%|/\s*([0-9]*[1-9][0-9]*))\s*\))?{TAIL}")

EPISODE_COUNT_LABELS: tuple[str, ...] = (
    r"Total\s+episodes\s*[:=]",
    r"(?:(?:total|[Nn]umber of|[Nn]um) )?episodes\s*[:=]",
)

EPISODE_COUNT_VALUE = re.compile(rf"\s*([0-9]+){TAIL}")

# Per-episode lines. The first pattern that matches at least one line wins.
EPISODE_PATTERNS: tuple[str, ...] = (
    rf"^\s*ep\s+(?P<index>\d+)\s*/\s*\d+\s*:\s*return\s*=\s*(?P<ret>[-+]?{NUMBER}(?:e[-+]?\d+)?)\s+"
    r"success\s*=\s*(?P<success>True|False)(?![\w/|])",
    r"^\s*episode\s+(?P<index>\d+)(?:/\d+)?(?![.,-]?\w)"
    rf"(?:\s+|.*?(?:{LEAD}|=\S+\s+))success\s*[:=]\s*(?P<success>(?:True|False)(?![\w/|])|[01]{TAIL})",
)

# A return printed elsewhere on an episode line, as `return=1.000`.
RETURN = re.compile(rf"(?<![\w./-])return\s*[:=]\s*([-+]?{NUMBER}(?:e[-+]?\d+)?)(?![\w.])", re.IGNORECASE)

TRUTHY = {"true", "1"}


# At these stages no client has run, so nothing in the log is the benchmark's.
BEFORE_CLIENT = {"locate", "prepare", "server_start", "handshake"}


def scaled(printed: str, scale: int) -> tuple[Decimal, Decimal]:
    """The printed number over ``scale``, and the most its rounding can have moved it."""
    value = Decimal(printed)
    return value / scale, Decimal(5).scaleb(value.as_tuple().exponent - 1) / scale


def read_rate(text: str) -> float | None:
    m = RATE_VALUE.match(text)
    if not m:
        return None
    printed, percent, restated, out_of = m.groups()
    bare = not percent and Decimal(printed) > 1
    if bare and not restated:
        return None
    value, slack = scaled(printed, 100 if percent or bare else 1)
    if restated:
        # Only rounding, at most a point, may separate the two. A bare whole number
        # above 1 may be a count, so it has to match exactly.
        if out_of:
            other = Decimal(restated) / int(out_of)
        else:
            other, more = scaled(restated, 100)
            slack += more
        if abs(other - value) > (0 if bare and "." not in printed else min(slack, Decimal("0.01"))):
            return None
    return float(value) if value <= 1 else None


def read_count(text: str) -> int | None:
    m = EPISODE_COUNT_VALUE.match(text)
    return int(m.group(1)) if m else None


def extract(lines: list[str], label: str, read, what: str) -> tuple | None:
    """Return (value, its first line verbatim, notes), or None when no line carries ``label``."""
    first = None
    for line in lines:
        plain, line = ANSI.sub("", line), line.strip()
        m = re.search(LEAD + label, plain)
        while m:
            value = read(plain[m.end():])
            if value is None:
                return None, None, [f"refused, not an unambiguous {what}: {line}"]
            if first is None:
                first = value, line, []
            elif value != first[0]:
                return None, None, [f"refused, different values for the {what}: {first[1]} | {line}"]
            m = re.compile(AGAIN + label).search(plain, m.end() - 1)  # from the label's own `:` or `=`
    return first


def extract_rate(lines: list[str]) -> tuple[float | None, str | None, str | None, list[str]]:
    """Return (rate in 0..1, source line, pattern id, notes)."""
    for label, ident in RATE_LABELS:
        found = extract(lines, label, read_rate, "success rate in 0..1")
        if found:
            value, line, notes = found
            return value, line, ident if line else None, notes
    return None, None, None, []


def extract_total(lines: list[str]) -> tuple[int | None, str | None, list[str]]:
    """Return (episode count, source line, notes)."""
    for label in EPISODE_COUNT_LABELS:
        found = extract(lines, label, read_count, "episode count")
        if found:
            return found
    return None, None, []


def extract_episodes(lines: list[str]) -> list[dict]:
    for pattern in EPISODE_PATTERNS:
        rx = re.compile(pattern, re.IGNORECASE)
        found = []
        for line in lines:
            m = rx.search(ANSI.sub("", line))
            if not m:
                continue
            entry: dict = {
                "index": int(m.group("index")),
                "success": m.group("success").lower() in TRUTHY,
            }
            ret = m.groupdict().get("ret") or next(iter(RETURN.findall(ANSI.sub("", line))), None)
            if ret is not None:
                entry["return"] = float(ret)
            found.append(entry)
        if found:
            return found
    return []


def build(args: argparse.Namespace) -> tuple[dict, int]:
    log_path = Path(args.run_log)
    if not log_path.is_file():
        print(f"error: run log {log_path} does not exist", file=sys.stderr)
        return {}, 2
    try:
        text = log_path.read_text(errors="replace")
    except OSError as exc:
        print(f"error: cannot read {log_path}: {exc}", file=sys.stderr)
        return {}, 2
    if not text.strip():
        print(f"error: run log {log_path} is empty", file=sys.stderr)
        return {}, 2

    no_output = (args.no_client_output or args.status == "blocked"
                 or args.failure_stage in BEFORE_CLIENT)
    lines = [] if no_output else text.split("\n")
    rate, rate_line, rate_pattern, notes = extract_rate(lines)
    episodes = extract_episodes(lines)
    total, total_line, total_notes = extract_total(lines)
    notes += total_notes

    if episodes:
        successes: int | None = sum(1 for e in episodes if e["success"])
    elif rate is not None and total is not None:
        successes = round(rate * total)
    else:
        successes = None

    if episodes and total is not None and len(episodes) != total:
        notes.append(f"parsed {len(episodes)} episode lines but the log reports {total} episodes")

    status = args.status
    if status is None:
        status = "passed" if rate is not None else "failed"
    if status == "passed" and rate is None:
        print(
            "error: --status passed, but the run log carries no readable success-rate line. "
            "Report the failure instead of supplying a number.",
            *notes, sep="\n", file=sys.stderr,
        )
        return {}, 3

    contract = None
    if args.contract_json:
        cpath = Path(args.contract_json)
        try:
            loaded = json.loads(cpath.read_text())
            if not isinstance(loaded, dict):
                raise ValueError("not a JSON object")
            contract = loaded
        except (OSError, ValueError) as exc:
            notes.append(f"contract JSON {cpath} unreadable: {exc}")

    failure = None
    if status != "passed":
        failure = {
            "stage": args.failure_stage or "collect",
            "reason": args.failure_reason or (
                "not stated" if rate is not None
                else "the client printed nothing" if args.no_client_output
                else "not stated" if no_output
                else "the run log carries no readable success-rate line"),
            "evidence": args.failure_evidence or "",
        }
        if not args.failure_stage:
            notes.append("no --failure-stage was given; recorded as collect")

    result = {
        "schema": SCHEMA,
        "status": status,
        "policy": {"name": args.policy, "repo": args.policy_repo},
        "benchmark": {"name": args.benchmark, "repo": args.benchmark_repo, "suite": args.suite},
        "endpoint": {"host": args.host, "port": args.port},
        "server_cmd": args.server_cmd,
        "client_cmd": args.client_cmd,
        "contract": contract,
        "success_rate": rate,
        "total_episodes": total,
        "successes": successes,
        "episodes": episodes,
        "wall_seconds": args.wall_seconds,
        "evidence": {
            "run_log": str(log_path),
            "success_rate_line": rate_line,
            "success_rate_pattern": rate_pattern,
            "total_episodes_line": total_line,
        },
        "failure": failure,
        "notes": notes,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    return result, 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="collect_result.py",
        description="Extract the cross-eval result from a run log and write the result file.",
    )
    p.add_argument("--run-log", required=True, type=os.path.abspath,
                   help="the log holding only the benchmark client's output")
    p.add_argument("--no-client-output", action="store_true",
                   help="the client never started or printed nothing: --run-log is the shared "
                        "log, kept as evidence, and no number is read from it")
    p.add_argument("--out", required=True, help="path of the result JSON to write")
    p.add_argument("--policy", default=None)
    p.add_argument("--policy-repo", default=None, type=os.path.abspath)
    p.add_argument("--benchmark", default=None)
    p.add_argument("--benchmark-repo", default=None, type=os.path.abspath)
    p.add_argument("--suite", default=None, help="task suite the client was pointed at")
    p.add_argument("--host", default=None)
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--server-cmd", default=None, help="verbatim command that started the server")
    p.add_argument("--client-cmd", default=None, help="verbatim command that ran the rollouts")
    p.add_argument("--contract-json", default=None, help="policy-websocket-probe --json output")
    p.add_argument("--wall-seconds", type=float, default=None)
    p.add_argument("--status", choices=("passed", "failed", "blocked"), default=None)
    p.add_argument("--failure-stage", default=None,
                   choices=("locate", "prepare", "server_start", "handshake", "rollout", "collect"))
    p.add_argument("--failure-reason", default=None)
    p.add_argument("--failure-evidence", default=None)
    args = p.parse_args(argv)
    if {args.failure_stage, args.failure_reason, args.failure_evidence} != {None}:
        if args.status == "passed":
            p.error("--status passed contradicts the --failure-* flags")
        args.status = args.status or "failed"

    result, code = build(args)
    if code != 0:
        return code

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, sort_keys=False) + "\n")

    rate = result["success_rate"]
    total = result["total_episodes"]
    print(f"CROSS_EVAL_RESULT: status={result['status']} "
          f"success_rate={'null' if rate is None else f'{rate:.4f}'} "
          f"total_episodes={'null' if total is None else total} file={out}")
    for note in result["notes"]:
        print(f"note: {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
