#!/usr/bin/env python3
"""Decide wiring criteria 5-7 (Timing, Episodes, Session) from a `run_eval.py` trace.

    check_trace.py TRACE [--fresh FRESH_TRACE]

TRACE is the `trace.jsonl` the counted attempt wrote. FRESH_TRACE is the trace of
a one-episode client run in a fresh session at the task and seed this script
reports under `fresh`; without it, the fresh-session half of Episodes is
`unverified`. The task and seed are those of the last episode that sent a request.

Timing replays every traced chunk through the contract's `merge` rule, in the
closed form `serve-policy`'s contract fields define, and requires each executed
action to equal the row the rule puts at that step. Episodes requires each
episode to open with `env_reset`, `reset`, `request`, its first chunk's steps to
match a replay that starts empty, and the fresh session's first chunk to equal
the trace's for the same task and seed. Session requires one session per episode
and no event after an `error`.

Prints one JSON object, each criterion `met`, `failed` or `unverified` with the
first event that decided it. Exit 0 when none failed, 1 when one did, 2 when
TRACE is not a readable trace.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any


WEIGHT_OF_NEW = {"average": 0.5, "weighted_average": 0.7, "conservative": 0.3}
ENSEMBLE_DECAY = 0.01


def load(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if not events or events[0].get("event") != "contract":
        raise ValueError(f"{path} does not start with a `contract` event")
    return events[0], events[1:]


Rows = list[list[float]]


class Replay:
    """The client's action queue, as the merge rule defines it."""

    def __init__(self, merge: str) -> None:
        if merge != "latest_only" and merge != "temporal_ensemble" and merge not in WEIGHT_OF_NEW:
            raise ValueError(f"unknown merge {merge!r}")
        self.merge = merge
        self.pending: Rows = []
        self.num: Rows = []  # temporal_ensemble's running numerator and denominator
        self.den: list[float] = []

    def push(self, rows: Rows) -> None:
        if self.merge == "temporal_ensemble":
            aged = math.exp(-ENSEMBLE_DECAY)
            width, dim = max(len(rows), len(self.num)), len(rows[0])
            num = [[v * aged for v in r] for r in self.num] + [[0.0] * dim] * (width - len(self.num))
            den = [d * aged for d in self.den] + [0.0] * (width - len(self.den))
            for k, row in enumerate(rows):
                num[k] = [a + b for a, b in zip(num[k], row)]
                den[k] += 1.0
            self.num, self.den = num, den
            self.pending = [[v / d for v in r] if d else [0.0] * dim for r, d in zip(num, den)]
        elif self.merge == "latest_only" or not self.pending:
            self.pending = [list(r) for r in rows]
        else:
            w = WEIGHT_OF_NEW[self.merge]
            self.pending = [[(1 - w) * o + w * n for o, n in zip(old, new)]
                            for old, new in zip(self.pending, rows)] + \
                [list(r) for r in rows[len(self.pending):]]

    def pop(self) -> list[float] | None:
        if not self.pending:
            return None
        self.num, self.den = self.num[1:], self.den[1:]
        return self.pending.pop(0)


# float32 carries 24 bits; a few blend operations cost a few of its last bits.
FLOAT32_ERROR = 32 * 2.0 ** -24


def same_row(a: list[float], b: list[float], scales: list[float]) -> bool:
    """Equal per dimension, to the float32 error of that dimension's own magnitude."""
    return len(a) == len(b) and all(abs(x - y) <= FLOAT32_ERROR * s for x, y, s in zip(a, b, scales))


def same_rows(a: list[list[float]], b: list[list[float]]) -> bool:
    return len(a) == len(b) and all(same_row(x, y, [max(abs(u), abs(v)) for u, v in zip(x, y)])
                                    for x, y in zip(a, b))


def first_mismatch(events: list[dict[str, Any]], merge: str, env_dim: int) -> dict[str, Any] | None:
    """The first event of one episode the replay disagrees with, or None."""
    replay, steps = Replay(merge), 0
    # A blend can land near zero; its float32 error is that of the dimension's rows.
    rows = [row for e in events if e["event"] == "request" for row in e["actions"]]
    scales = [max(abs(row[j]) for row in rows) for j in range(env_dim)] if rows else []
    for e in events:
        if e["event"] == "request":
            rows = e["actions"]
            if e["horizon"] != len(rows) or e["step"] != steps:
                return e
            replay.push(rows)
        elif e["event"] == "step":
            row = replay.pop()
            if e["step"] != steps or row is None or not same_row(row[:env_dim], e["action"], scales):
                return {**e, "expected": None if row is None else row[:env_dim]}
            steps += 1
    return None


