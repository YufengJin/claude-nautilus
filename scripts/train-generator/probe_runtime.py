#!/usr/bin/env python3
"""Probe runtime versions inside the policy container — torch / torchvision /
python — and compare against `policy.training.requires` constraints.

Catches the most painful class of /nautilus:train failures up front: the policy
needs torch ≥ 1.13 (DP, openpi-style) but the base image ships torch 1.11
(libero base). Without this probe, the incompatibility surfaces only in
mid-smoke as a `nn.ParameterDict.__setitem__` error 6+ minutes in.

Public surface:
    get_versions(container) -> dict[str, str]
    assert_torch_compatible(container, requires) -> None
    IncompatibleTorchError

Constraint syntax accepted in `policy.training.requires`:
    {"torch": ">=1.13", "torchvision": ">=0.14"}      # numeric semver
    {"python": ">=3.9", "torch": "<2.5"}              # comparison op + version
"""
from __future__ import annotations

import json
import re
import subprocess
from typing import Mapping


class IncompatibleTorchError(RuntimeError):
    """Container's torch / torchvision / python doesn't satisfy required range."""


_PROBE = r"""
import json, sys
out = {"python": ".".join(str(x) for x in sys.version_info[:3])}
try:
    import torch; out["torch"] = torch.__version__
except Exception as e:
    out["torch"] = f"<missing: {type(e).__name__}>"
try:
    import torchvision; out["torchvision"] = torchvision.__version__
except Exception as e:
    out["torchvision"] = f"<missing: {type(e).__name__}>"
print(json.dumps(out))
"""


def get_versions(container: str, *, timeout_s: int = 30) -> dict[str, str]:
    """Return {python, torch, torchvision} version strings (or `<missing: ...>`)."""
    cmd = ["docker", "exec", "-i", container, "python3", "-c", _PROBE]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    if result.returncode != 0:
        raise RuntimeError(
            f"runtime probe failed (rc={result.returncode}): "
            f"{(result.stderr or result.stdout).strip()}"
        )
    return json.loads(result.stdout.strip().split("\n")[-1])


# ---- constraint parser ----

_CONSTRAINT_RE = re.compile(r"^(>=|<=|==|>|<)\s*([0-9.]+)$")


def _parse_version(s: str) -> tuple[int, ...]:
    """'1.12.1' -> (1, 12, 1). '<missing: ...>' raises."""
    s = s.split("+")[0]  # strip cuda suffix like '1.11.0+cu113'
    if not s or s.startswith("<"):
        raise ValueError(f"unparseable version {s!r}")
    return tuple(int(x) for x in re.findall(r"\d+", s))


def _normalize(a: tuple[int, ...], b: tuple[int, ...]) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Right-pad both tuples with zeros to the same length so tuple comparison
    matches semver intuition: (1,13,0) == (1,13)."""
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)), b + (0,) * (n - len(b))


def _check_one(name: str, actual: str, constraint: str) -> str | None:
    """Return error string or None."""
    m = _CONSTRAINT_RE.match(constraint.strip())
    if not m:
        raise ValueError(f"bad constraint syntax for {name!r}: {constraint!r}")
    op, want = m.groups()
    try:
        a = _parse_version(actual)
    except ValueError:
        return f"{name} not installed (got {actual!r}); requires {constraint}"
    w = _parse_version(want)
    a, w = _normalize(a, w)
    cmp_ok = {
        ">=": a >= w,
        "<=": a <= w,
        "==": a == w,
        ">":  a >  w,
        "<":  a <  w,
    }[op]
    if not cmp_ok:
        return f"{name} {actual} fails constraint {constraint}"
    return None


def assert_torch_compatible(container: str, requires: Mapping[str, str]) -> None:
    """Run the probe and check each constraint. Raise IncompatibleTorchError if
    any fails, with all failures concatenated for one-shot diagnosis."""
    if not requires:
        return
    versions = get_versions(container)
    failures: list[str] = []
    for pkg, constraint in requires.items():
        err = _check_one(pkg, versions.get(pkg, "<missing>"), constraint)
        if err is not None:
            failures.append(err)
    if failures:
        raise IncompatibleTorchError(
            f"container '{container}' fails policy.training.requires:\n  "
            + "\n  ".join(failures)
            + f"\nObserved versions: {versions}\n"
            + "Either rebuild the policy container on a base image that "
              "satisfies these constraints (re-run env-generator with a newer "
              "base), or relax the constraints in policy.training.requires."
        )


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--container", required=True)
    p.add_argument("--requires", default="{}",
                   help='JSON mapping pkg→constraint, e.g. \'{"torch": ">=1.13"}\'')
    args = p.parse_args()
    requires = json.loads(args.requires)
    versions = get_versions(args.container)
    print(json.dumps({"versions": versions, "requires": requires}, indent=2))
    assert_torch_compatible(args.container, requires)
    print("[probe_runtime] all constraints satisfied")


if __name__ == "__main__":
    main()
