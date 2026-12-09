#!/usr/bin/env python3
"""Promote a registry entry from unverified to verified.

Fills image_id and size from `docker image inspect`, so the numbers in the
registry are read off the image rather than typed. Refuses an image the entry's
`image_digest` does not describe: neither its id nor one of its RepoDigests. Line replacement inside the
one entry's range, never a YAML round-trip, so the rest of the file is untouched
byte for byte.

    registry_verify.py --name <name> [--verified-at YYYY-MM-DD] [--dry-run]

Exit codes: 0 ok, 1 bad args or missing registry file, 2 entry not found /
docker failure / digest of another image.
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


class _Parser(argparse.ArgumentParser):
    """Bad arguments exit 1; argparse's own 2 means no entry or a docker failure here."""

    def error(self, message):
        self.exit(1, f"{self.format_usage()}{self.prog}: error: {message}\n")


def iso_date(s: str) -> str:
    return _dt.date.fromisoformat(s).isoformat()


def _humanize_bytes(n: int) -> str:
    """Match `docker images` SIZE column: base-1000, 3 significant digits, GB for >= 1e9.

    Examples (verified against `docker images`):
        14_842_341_888 -> "14.8GB"
        20_001_000_000 -> "20GB"
         8_362_000_000 -> "8.36GB"
    """
    units = [("GB", 1e9), ("MB", 1e6), ("kB", 1e3)]
    for suffix, scale in units:
        if n >= scale:
            v = n / scale
            return (f"{v:.0f}" if v >= 100 else f"{v:.3g}") + suffix
    return f"{n}B"


def _inspect(image: str, fmt: str) -> str:
    return subprocess.run(
        ["docker", "image", "inspect", "--format", fmt, image],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _docker_inspect(image: str) -> tuple[str, str, set[str]]:
    """Return (image_id_12, human_size, digests): the full id and every RepoDigest's
    digest. Raises subprocess.CalledProcessError on failure."""
    full_id, size_bytes = _inspect(image, "{{.Id}} {{.Size}}").split()
    repo_digests = _inspect(image, "{{range .RepoDigests}}{{.}} {{end}}").split()
    digests = {full_id} | {d.rpartition("@")[2] for d in repo_digests}
    image_id_12 = full_id.removeprefix("sha256:")[:12]
    size = _humanize_bytes(int(size_bytes))
    return image_id_12, size, digests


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
    # Blank lines and comments before the next entry belong to that entry.
    while lines[end - 1].isspace() or lines[end - 1].startswith("#"):
        end -= 1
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
    at = end if notes is None else notes
    if not lines[at - 1].endswith("\n"):  # the file's last line
        lines[at - 1] += "\n"
    lines.insert(at, line)
    return end + 1


def main(argv: list[str] | None = None) -> int:
    p = _Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--name", required=True)
    p.add_argument("--verified-at", dest="verified_at", type=iso_date,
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
        image_id, size, digests = _docker_inspect(image_tag)
    except FileNotFoundError:
        print("[error] `docker` CLI not found on PATH; verify on a host that has the image.",
              file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as e:
        print(f"[error] `docker image inspect {image_tag}` failed:\n"
              f"{e.stderr.strip() if e.stderr else ''}\n"
              f"        verify where {image_tag} was pushed from, or here after "
              f"`docker pull {image_tag}`; a rebuild is another image.", file=sys.stderr)
        return 2

    digest = (_read_field(lines, start, end, "image_digest") or "").strip("'\"")
    if digest and digest not in digests:
        print(f"[error] image_digest {digest} of '{args.name}' is not a digest of {image_tag} "
              f"(id and RepoDigests: {' '.join(sorted(digests))}); nothing written.",
              file=sys.stderr)
        return 2

    status_i = _field_index(lines, start, end, "status")
    if status_i is None:
        print(f"[error] entry '{args.name}' has no `status:` field.", file=sys.stderr)
        return 2
    lines[status_i] = "  status: verified\n"
    # A freshly submitted entry carries no image_id, size or verified_at at all,
    # so these are set-or-insert. Quoted, so PyYAML reads neither an all-digit
    # id as a number nor the date as a datetime.date.
    end = _set_or_insert_field(lines, start, end, "image_id", f"'{image_id}'")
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
