#!/usr/bin/env python3
"""Check a benchmark spec against `assets/benchmark-spec.schema.json`.

Structure, vocabularies and required keys come out of the schema file, so the
schema stays the single source of truth and this file only adds the checks JSON
Schema cannot express: that `shape` agrees with `layout` and `color`, that state
and action slot widths sum to `dim`, that there is one unit per action slot, and
that no `<UNKNOWN>` survived capture.

Those cross-field checks are the point. A spec can satisfy every type in the
schema and still say a (3, 224, 224) frame is HWC, and nothing downstream would
raise -- the policy would consume a transposed image, the loss would be finite
and the success rate would be quietly wrong.

    validate_spec.py <repo>/.nautilus/benchmark-spec.json

No environment is built here. A valid spec also gets a `cross-task check:` line
with what it records: `recorded as done`, `NOT DONE`, or `not applicable`.

Exit status 0 when the spec is usable, 1 otherwise. Warnings do not fail.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_SCHEMA = Path(__file__).resolve().parent.parent / "assets" / "benchmark-spec.schema.json"

SLOT = re.compile(r"^([a-z][a-z0-9_]*):([1-9][0-9]*)$")
SENTINELS = ("<UNKNOWN>", "<UNHANDLED>", "TODO", "FIXME")

# color -> the channel count that colour space can have.
CHANNELS = {"rgb": 3, "bgr": 3, "gray": 1, "depth16": 1}
# range -> dtypes that can carry it.
RANGE_DTYPES = {
    "uint8": {"uint8"},
    "unit": {"float32", "float64"},
    "signed_unit": {"float32", "float64"},
    "depth_mm": {"uint16", "int16", "float32"},
    "depth_m": {"float32", "float64"},
}


class Report:
    """Problems found, in the order they were found."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.cross_task = "NOT DONE"

    def error(self, where: str, message: str) -> None:
        self.errors.append(f"{where}: {message}")

    def warn(self, where: str, message: str) -> None:
        self.warnings.append(f"{where}: {message}")


def resolve(schema: dict, node: dict) -> dict:
    """Follow a local `$ref` one hop. The schema deliberately has no ref chains."""
    ref = node.get("$ref")
    if not ref:
        return node
    out: Any = schema
    for part in ref.lstrip("#/").split("/"):
        out = out[part]
    return out


def check_against_schema(schema: dict, node: dict, value: Any, where: str, report: Report) -> None:
    """Required keys, unknown keys, enums and coarse types, driven by the schema.

    This is not a JSON Schema implementation. It covers the keywords the spec
    schema actually uses, and any keyword it does not understand is skipped
    rather than guessed at -- an over-eager partial validator that rejects valid
    input is worse than one that checks less.
    """
    node = resolve(schema, node)

    if "const" in node and value != node["const"]:
        report.error(where, f"must be {node['const']!r}, got {value!r}")
        return
    if "enum" in node and value not in node["enum"]:
        report.error(where, f"must be one of {node['enum']}, got {value!r}")
        return
    if "anyOf" in node:
        if not any(_matches(schema, sub, value) for sub in node["anyOf"]):
            report.error(where, f"matches none of the allowed forms: {value!r}")
        return

    declared = node.get("type")
    types = [declared] if isinstance(declared, str) else declared
    if types and not _has_type(value, types):
        report.error(where, f"must be {'/'.join(types)}, got {type(value).__name__}")
        return

    if types and "object" in types and isinstance(value, dict):
        for key in node.get("required", []):
            if key not in value:
                report.error(where, f"missing required key {key!r}")
        if "minProperties" in node and len(value) < node["minProperties"]:
            report.error(where, f"needs at least {node['minProperties']} key(s), got {len(value)}")
        names = node.get("propertyNames")
        if isinstance(names, dict):
            for key in value:
                if len(key) < names.get("minLength", 0):
                    report.error(where, f"key {key!r} shorter than minLength {names['minLength']}")
                if "pattern" in names and not re.match(names["pattern"], key):
                    report.error(where, f"key {key!r} does not match {names['pattern']}")
        props = node.get("properties", {})
        extra = node.get("additionalProperties", True)
        for key, item in value.items():
            if key in props:
                check_against_schema(schema, props[key], item, f"{where}.{key}", report)
            elif isinstance(extra, dict):
                check_against_schema(schema, extra, item, f"{where}.{key}", report)
            elif extra is False:
                report.error(where, f"unknown key {key!r}")

    if types and "array" in types and isinstance(value, list):
        if "minItems" in node and len(value) < node["minItems"]:
            report.error(where, f"needs at least {node['minItems']} items, got {len(value)}")
        if "maxItems" in node and len(value) > node["maxItems"]:
            report.error(where, f"takes at most {node['maxItems']} items, got {len(value)}")
        if "items" in node:
            for i, item in enumerate(value):
                check_against_schema(schema, node["items"], item, f"{where}[{i}]", report)

    if isinstance(value, str) and "pattern" in node and not re.match(node["pattern"], value):
        report.error(where, f"does not match {node['pattern']}: {value!r}")
    if isinstance(value, str) and len(value) < node.get("minLength", 0):
        report.error(where, "must not be empty")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in node and value < node["minimum"]:
            report.error(where, f"must be >= {node['minimum']}, got {value}")
        if "exclusiveMinimum" in node and value <= node["exclusiveMinimum"]:
            report.error(where, f"must be > {node['exclusiveMinimum']}, got {value}")


