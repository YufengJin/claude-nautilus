#!/usr/bin/env python3
"""Policy server for TODO(nautilus): policy name.

Scaffold from the nautilus `serve-policy` skill. Every `TODO(nautilus)` marker
below must be replaced; `scripts/check_policy_server.py` fails while any remain.

`spec()` is the whole interface. It declares what the checkpoint needs, and the
client converts to it — the resize, the transpose, the BGR->RGB and the vertical
flip all happen once on the client, in tested library code. Do not repeat any of
them here, and do not add a second server file for a second benchmark: the
negotiated contract is the per-benchmark adapter.

Run:
    python scripts/policy_server.py --host 0.0.0.0 --port 8000 \
        --checkpoint <path or HF id>

Look at it without writing code:
    policy-websocket-probe --addr 127.0.0.1:8000 --camera <name>:HxWxC --state <name>:D
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import threading
import time
from collections.abc import Mapping
from datetime import datetime, timezone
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
    ResetRequest,
    StateSpec,
)

# Import the repository as a package instead of copying its code in: a
# checkpoint or dependency upgrade then changes nothing in this file.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

log = logging.getLogger("policy_server")

POLICY_ID = "TODO(nautilus)"  # stable identifier for the run record
CHECKPOINT_DEFAULT = "TODO(nautilus)"  # path or HF id; "" when none was released
ACTION_DIM = 0  # TODO(nautilus): width of one action row
HORIZON = 0  # TODO(nautilus): rows the model predicts per call; 1 if single-step
# TODO(nautilus): leading rows a client should execute before asking again —
# the method's own replan cadence (openpi spells it `replan_steps`). Take it
# from the paper or the repository's own eval client, NEVER from HORIZON:
# predicting 50 rows and executing all 50 is open-loop control. 1 is safe for
# any policy (re-query every step) but pays an inference per control step.
EXECUTE_HORIZON = 1
CONTROL_DT = 0.0  # TODO(nautilus): seconds between rows, i.e. 1 / control_hz
ACTION_SPACE = "TODO(nautilus)"  # e.g. osc_pose_delta, joint_position_abs


def first_of(offered: Mapping[str, Any], *names: str) -> str:
    """The first of `names` the client declared — this policy's alias table.

    Returning "" leaves the complaint to the library, which then names the
    unbound input and lists what the client actually offered.
    """
    return next((name for name in names if name in offered), "")


class Policy(BasePolicy):
    """TODO(nautilus): one line naming the checkpoint this wraps."""

    def __init__(self, checkpoint: str, *, random_weights: bool = False) -> None:
        self.checkpoint = checkpoint
        # TODO(nautilus): construct the model here, importing the repository's
        # own entry point inside this method so `--help` works without a GPU.
        # Honour `random_weights` by skipping the checkpoint load, so the
        # contract can be verified for a repo that released no weights.
        raise NotImplementedError("TODO(nautilus): load the model")

    def spec(self, hello: ClientHello) -> tuple[ObsSpec, ActionSpec]:
        """Declare what the client must send and what this policy returns.

        Called once per session with everything the client declared, so bind
        against the benchmark's own names rather than making the benchmark adopt
        this policy's. Every field below is a demand, and every field is stated
        explicitly — a value left to a default is a value nobody checked.
        """
        obs_spec = ObsSpec(
            cameras={
                # TODO(nautilus): one entry per camera the checkpoint reads. The
                # key is the policy-side name; `source` is the client's name.
                "image": CameraSpec(
                    source=first_of(hello.cameras, "image", "agentview_image"),
                    shape=(224, 224, 3),  # TODO(nautilus): the training resolution
                    dtype=np.dtype("uint8"),
                    layout="HWC",  # TODO(nautilus): HWC or CHW, as the model reads it
                    color="rgb",  # rgb | bgr | gray | depth16
                    origin="upper",  # upper unless the model was trained bottom-up
                    codec="raw",
                    T=1,  # >1 only for a history-conditioned model
                    required=True,
                ),
            },
            state={
                # TODO(nautilus): drop this block entirely for a vision-only model.
                "state": StateSpec(
                    source=first_of(hello.state, "state", "proprio"),
                    dim=0,  # TODO(nautilus)
                    dtype=np.dtype("<f4"),
                    T=1,
                    # TODO(nautilus): name every slot, widths summing to `dim`,
                    # e.g. ("eef_pos:3", "eef_axangle:3", "gripper:2").
                    layout=None,
                    required=True,
                ),
            },
            language=LanguageSpec(required=True),  # TODO(nautilus): False if unconditioned
        )
        action_spec = ActionSpec(
            dim=ACTION_DIM,
            horizon=HORIZON,
            dt=CONTROL_DT,
            space=ACTION_SPACE,
            dtype=np.dtype("<f4"),
            # TODO(nautilus): the de-normalisation statistics identity, or None
            # when the model emits physical units unconditionally.
            unnorm_key=None,
            low=None,  # TODO(nautilus): np.full(ACTION_DIM, -1, "<f4") or None
            high=None,  # TODO(nautilus)
            # TODO(nautilus): rows to execute before asking again. Equal to
            # `horizon` only for a policy that was trained open-loop.
            recommended_execute_horizon=EXECUTE_HORIZON,
            merge="latest_only",  # TODO(nautilus): see references/contract-fields.md
            # TODO(nautilus): slot names when `dim` is narrower than the
            # environment's action vector, e.g. ("eef_pos:3", "eef_rot:3", "gripper:1").
            layout=None,
        )
        return obs_spec, action_spec

    def info(self) -> PolicyInfo:
        """Identify what answered, so the run record names a checkpoint."""
        return PolicyInfo(id=POLICY_ID, checkpoint=self.checkpoint, version=None)

    def capabilities(self) -> Capabilities:
        """Only claim what this process can actually do."""
        return Capabilities(rtc=False, batch=False, reset=True, codecs=("raw",))

    def reset(self, request: ResetRequest | None = None) -> Mapping[str, Any]:
        """Discard every scrap of episode state.

        Chunk caches, history windows, temporal-ensemble buffers and recurrent
        state all go. A policy that skips this replays the tail of the previous
        episode into the new one, silently and with no error.
        """
        # TODO(nautilus): clear the model's per-episode state, or leave empty
        # after confirming from its source that it holds none.
        return {}

    def get_action(self, obs: Observation, **kwargs: Any) -> NDArray[np.float32]:
        """Map one validated observation onto one chunk of actions.

        `obs` already matches the contract, so index it directly: no shape
        checks, no key probing, no format detection. Runs on a worker thread,
        so blocking on the GPU here is expected.

        Returns:
            `(HORIZON, ACTION_DIM)` float32, row 0 being the action for the step
            the observation came from, in physical un-normalised units.
        """
        frame = obs.frame("image")  # (H, W, C) uint8 RGB, guaranteed
        state = obs.state["state"][0, -1]  # (dim,) float32, most recent step
        task = obs.task()

        # TODO(nautilus): call the model. Keep this to one call plus whatever
        # un-normalisation the checkpoint requires.
        chunk = np.zeros((HORIZON, ACTION_DIM), dtype=np.float32)

        # TODO(nautilus): apply the model's own output conventions here — the
        # gripper sign or [0,1]->[-1,1] rescale it was trained with. Anything
        # that belongs to the *environment* instead belongs in the contract.
        return chunk


class ServingRecord(BasePolicy):
    """Wraps a policy and keeps the serving numbers an operator asks for.

    "Did anything connect, how many actions did I serve, how fast" is the
    first question about a server that is up, and answering it from the
    server's own process is the only way to answer it honestly -- the
    client's results file is the client's account of the same conversation.

    Written to `<repo>/.nautilus/serving-session.json` beside `serving.md`:
    that file records the contract this server promises, this one records
    what it actually did. Rewritten in place as the run proceeds, so it is
    useful while a long evaluation is still going and survives a server
    killed without a clean shutdown.

    Delegates everything. A wrapper rather than counters inside `Policy`
    because `Policy.__init__` and both its hot methods are yours to fill in,
    and bookkeeping wedged between two `TODO(nautilus)` markers is
    bookkeeping that gets edited out.
    """

    def __init__(self, inner: BasePolicy, path: Path, *, flush_every: int = 50) -> None:
        self._inner = inner
        self._path = path
        self._flush_every = max(1, flush_every)
        self._lock = threading.Lock()
        self._started = time.time()
        self._sessions = 0
        self._episodes = 0
        self._inferences = 0
        self._latencies: list[float] = []
        self._last_client: float | None = None
        self._write()

    # -- the serving surface, delegated ---------------------------------
    def spec(self, hello: ClientHello) -> tuple[ObsSpec, ActionSpec]:
        with self._lock:
            self._sessions += 1
            self._last_client = time.time()
        self._write()
        return self._inner.spec(hello)

    def info(self) -> PolicyInfo:
        return self._inner.info()

    def capabilities(self) -> Capabilities:
        return self._inner.capabilities()

    def reset(self, request: ResetRequest | None = None) -> Mapping[str, Any]:
        with self._lock:
            self._episodes += 1
        return self._inner.reset(request)

    def get_action(self, obs: Observation, **kwargs: Any) -> NDArray[np.float32]:
        t0 = time.perf_counter()
        try:
            return self._inner.get_action(obs, **kwargs)
        finally:
            dt = (time.perf_counter() - t0) * 1000.0
            with self._lock:
                self._inferences += 1
                self._latencies.append(dt)
                due = self._inferences % self._flush_every == 0
            if due:
                self._write()

    def close(self) -> None:
        self._write()
        self._inner.close()

    # -- the record -----------------------------------------------------
    def _snapshot(self) -> dict[str, Any]:
        with self._lock:
            lat = sorted(self._latencies)
            n = len(lat)
            def pct(q: float) -> float | None:
                return round(lat[min(n - 1, int(q * n))], 3) if n else None
            return {
                "policy": POLICY_ID,
                "started_at": datetime.fromtimestamp(self._started, timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "uptime_seconds": round(time.time() - self._started, 3),
                "sessions": self._sessions,
                "episodes": self._episodes,
                "inferences": self._inferences,
                "last_client_at": (
                    datetime.fromtimestamp(self._last_client, timezone.utc).isoformat()
                    if self._last_client else None
                ),
                "latency_ms": {"p50": pct(0.50), "p95": pct(0.95),
                               "max": round(lat[-1], 3) if n else None},
            }

    def _write(self) -> None:
        # Best effort, always. A server that dies because it could not write
        # its own statistics is a server that traded the run for a metric.
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self._snapshot(), indent=2) + "\n")
            tmp.replace(self._path)
        except OSError as exc:
            log.debug("serving record not written: %s", exc)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 inside a container")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--checkpoint", default=CHECKPOINT_DEFAULT)
    parser.add_argument(
        "--random-weights",
        action="store_true",
        help="skip the checkpoint load; verifies the contract, not the policy",
    )
    parser.add_argument("--api-token", default=None)
    parser.add_argument(
        "--serving-record",
        default=str(_REPO_ROOT / ".nautilus" / "serving-session.json"),
        help="where to keep the serving numbers: sessions, episodes, "
             "inferences and latency, rewritten as the run proceeds",
    )
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.random_weights:
        log.warning("--random-weights: actions are noise; only the contract is under test")

    policy = Policy(args.checkpoint, random_weights=args.random_weights)
    record = ServingRecord(policy, Path(args.serving_record))
    log.info("serving record %s", args.serving_record)
    PolicyServer(
        record,
        host=args.host,
        port=args.port,
        api_token=args.api_token,
        legacy_metadata={"policy_name": POLICY_ID, "action_dim": ACTION_DIM},
    ).serve_forever()


if __name__ == "__main__":
    main()
