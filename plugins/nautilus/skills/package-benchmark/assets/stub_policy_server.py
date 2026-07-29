#!/usr/bin/env python3
"""A policy server built entirely out of the benchmark's own spec.

It returns random actions, so it proves nothing about behaviour. What it proves
is that the spec is true: it demands 224x224 top-down RGB from whatever the spec
says the cameras really are, so the client's declared origin, layout and colour
are all exercised by the conversion path, and it returns a chunk shaped by the
spec's own action block. If `run_eval.py` cannot complete one episode against
this, the spec and the environment disagree and no real policy would fare better.

Nothing benchmark-specific is hard-coded here. Copy it verbatim.

    python tests/stub_policy_server.py --spec .nautilus/benchmark-spec.json

Then, in the same container:

    python scripts/run_eval.py --policy-addr 127.0.0.1:8000 --episodes 1

Requires `policy-websocket` (installed by the benchmark's Dockerfile) and numpy.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from policy_websocket import (
    ActionSpec,
    BasePolicy,
    CameraSpec,
    Capabilities,
    ClientHello,
    LanguageSpec,
    Observation,
    ObsSpec,
    PolicyInfo,
    PolicyServer,
    StateSpec,
)

# Views a policy would actually consume. Depth and segmentation are declared by
# some benchmarks but no VLA checkpoint reads them, so the stub leaves them out
# rather than pretending otherwise.
POLICY_KEY = {"primary": "image", "wrist": "wrist_image", "secondary": "image_2"}

log = logging.getLogger("stub-policy")


class SpecStubPolicy(BasePolicy):
    """Demands what the spec describes, converted to a VLA's usual input."""

    def __init__(self, spec: dict[str, Any], *, resize: int, horizon: int, seed: int) -> None:
        self.spec_doc = spec
        self.resize = resize
        self.horizon = horizon
        self.rng = np.random.default_rng(seed)
        self._position: NDArray[np.float64] | None = None

    def spec(self, hello: ClientHello) -> tuple[ObsSpec, ActionSpec]:
        cameras: dict[str, CameraSpec] = {}
        for name, image in self.spec_doc.get("images", {}).items():
            key = POLICY_KEY.get(image.get("role", ""))
            if key is None or key in cameras:
                continue
            if name not in hello.cameras:
                log.warning("spec declares camera %r but the client did not offer it", name)
                continue
            # Deliberately different from what the client declared: this is what
            # drives the resize, the BGR conversion and the vertical flip.
            cameras[key] = CameraSpec(
                source=name,
                shape=(self.resize, self.resize, 3),
                dtype=np.dtype("uint8"),
                layout="HWC",
                color="rgb",
                origin="upper",
            )

        state: dict[str, StateSpec] = {}
        for name, entry in self.spec_doc.get("state", {}).items():
            if name not in hello.state:
                continue
            state[name] = StateSpec(
                source=name,
                dim=int(entry["dim"]),
                dtype=np.dtype("<f4"),
                layout=tuple(entry.get("layout") or ()) or None,
            )

        wants_language = bool(self.spec_doc.get("language", {}).get("required", False))
        obs_spec = ObsSpec(
            cameras=cameras,
            state=state,
            language=LanguageSpec(required=wants_language and hello.language),
        )

        action = self.spec_doc["action"]
        dim = int(action["dim"])
        control_hz = float(self.spec_doc["control_hz"])
        action_spec = ActionSpec(
            dim=dim,
            horizon=self.horizon,
            dt=1.0 / control_hz,
            space=str(action["space"]),
            dtype=np.dtype("<f4"),
            low=_bound(action["low"], dim, -1.0),
            high=_bound(action["high"], dim, 1.0),
            # Never half the horizon: a client that hardcodes a 0.5 refetch
            # threshold is indistinguishable from one that honours this
            # field when the recommendation IS half. A fifth (pi05's real
            # 5-of-50 cadence) keeps that bug class visible to stub runs.
            recommended_execute_horizon=max(1, self.horizon // 5),
            merge="weighted_average",
            layout=tuple(action.get("layout") or ()) or None,
        )
        return obs_spec, action_spec

    def info(self) -> PolicyInfo:
        return PolicyInfo(id=f"stub:{self.spec_doc['benchmark_name']}", checkpoint=None, version="1")

    def reset(self, request: Any = None) -> dict[str, Any]:
        """Restart the walk. Without this, episode two begins from episode
        one's terminal action -- possibly parked on an action-space boundary --
        and L3 outcomes become order-dependent."""
        self._position = None
        seed = getattr(request, "seed", None)
        if seed is not None:
            self.rng = np.random.default_rng(int(seed))
        return {}

    def capabilities(self) -> Capabilities:
        return Capabilities(rtc=False, batch=False)

    def get_action(self, obs: Observation, **kwargs: Any) -> NDArray[np.float32]:
        """A bounded random walk inside the declared bounds.

        Walking rather than re-sampling uniformly per row is deliberate: an
        absolute-position action space fed fresh uniform targets at the control
        rate slams the sim into instability (mujoco answers with BADQACC), and
        a smoke test that crashes the physics tests nothing after step three.
        The walk still exercises the bounds -- it drifts to the declared
        extremes over an episode, so a wrong bound still shows -- and staying
        inside `low`/`high` is still what makes one visible at all.
        """
        action = self.spec_doc["action"]
        dim = int(action["dim"])
        low = _bound(action["low"], dim, -1.0)
        high = _bound(action["high"], dim, 1.0)
        span = high - low
        if self._position is None:
            self._position = self.rng.uniform(low + 0.4 * span, high - 0.4 * span)
        rows = []
        step_budget = 0.05 * span
        for _ in range(self.horizon):
            self._position = np.clip(
                self._position + self.rng.uniform(-step_budget, step_budget), low, high
            )
            rows.append(self._position.copy())
        chunk = np.asarray(rows, dtype=np.float32)

        gripper = action.get("gripper") or {}
        index, is_binary = gripper.get("index"), gripper.get("binary")
        if isinstance(index, int) and is_binary:
            ends = np.array([gripper["open"], gripper["close"]], dtype=np.float32)
            chunk[:, index] = self.rng.choice(ends, size=self.horizon)
        return chunk


def _bound(value: Any, dim: int, fallback: float) -> NDArray[np.float32]:
    """`unbounded` becomes a finite sampling range; the contract still says nothing."""
    if isinstance(value, list):
        return np.asarray(value, dtype=np.float32)
    return np.full(dim, fallback, dtype=np.float32)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--spec", type=Path, default=Path(".nautilus/benchmark-spec.json"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--horizon", type=int, default=8, help="Rows per returned chunk.")
    parser.add_argument("--resize", type=int, default=224, help="Frame size the stub demands.")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--pid-file", type=Path, default=None, help="Write the pid here so a smoke run can stop it cleanly.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    if not args.spec.is_file():
        log.error("no spec at %s -- capture it before running the smoke test", args.spec)
        return 1
    spec_doc = json.loads(args.spec.read_text())

    if args.pid_file is not None:
        args.pid_file.parent.mkdir(parents=True, exist_ok=True)
        args.pid_file.write_text(f"{__import__('os').getpid()}\n")

    policy = SpecStubPolicy(spec_doc, resize=args.resize, horizon=args.horizon, seed=args.seed)
    log.info("serving stub for %r on %s:%d", spec_doc.get("benchmark_name"), args.host, args.port)
    PolicyServer(policy, host=args.host, port=args.port).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