def _has_type(value: Any, types: list[str]) -> bool:
    ok = {
        "object": lambda v: isinstance(v, dict),
        "array": lambda v: isinstance(v, list),
        "string": lambda v: isinstance(v, str),
        "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
        "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
        "boolean": lambda v: isinstance(v, bool),
        "null": lambda v: v is None,
    }
    return any(ok[t](value) for t in types if t in ok)


def _matches(schema: dict, node: dict, value: Any) -> bool:
    probe = Report()
    check_against_schema(schema, node, value, "", probe)
    return not probe.errors


def slots(entries: list[str]) -> list[tuple[str, int]]:
    """Parse `name:width` slots, skipping any the schema pattern already rejected."""
    out = []
    for entry in entries:
        m = SLOT.match(entry) if isinstance(entry, str) else None
        if m:
            out.append((m.group(1), int(m.group(2))))
    return out


def find_sentinels(value: Any, where: str, report: Report) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            find_sentinels(key, where, report)
            find_sentinels(item, f"{where}.{key}", report)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            find_sentinels(item, f"{where}[{i}]", report)
    elif isinstance(value, str) and any(s in value for s in SENTINELS):
        report.error(where, f"capture left a placeholder behind: {value!r}")
    elif isinstance(value, float) and not math.isfinite(value):
        report.error(where, f"{value} is not a JSON number")


def check_images(images: dict, report: Report) -> None:
    roles = []
    for name, image in images.items():
        where = f"images.{name}"
        roles.append(image.get("role"))
        shape, layout = image.get("shape"), image.get("layout")
        color, dtype, rng = image.get("color"), image.get("dtype"), image.get("range")

        if isinstance(shape, list) and len(shape) == 3 and layout in ("HWC", "CHW"):
            channels = shape[2] if layout == "HWC" else shape[0]
            expected = CHANNELS.get(color)
            if expected is not None and channels != expected:
                report.error(
                    where,
                    f"color {color!r} needs {expected} channel(s) but {layout} shape "
                    f"{shape} has {channels}. Either the layout or the color is wrong.",
                )
            other = shape[0] if layout == "HWC" else shape[2]
            if expected is not None and channels != expected and other == expected:
                report.error(where, f"shape {shape} looks like {'CHW' if layout == 'HWC' else 'HWC'}, not {layout}")

        if rng in RANGE_DTYPES and dtype is not None and dtype not in RANGE_DTYPES[rng]:
            report.error(where, f"range {rng!r} is not carried by dtype {dtype!r}; expected one of {sorted(RANGE_DTYPES[rng])}")
        if color == "depth16" and rng not in ("depth_mm", "depth_m"):
            report.error(where, f"color 'depth16' needs a metric range, got {rng!r}")
        if color in ("rgb", "bgr", "gray") and rng in ("depth_mm", "depth_m"):
            report.error(where, f"color {color!r} cannot have range {rng!r}")

    if roles.count("primary") > 1:
        report.error("images", "more than one camera claims role 'primary'")
    if images and "primary" not in roles:
        report.warn("images", "no camera has role 'primary'; a policy has nothing to bind its main view to")