def check(trace: Path, fresh: Path | None) -> dict[str, Any]:
    contract, events = load(trace)
    merge, env_dim = contract["merge"], int(contract["env_dim"])
    by_episode: dict[int, list[dict[str, Any]]] = {}
    for e in events:
        by_episode.setdefault(e["episode"], []).append(e)

    timing = episodes = session = None  # the first evidence of a failure
    for n, evs in by_episode.items():
        kinds = [e["event"] for e in evs]
        timing = timing or first_mismatch(evs, merge, env_dim)
        opening = kinds[: kinds.index("request") + 1] if "request" in kinds else kinds[:2]
        if kinds == ["episode_end"]:
            pass  # the environment failed before its reset; the policy saw nothing
        elif opening not in (["env_reset", "reset", "request"], ["env_reset", "reset"]) \
                or kinds.count("reset") != 1:
            episodes = episodes or {"episode": n, "events": kinds[:4]}
        # The first chunk's steps must come from this episode alone: a replay
        # that starts empty, up to the second request.
        second = [i for i, k in enumerate(kinds) if k == "request"][1:2]
        episodes = episodes or first_mismatch(evs[: second[0]] if second else evs, merge, env_dim)
        end = next((e for e in evs if e["event"] == "episode_end"), None)
        used = set(end["sessions"]) if end else {e["session"] for e in evs if "session" in e}
        used |= {e["session"] for e in evs if e["event"] == "reset"}
        if len(used) > 1:
            session = session or {"episode": n, "sessions": sorted(map(str, used))}
    errors = [i for i, e in enumerate(events) if e["event"] == "error"]
    if errors and errors[0] != len(events) - 1:
        session = session or events[errors[0] + 1]

    # The latest episode that reached the policy: the one most likely to show state
    # left over from earlier episodes.
    reached = [evs for evs in by_episode.values() if any(e["event"] == "request" for e in evs)]
    last = reached[-1] if reached else []
    start = next((e for e in last if e["event"] == "env_reset"), None)
    first = next((e for e in last if e["event"] == "request"), None)
    report: dict[str, Any] = {
        "trace": str(trace), "merge": merge, "episodes_traced": len(by_episode),
        "fresh": {"task": start and start["task"], "seed": start and start["seed"]},
    }
    fresh_verdict = "unverified"
    if fresh is not None and first is not None:
        _, fresh_events = load(fresh)
        f_start = next((e for e in fresh_events if e["event"] == "env_reset"), None)
        f_first = next((e for e in fresh_events if e["event"] == "request"), None)
        same_start = f_start is not None and \
            (f_start["task"], f_start["seed"]) == (start["task"], start["seed"])
        report["fresh"]["trace"] = str(fresh)
        if f_first is None:
            report["fresh"]["note"] = "the fresh run sent no request"
        else:
            fresh_verdict = "met" if same_start and same_rows(f_first["actions"], first["actions"]) \
                else "failed"
        if fresh_verdict == "failed":
            episodes = episodes or {"fresh_first_request": f_first, "traced_first_request": first}

    def verdict(evidence: Any, unverified: bool = False) -> dict[str, Any]:
        if evidence is not None:
            return {"verdict": "failed", "evidence": evidence}
        return {"verdict": "unverified" if unverified else "met"}

    # Nothing reached the policy: nothing about the wiring was observed.
    report["timing"] = verdict(timing, unverified=not reached)
    report["episodes"] = verdict(episodes, unverified=fresh_verdict != "met")
    report["session"] = verdict(session, unverified=not reached)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--fresh", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        report = check(args.trace, args.fresh)
    except (OSError, ValueError, KeyError, IndexError) as exc:
        print(f"check_trace: {args.trace}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    failed = any(report[k]["verdict"] == "failed" for k in ("timing", "episodes", "session"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
