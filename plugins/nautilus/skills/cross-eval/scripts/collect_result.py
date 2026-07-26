#!/usr/bin/env python3
"""Build the cross-eval result file from a run log, and only from a run log.

There is deliberately no ``--success-rate`` flag. The only way a number reaches
the result file is for the benchmark to have printed it, because a caller that
can pass a rate can pass a rate nobody measured. Every extracted value is stored
alongside the verbatim log line it came from, so the receipt is auditable
without re-reading the log.

Exit codes:
    0  result written
    2  the run log is missing, empty, or unreadable
    3  a pass was claimed but the log carries no success-rate line
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "nautilus.cross-eval.result/1"

# Tried in order; within a pattern the FIRST match in the log wins. This mirrors
# the harness grader's re.search semantics, so the JSON and the graded log can
# never disagree about which line was read.
RATE_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"(?:Total|Overall)\s+success\s+rate\s*[:=]\s*([0-9]*\.?[0-9]+)\s*(%?)", "total_or_overall"),
    (r"success[_ ]rate\s*[:=]\s*([0-9]*\.?[0-9]+)\s*(%?)", "success_rate"),
)

EPISODE_COUNT_PATTERNS: tuple[str, ...] = (
    r"Total\s+episodes\s*[:=]\s*([0-9]+)",
    r"\bepisodes\s*[:=]\s*([0-9]+)",
)

# Per-episode lines. The first pattern that matches at least one line wins.
EPISODE_PATTERNS: tuple[str, ...] = (
    r"^\s*ep\s+(?P<index>\d+)\s*/\s*\d+\s*:\s*return\s*=\s*(?P<ret>[-+0-9.eE]+)\s+"
    r"success\s*=\s*(?P<success>True|False)",
    r"^\s*episode\s+(?P<index>\d+)\b.*?success\s*[:=]\s*(?P<success>True|False|1|0)",
)

TRUTHY = {"true", "1"}


def _line_of(text: str, offset: int) -> str:
    start = text.rfind("\n", 0, offset) + 1
    end = text.find("\n", offset)
    return text[start : end if end != -1 else len(text)].strip()


def extract_rate(text: str) -> tuple[float | None, str | None, str | None, list[str]]:
    """Return (rate in 0..1, source line, pattern id, notes)."""
    notes: list[str] = []
    for pattern, ident in RATE_PATTERNS:
        m = re.search(pattern, text)
        if not m:
            continue
        value = float(m.group(1))
        percent = len(m.groups()) > 1 and m.group(2) == "%"
        if percent:
            value /= 100.0
        elif value > 1.0:
            # A bare 100.0 with no percent sign; archived receipts contain both.
            value /= 100.0
            notes.append(f"success rate {m.group(1)} exceeded 1.0 with no percent sign; divided by 100")
        return value, _line_of(text, m.start()), ident, notes
    return None, None, None, notes


def extract_total(text: str, fallback: int | None) -> tuple[int | None, str | None]:
    for pattern in EPISODE_COUNT_PATTERNS:
        m = re.search(pattern, text)
        if m:
            return int(m.group(1)), _line_of(text, m.start())
    return fallback, None


def extract_episodes(text: str) -> list[dict]:
    for pattern in EPISODE_PATTERNS:
        rx = re.compile(pattern, re.IGNORECASE | re.MULTILINE)
        found = []
        for m in rx.finditer(text):
            entry: dict = {
                "index": int(m.group("index")),
                "success": m.group("success").lower() in TRUTHY,
            }
            if "ret" in m.groupdict() and m.groupdict()["ret"] is not None:
                entry["return"] = float(m.group("ret"))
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

    rate, rate_line, rate_pattern, notes = extract_rate(text)
    episodes = extract_episodes(text)
    total, total_line = extract_total(text, len(episodes) or None)

    if episodes:
        successes: int | None = sum(1 for e in episodes if e["success"])
    elif rate is not None and total is not None:
        successes = round(rate * total)
    else:
        successes = None

    if episodes and total and len(episodes) != total:
        notes.append(f"parsed {len(episodes)} episode lines but the log reports {total} episodes")

    status = args.status
    if status is None:
        status = "passed" if rate is not None and not args.failure_reason else "failed"
    if status == "passed" and rate is None:
        print(
            "error: --status passed, but the run log carries no success-rate line. "
            "Report the failure instead of supplying a number.",
            file=sys.stderr,
        )
        return {}, 3

    contract = None
    if args.contract_json:
        cpath = Path(args.contract_json)
        try:
            contract = json.loads(cpath.read_text())
        except (OSError, ValueError) as exc:
            notes.append(f"contract JSON {cpath} unreadable: {exc}")

    failure = None
    if args.failure_stage or args.failure_reason:
        failure = {
            "stage": args.failure_stage or "unknown",
            "reason": args.failure_reason or "",
            "evidence": args.failure_evidence or "",
        }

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
    p.add_argument("--run-log", required=True, help="the run log the benchmark client wrote")
    p.add_argument("--out", required=True, help="path of the result JSON to write")
    p.add_argument("--policy", default=None)
    p.add_argument("--policy-repo", default=None)
    p.add_argument("--benchmark", default=None)
    p.add_argument("--benchmark-repo", default=None)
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