def check_state(state: dict, report: Report) -> None:
    for name, entry in state.items():
        where = f"state.{name}"
        layout, dim = entry.get("layout"), entry.get("dim")
        if isinstance(layout, list) and isinstance(dim, int):
            parsed = slots(layout)
            if len(parsed) == len(layout):
                total = sum(width for _, width in parsed)
                if total != dim:
                    report.error(where, f"layout widths sum to {total} but dim is {dim}")
        for slot_name, _ in slots(layout or []):
            if slot_name.startswith("task_"):
                if not re.search(rf"\b{slot_name}\b", entry.get("notes", "")):
                    report.error(where, f"notes must name slot {slot_name!r} and say what it holds on which tasks")
            elif "quat" in slot_name and slot_name not in ("quat_xyzw", "quat_wxyz") and not slot_name.endswith(("_xyzw", "_wxyz")):
                report.warn(where, f"slot {slot_name!r} is a quaternion with no component order; name it *_xyzw or *_wxyz")


def check_action(action: dict, report: Report) -> None:
    where = "action"
    layout, units, dim = action.get("layout"), action.get("units"), action.get("dim")

    if isinstance(layout, list) and isinstance(dim, int):
        parsed = slots(layout)
        if len(parsed) == len(layout):
            total = sum(width for _, width in parsed)
            if total != dim:
                report.error(where, f"layout widths sum to {total} but dim is {dim}")
    if isinstance(layout, list) and isinstance(units, list) and len(layout) != len(units):
        report.error(where, f"units has {len(units)} entries for {len(layout)} layout slots; one unit per slot")

    for bound in ("low", "high"):
        value = action.get(bound)
        if isinstance(value, list) and isinstance(dim, int) and len(value) != dim:
            report.error(f"{where}.{bound}", f"has {len(value)} entries for a {dim}-D action")
    low, high = action.get("low"), action.get("high")
    if isinstance(low, list) and isinstance(high, list) and len(low) == len(high):
        bad = [i for i, (lo, hi) in enumerate(zip(low, high)) if lo > hi]
        if bad:
            report.error(f"{where}.low", f"exceeds high at dimension(s) {bad}")

    gripper = action.get("gripper")
    if isinstance(gripper, dict):
        index = gripper.get("index")
        if isinstance(index, int) and isinstance(dim, int) and not 0 <= index < dim:
            report.error(f"{where}.gripper.index", f"{index} is outside a {dim}-D action")
        stated = [k for k in ("open", "close", "binary") if gripper.get(k) is not None]
        if index is None and stated:
            report.error(f"{where}.gripper", f"index is null but {stated} are set; say which dimension they describe")
        if index is not None and len(stated) < 3:
            report.error(f"{where}.gripper", "index is set, so open, close and binary must all be answered")
        if isinstance(index, int) and isinstance(layout, list):
            covering, cursor = None, 0
            for slot_name, width in slots(layout):
                if cursor <= index < cursor + width:
                    covering = slot_name
                cursor += width
            if covering is not None and "grip" not in covering:
                report.warn(f"{where}.gripper.index", f"dimension {index} falls in slot {covering!r}, which is not named as a gripper")
        if isinstance(index, int) and index >= 0:
            def bound(side):  # this dimension's bound, or None when "unbounded"
                return side[index] if isinstance(side, list) and index < len(side) else None
            lo, hi = bound(low), bound(high)
            for key in ("open", "close"):
                value = gripper.get(key)
                if isinstance(value, (int, float)) and (
                        (isinstance(lo, (int, float)) and value < lo)
                        or (isinstance(hi, (int, float)) and value > hi)):
                    report.error(f"{where}.gripper.{key}",
                                 f"{value} is outside [low, high] = [{lo}, {hi}] at dimension {index}")


