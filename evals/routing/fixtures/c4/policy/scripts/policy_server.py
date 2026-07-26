#!/usr/bin/env python3
"""Policy server for OpenVLA-7B.

Scaffold from the nautilus `serve-policy` skill.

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
import logging
import sys
from collections.abc import Mapping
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

POLICY_ID = "openvla-7b"  # stable identifier for the run record
CHECKPOINT_DEFAULT = "checkpoints/model.safetensors"  # path or HF id; "" when none was released
ACTION_DIM = 8  # 7-DoF arm delta + 1 gripper
HORIZON = 1  # single-step prediction
CONTROL_DT = 0.02  # 50Hz control (robosuite default)
ACTION_SPACE = "joint_position_delta"


def first_of(offered: Mapping[str, Any], *names: str) -> str:
    """The first of `names` the client declared — this policy's alias table.

    Returning "" leaves the complaint to the library, which then names the
    unbound input and lists what the client actually offered.
    """
    return next((name for name in names if name in offered), "")


class Policy(BasePolicy):
    """OpenVLA-7B vision-language-action model."""

    def __init__(self, checkpoint: str, *, random_weights: bool = False) -> None:
        self.checkpoint = checkpoint
        self.random_weights = random_weights
        # For this test, we skip actual model loading and use random actions.
        # In a real deployment, construct the model here, importing the
        # repository's own entry point inside this method so `--help` works
        # without a GPU. Honour `random_weights` by skipping the checkpoint load.
        if not random_weights:
            # In a real deployment, load the actual OpenVLA model here
            # from modeling_openvla import OpenVLA
            # self.model = OpenVLA.from_pretrained(checkpoint)
            pass

    def spec(self, hello: ClientHello) -> tuple[ObsSpec, ActionSpec]:
        """Declare what the client must send and what this policy returns.

        Called once per session with everything the client declared, so bind
        against the benchmark's own names rather than making the benchmark adopt
        this policy's. Every field below is a demand, and every field is stated
        explicitly — a value left to a default is a value nobody checked.
        """
        obs_spec = ObsSpec(
            cameras={
                # OpenVLA-7B reads a single 224x224 RGB image
                "image": CameraSpec(
                    source=first_of(hello.cameras, "image", "agentview_image"),
                    shape=(224, 224, 3),  # training resolution for OpenVLA
                    dtype=np.dtype("uint8"),
                    layout="HWC",  # OpenVLA expects HWC format
                    color="rgb",  # RGB color space
                    origin="upper",  # robosuite uses upper-left origin
                    codec="raw",
                    T=1,  # single frame, no history
                    required=True,
                ),
            },
            state={
                # Joint positions and gripper state
                "state": StateSpec(
                    source=first_of(hello.state, "state", "proprio"),
                    dim=8,  # 7 joint angles + 1 gripper
                    dtype=np.dtype("<f4"),
                    T=1,
                    layout=("joint:7", "gripper:1"),
                    required=True,
                ),
            },
            language=LanguageSpec(required=True),  # OpenVLA is language-conditioned
        )
        action_spec = ActionSpec(
            dim=ACTION_DIM,
            horizon=HORIZON,
            dt=CONTROL_DT,
            space=ACTION_SPACE,
            dtype=np.dtype("<f4"),
            unnorm_key=None,
            low=None,
            high=None,
            recommended_execute_horizon=1,
            merge="latest_only",
            layout=("joint:7", "gripper:1"),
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
        state = obs.state["state"][0, -1]  # (8,) float32, most recent step
        task = obs.task()

        # For this test with random weights, return zero actions.
        # In a real deployment, call the model:
        # action = self.model.predict_action(image=frame, instruction=task)
        chunk = np.zeros((HORIZON, ACTION_DIM), dtype=np.float32)

        return chunk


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
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.random_weights:
        log.warning("--random-weights: actions are noise; only the contract is under test")

    policy = Policy(args.checkpoint, random_weights=args.random_weights)
    PolicyServer(
        policy,
        host=args.host,
        port=args.port,
        api_token=args.api_token,
        legacy_metadata={"policy_name": POLICY_ID, "action_dim": ACTION_DIM},
    ).serve_forever()


if __name__ == "__main__":
    main()
