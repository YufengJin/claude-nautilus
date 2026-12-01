#!/usr/bin/env python3
"""Static completeness check on a generated policy server.

Reports, without importing anything, the mistakes that would otherwise surface
as a runtime failure inside a GPU container minutes later, or — worse — as a
contract that is silently permissive:

  * a `TODO(nautilus)` or template placeholder that was never filled in;
  * a spec field left to its library default, when the default is a *guess*
    (either `layout` of slots, `ActionSpec.merge`, `unnorm_key`, bounds, the
    execution horizon). `layout=None` names no slot, so it counts as left out.
    Fields the library already forces, such as a camera's layout and origin, are
    checked here too so the finding arrives before the model loads;
  * a `StateSpec(required=False)`: a missing proprio key must be refused, not
    zero-filled;
  * the repository's own websocket client leaking into the server.

Usage:
    python3 check_policy_server.py <repo>/scripts/policy_server.py

Exit status is 0 when clean, 1 when anything must be fixed. Warnings are
printed but do not fail the check.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

# Positional order of each spec dataclass, so a positional call counts as
# supplying the field. Mirrors policy_websocket.spec; a shorter list is safe
# because only the leading names are ever consulted.
FIELD_ORDER = {
    "CameraSpec": ["source", "shape", "dtype", "layout", "color", "origin", "codec", "T"],
    "StateSpec": ["source", "dim", "dtype", "T", "layout", "required"],
    "ActionSpec": [
        "dim", "horizon", "dt", "space", "name", "dtype", "unnorm_key", "low", "high",
        "recommended_execute_horizon", "merge", "layout",
    ],
}

# Fields that must appear in the call. For cameras every descriptor is listed
# because an image with an unstated layout, colour or origin is the single most
# expensive silent defect this protocol exists to prevent.
REQUIRED_FIELDS = {
    "CameraSpec": ["source", "shape", "dtype", "layout", "color", "origin"],
    "StateSpec": ["source", "dim", "dtype", "layout"],
    "ActionSpec": [
        "dim", "horizon", "dt", "space", "unnorm_key", "low", "high",
        "recommended_execute_horizon", "merge", "layout",
    ],
}

FIX_HINT = {
    "CameraSpec": "state the frame the checkpoint was trained on; see references/obs-action-mapping.md",
    "StateSpec": "name every slot as '<name>:<width>', widths summing to dim",
    "ActionSpec": "pass every field explicitly, and name every slot with its unit; "
                  "see references/contract-fields.md",
}

PLACEHOLDER = re.compile(r"TODO\(nautilus\)|\{\{[A-Z_]+\}\}|<UNKNOWN[A-Z_]*>")
FOREIGN_TRANSPORT = re.compile(r"openpi_client|websocket_client_policy|WebsocketClientPolicy")


def last_name(node: ast.expr) -> str:
    """`StateSpec` for both `StateSpec` and `policy_websocket.StateSpec`."""
    return getattr(node, "id", "") or getattr(node, "attr", "")


def is_literal(node: ast.expr | None, value: object) -> bool:
    return isinstance(node, ast.Constant) and node.value is value


def supplied_fields(call: ast.Call, name: str) -> dict[str, ast.expr] | None:
    """The fields this call passes, or None when `**kwargs` makes it unknowable."""
    given = dict(zip(FIELD_ORDER[name], call.args))
    for keyword in call.keywords:
        if keyword.arg is None:
            return None
        given[keyword.arg] = keyword.value
    return given


def check(path: Path) -> tuple[list[str], list[str]]:
    """Return (errors, warnings), each entry already formatted for printing."""
    text = path.read_text(encoding="utf-8")
    errors: list[str] = []
    warnings: list[str] = []

    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        return ([f"{path}:{exc.lineno}: does not parse: {exc.msg}"], [])

    for lineno, line in enumerate(text.splitlines(), start=1):
        found = PLACEHOLDER.search(line)
        if found:
            errors.append(f"{path}:{lineno}: unfilled placeholder {found.group(0)!r}")
        foreign = FOREIGN_TRANSPORT.search(line)
        if foreign:
            warnings.append(
                f"{path}:{lineno}: mentions {foreign.group(0)!r} — the repository's own "
                "transport is out of scope; wrap the policy callable, not its server"
            )

    policies = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef)
        and any(last_name(b) == "BasePolicy" for b in node.bases)
    ]
    if not policies:
        errors.append(f"{path}:1: no class subclasses BasePolicy")
    for cls in policies:
        defined = {n.name for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        for method, why in (
            ("spec", "the contract is the whole interface"),
            ("get_action", "without it the server can only speak the legacy dialect"),
            ("info", "the run record would not name a checkpoint"),
        ):
            if method not in defined:
                errors.append(f"{path}:{cls.lineno}: {cls.name} does not define {method}() — {why}")

    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = last_name(node.func)
        if name not in REQUIRED_FIELDS:
            continue
        given = supplied_fields(node, name)
        if given is None:
            warnings.append(f"{path}:{node.lineno}: {name}(**kwargs) — cannot check its fields")
            continue
        if is_literal(given.get("layout"), None):
            del given["layout"]
        missing = [f for f in REQUIRED_FIELDS[name] if f not in given]
        if missing:
            errors.append(
                f"{path}:{node.lineno}: {name} does not state {', '.join(missing)} — "
                f"{FIX_HINT[name]}"
            )
        if name == "StateSpec" and is_literal(given.get("required"), False):
            errors.append(
                f"{path}:{node.lineno}: StateSpec(required=False) — a missing state key "
                "must be refused (SCHEMA_MISMATCH), never zero-filled"
            )

    if not any(
        isinstance(n, ast.Call) and last_name(n.func) == "PolicyServer" for n in ast.walk(tree)
    ):
        errors.append(f"{path}:1: never constructs a PolicyServer")

    return errors, warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", type=Path, help="path to the generated policy server")
    args = parser.parse_args(argv)

    if not args.server.is_file():
        print(f"no such file: {args.server}", file=sys.stderr)
        return 1

    errors, warnings = check(args.server)
    for warning in warnings:
        print(f"warning: {warning}")
    for error in errors:
        print(f"error: {error}")
    if errors:
        print(f"\n{len(errors)} finding(s) — the server is not ready to build.")
        return 1
    print(f"{args.server}: complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