def check_cross_task(spec: dict, report: Report) -> None:
    """A second task, or null when the inventory has only one; sets `report.cross_task`."""
    captured, tasks = spec["captured_from"], spec.get("tasks")
    env_id, second = captured["env_id"], captured["verify_env_id"]
    recorded = spec.get("provenance", {}).get("cross_task_verified", False)
    where = "captured_from.verify_env_id"

    if (second is None) != (captured["verify_make_expr"] is None):
        report.error("captured_from", "verify_env_id and verify_make_expr are null together or not at all")
    if second is None:
        if tasks != [env_id]:
            report.error(where, "null means `tasks` lists env_id and nothing else, and it does not")
        if recorded:
            report.error("provenance.cross_task_verified", "true, but verify_env_id is null: there was no second task")
        report.cross_task = "not applicable, `tasks` lists one task"
    elif second == env_id:
        report.error(where, "is the same task as env_id; the cross-check proves nothing")
    elif (captured["verify_make_expr"] or "").strip() in ("", captured["make_expr"].strip()):
        report.error("captured_from.verify_make_expr", "is empty or the same as make_expr, so it builds no second task")
    elif tasks is not None and second not in tasks:
        report.error(where, f"{second!r} is not in `tasks`")
    elif tasks is not None and recorded:
        report.cross_task = f"recorded as done, on {env_id} and {second}"
    else:
        report.warn(
            "provenance.cross_task_verified",
            "the cross-task check is not recorded as done between two entries of `tasks`",
        )


def validate(spec: dict, schema: dict) -> Report:
    report = Report()
    check_against_schema(schema, schema, spec, "spec", report)
    find_sentinels(spec, "spec", report)
    if report.errors:
        return report  # the checks below rely on the structure the schema guarantees
    check_images(spec["images"], report)
    check_state(spec["state"], report)
    check_action(spec["action"], report)
    check_cross_task(spec, report)

    # `tasks` -- optional, but wrong is worse than absent.
    #
    # A benchmark is a SUITE and a success rate over one task is not the
    # benchmark's number: it is one scene, and a policy that overfits one
    # scene reports 1.0. `run_eval.py --task-suite` filters this list by the
    # id's prefix, so a list that does not contain the captured task means
    # the default run evaluates something the spec never described.
    tasks = spec.get("tasks")
    if tasks is not None:
        env_id = spec["captured_from"]["env_id"]
        if len(set(tasks)) != len(tasks):
            dupes = sorted({x for x in tasks if tasks.count(x) > 1})
            report.error("tasks", f"duplicate ids {dupes}; a repeated task is counted twice")
        elif env_id and env_id not in tasks:
            report.error(
                "tasks",
                f"does not contain captured_from.env_id ({env_id!r}); the task the "
                "spec was captured on is the one every field in it describes",
            )
    else:
        report.warn(
            "tasks",
            "absent. run_eval.py will evaluate captured_from.env_id alone, and "
            "registry publication requires the full inventory -- a benchmark is "
            "a suite, not the one scene it was captured on",
        )

    # `max_steps` -- optional per-episode caps, task-id prefix -> cap.
    caps = spec.get("max_steps")
    if isinstance(caps, dict):
        task_list = tasks if isinstance(tasks, list) else []
        for prefix in caps:
            if prefix == "default":
                continue
            if task_list and not any(str(t).startswith(prefix) for t in task_list):
                report.warn(
                    "max_steps",
                    f"prefix {prefix!r} matches none of the declared tasks; a cap "
                    "nothing can hit is usually a typo for one that something should",
                )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("spec", type=Path, help="Path to benchmark-spec.json")
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--strict", action="store_true", help="Treat warnings as failures too.")
    args = parser.parse_args(argv)

    for path in (args.spec, args.schema):
        if not path.is_file():
            print(f"FAIL {path}: not found", file=sys.stderr)
            return 1
    try:
        spec = json.loads(args.spec.read_text())
    except json.JSONDecodeError as exc:
        print(f"FAIL {args.spec}: not valid JSON -- {exc}", file=sys.stderr)
        return 1
    schema = json.loads(args.schema.read_text())

    if not isinstance(spec, dict):
        print(f"FAIL {args.spec}: top level must be an object", file=sys.stderr)
        return 1

    report = validate(spec, schema)
    for line in report.warnings:
        print(f"WARN {line}", file=sys.stderr)
    for line in report.errors:
        print(f"FAIL {line}", file=sys.stderr)

    if report.errors or (args.strict and report.warnings):
        print(
            f"\n{len(report.errors)} error(s), {len(report.warnings)} warning(s). "
            "Fill the fields from the environment; do not guess a default.",
            file=sys.stderr,
        )
        return 1

    action = spec.get("action", {})
    print(
        f"ok {args.spec}: {len(spec.get('images', {}))} image key(s), "
        f"{len(spec.get('state', {}))} state key(s), "
        f"{action.get('dim')}-D action in {action.get('space')!r}"
    )
    print(f"cross-task check: {report.cross_task}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
