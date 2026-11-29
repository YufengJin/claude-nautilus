#!/usr/bin/env python3
"""Promote a registry entry from unverified to verified.

Fills image_id and size from `docker image inspect`, so the numbers in the
registry are read off the image rather than typed. Line replacement inside the
one entry's range, never a YAML round-trip, so the rest of the file is untouched
byte for byte.

    registry_verify.py --name <name> [--verified-at YYYY-MM-DD] [--dry-run]

Exit codes: 0 ok, 1 bad args or missing registry file, 2 entry not found /
docker failure.
"""
from __future__ import annotations

import argparse
import datetime as _dt
import os
import re
import subprocess
import sys
from pathlib import Path


PLUGIN_ROOT = Path(os.environ.get("CLAUDE_PLUGIN_ROOT") or Path(__file__).resolve().parents[2])
DATA_DIR = PLUGIN_ROOT / "mcp" / "nautilus" / "data"
BENCH_YAML = DATA_DIR / "benchmarks.yaml"


def _humanize_bytes(n: int) -> str:
    """Match `docker images` SIZE column: base-1000, 1 decimal where useful, GB for >= 1e9.

    Examples (verified against `docker images`):
        14_842_341_888 -> "14.8GB"
        20_001_000_000 -> "20GB"
         8_362_000_000 -> "8.36GB"
    """
    units = [("GB", 1e9), ("MB", 1e6), ("kB", 1e3)]
    for suffix, scale in units:
        if n >= scale:
            v = n / scale
            if v >= 100:
                return f"{v:.0f}{suffix}"
            if v >= 10:
                return f"{v:.1f}{suffix}".rstrip("0").rstrip(".") + (
                    "" if "." in f"{v:.1f}" else suffix
                )
            return f"{v:.2f}".rstrip("0").rstrip(".") + suffix
    return f"{n}B"


def _docker_inspect(image: str) -> tuple[str, str]:
    """Return (image_id_12, human_size). Raises subprocess.CalledProcessError on failure."""
    out = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{.Id}} {{.Size}}", image],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    full_id, size_bytes = out.split()
    image_id_12 = full_id.removeprefix("sha256:")[:12]
    size = _humanize_bytes(int(size_bytes))
    return image_id_12, size


def _find_entry_range(text: str, name: str) -> tuple[int, int] | None:
    """Return (start_line_idx, end_line_idx_exclusive) for the entry's lines, or None."""
    lines = text.splitlines(keepends=True)
    name_re = re.compile(rf"^- name: {re.escape(name)}\s*$")
    start = None
    for i, ln in enumerate(lines):
        if name_re.match(ln):
            start = i
            break
    if start is None:
        return None
    end = len(lines)
    for j in range(start + 1, len(lines)):
        if lines[j].startswith("- "):
            end = j
            break
    return start, end


def _field_index(lines: list[str], start: int, end: int, key: str) -> int | None:
    """Index of the entry's `  <key>: ...` line within lines[start:end], or None."""
    pat = re.compile(rf"^  {re.escape(key)}: ")
    return next((i for i in range(start, end) if pat.match(lines[i])), None)


def _read_field(lines: list[str], start: int, end: int, key: str) -> str | None:
    i = _field_index(lines, start, end, key)
    return None if i is None else lines[i].split(":", 1)[1].strip()


def _set_or_insert_field(lines: list[str], start: int, end: int, key: str, value: str) -> int:
    """Set `<key>: <value>` in the entry, inserting it before `notes:` (or at the
    entry's end) when absent. Mutates lines; returns the entry's new end."""
    line = f"  {key}: {value}\n"
    i = _field_index(lines, start, end, key)
    if i is not None:
        lines[i] = line
        return end
    notes = _field_index(lines, start, end, "notes")
    lines.insert(end if notes is None else notes, line)
    return end + 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", required=True)
    p.add_argument("--verified-at", dest="verified_at",
                   default=_dt.date.today().isoformat())
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args(argv)

    yaml_path = BENCH_YAML
    if not yaml_path.exists():
        print(f"[error] registry file not found: {yaml_path}", file=sys.stderr)
        return 1

    text = yaml_path.read_text(encoding="utf-8")
    rng = _find_entry_range(text, args.name)
    if rng is None:
        print(f"[error] no entry named '{args.name}' in {yaml_path.name}.\n"
              "        run `mcp/nautilus/registry.py list --status any` to see candidates.",
              file=sys.stderr)
        return 2
    start, end = rng

    lines = text.splitlines(keepends=True)
    if _read_field(lines, start, end, "status") == "verified":
        print(f"[warn] '{args.name}' is already verified. Refreshing image_id, "
              f"size, and verified_at.", file=sys.stderr)

    image_tag = _read_field(lines, start, end, "image")
    if image_tag is None:
        print(f"[error] entry '{args.name}' has no `image:` field.", file=sys.stderr)
        return 2

    try:
        image_id, size = _docker_inspect(image_tag)
    except FileNotFoundError:
        print("[error] `docker` CLI not found on PATH; verify on a host that has the image.",
              file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as e:
        print(f"[error] `docker image inspect {image_tag}` failed:\n"
              f"{e.stderr.strip() if e.stderr else ''}\n"
              f"        run `docker pull {image_tag}` first.", file=sys.stderr)
        return 2

    status_i = _field_index(lines, start, end, "status")
    if status_i is None:
        print(f"[error] entry '{args.name}' has no `status:` field.", file=sys.stderr)
        return 2
    lines[status_i] = "  status: verified\n"
    # A freshly submitted entry carries no image_id, size or verified_at at all,
    # so these are set-or-insert. verified_at is quoted so PyYAML does not
    # resolve it to a datetime.date.
    end = _set_or_insert_field(lines, start, end, "image_id", image_id)
    end = _set_or_insert_field(lines, start, end, "size", size)
    end = _set_or_insert_field(lines, start, end, "verified_at", f"'{args.verified_at}'")

    new_text = "".join(lines)

    if args.dry_run:
        sys.stdout.write(new_text)
        return 0

    yaml_path.write_text(new_text, encoding="utf-8")

    print(f"[ok] {args.name} -> status=verified, image_id={image_id}, size={size}, "
          f"verified_at={args.verified_at}")
    print("\n[next steps] check, then stage and commit:")
    print("  python3 lib/ci/validate_registry.py")
    print("  git add plugins/nautilus/mcp/nautilus/data/benchmarks.yaml")
    print(f"  git commit -m 'verify(benchmark): {args.name}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
