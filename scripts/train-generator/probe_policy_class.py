#!/usr/bin/env python3
"""Probe whether the policy's `policy_class` is importable inside the container.

This is the Phase 0.5 gate that catches install-deps-incomplete errors in
seconds rather than after a 6+ minute dataloader init / forward pass.

If `from <policy_class>` fails inside the container, we surface the exact
ImportError (often a missing pip dep or a torchvision API drift) and stop.
That's the cheapest possible failure-discovery path.

Public surface:
    assert_policy_class_importable(container, dotted_path) -> None
    PolicyClassImportError
"""
from __future__ import annotations

import json
import subprocess


class PolicyClassImportError(RuntimeError):
    """policy.training.policy_class could not be imported in the container."""


_PROBE = r"""
import importlib, json, os, sys, traceback
dotted = sys.argv[1]
extra_paths = sys.argv[2:] if len(sys.argv) > 2 else []
for p in extra_paths:
    if p and p not in sys.path:
        sys.path.insert(0, p)
mod_path, attr = dotted.rsplit(".", 1)
try:
    mod = importlib.import_module(mod_path)
    obj = getattr(mod, attr)
except Exception as e:
    print(json.dumps({
        "ok": False,
        "error_type": type(e).__name__,
        "error_msg": str(e),
        "traceback_tail": "".join(traceback.format_exception(type(e), e, e.__traceback__))[-1500:],
    }))
    sys.exit(2)
print(json.dumps({"ok": True, "name": getattr(obj, "__name__", attr)}))
"""


def assert_policy_class_importable(
    container: str,
    dotted_path: str,
    *,
    extra_sys_paths: list[str] | None = None,
    timeout_s: int = 60,
) -> None:
    """Run inside container: `import <module>; getattr(<class>)`. Raise
    PolicyClassImportError with exact root cause if it fails.

    `extra_sys_paths` are prepended to sys.path inside the container before
    import — useful when the policy repo lives at a non-standard mount path
    (e.g. `/workspace/diffusion_policy`)."""
    args = ["docker", "exec", "-i", container, "python3", "-c", _PROBE, dotted_path]
    if extra_sys_paths:
        args.extend(extra_sys_paths)
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout_s)
    last_line = (result.stdout or "").strip().split("\n")[-1] if result.stdout else ""
    if result.returncode != 0:
        try:
            payload = json.loads(last_line)
        except json.JSONDecodeError:
            raise PolicyClassImportError(
                f"probe failed to even start (rc={result.returncode}): "
                f"stderr={(result.stderr or '').strip()!r}"
            )
        raise PolicyClassImportError(
            f"importing {dotted_path!r} in '{container}' failed: "
            f"{payload['error_type']}: {payload['error_msg']}\n\n"
            f"Traceback tail:\n{payload['traceback_tail']}\n"
            f"Most likely a missing pip dep or an upstream API drift. "
            f"Add the missing pkg to the policy image (re-run env-generator) "
            f"or pin a compatible version, then retry."
        )
    payload = json.loads(last_line)
    if not payload.get("ok"):
        raise PolicyClassImportError(f"unexpected probe result: {payload}")


def main():
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--container", required=True)
    p.add_argument("--policy-class", required=True,
                   help="Dotted path, e.g. diffusion_policy.policy.diffusion_unet_image_policy.DiffusionUnetImagePolicy")
    p.add_argument("--sys-path", action="append", default=[],
                   help="Extra path prepended to sys.path inside container; can repeat")
    args = p.parse_args()
    assert_policy_class_importable(
        args.container, args.policy_class, extra_sys_paths=args.sys_path,
    )
    print(f"[probe_policy_class] {args.policy_class} importable in {args.container}")


if __name__ == "__main__":
    main()
