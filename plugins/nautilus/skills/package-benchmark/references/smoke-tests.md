# Smoke tests

Read this before running L3 at step 6, and again whenever a tier fails.

Three tiers, cheapest first. Each one has to produce a captured exit code; "it looked fine"
is not a result.

| Tier | Runs for | Proves | Budget | Failure |
|---|---|---|---|---|
| L1 | every benchmark | `make → reset → 10 × step` | < 30 s | fatal |
| L2 | every benchmark | `step` returns a finite numeric reward | < 30 s | fatal for RL, warning for IL |
| L3 | IL | stub server + `run_eval.py --episodes 1` both exit 0 | < 120 s | fatal |
| L3_RL | RL | the generated trainer completes a few thousand timesteps | < 180 s | warning — see `rl-benchmarks.md` |

L2 is the reverse-check on the classifier. If the verdict was RL and the reward is `None`,
`NaN` or absent from the tuple, the classification is wrong — go back to step 2 rather than
patching the smoke command. If the verdict was IL and L2 passes with a dense multi-term
reward, note `classifier_override_candidate: true` in `history.md` but do not auto-flip.

## Rules that hold for every tier

- **Headless.** No `render()`, no `render_mode="human"`, no `--gui`, no X11. Set
  `has_renderer=False` / `render_mode=None` / the benchmark's equivalent explicitly.
- **Bounded.** A fixed step count, then a printed `Lx OK` and exit 0. Never `while True`.
- **No side effects.** No dataset or checkpoint download, no license prompt, no writes outside
  `/tmp`. Clean up whatever was written, pass or fail.
- **Seeded** where the API allows it.
- Reject any candidate snippet from `examples/tutorials/` whose first 15 lines contain
  `render()` or `while True`. Those exist to be watched, not to be run in CI.

## Picking the env-build expression

Use the benchmark's **plain environment factory**, not its imitation, evaluation or
policy-server wrapper. The wrapper pulls in a dataset, a checkpoint or a license gate and the
smoke test then measures the download.

| Family | Build | Not |
|---|---|---|
| LIBERO / RoboCasa | `robosuite.make(task, has_renderer=False, has_offscreen_renderer=False, use_camera_obs=False)` | the task-suite loader, which needs BDDL and the dataset |
| ManiSkill | `gym.make('PickCube-v1', render_mode=None)` | the demo replay scripts |
| loco-mujoco | `RLFactory.make('UnitreeH1')` | `ImitationFactory`, which downloads from HuggingFace |
| RoboTwin | the plain task constructor with rendering disabled | the policy evaluator |

For the action: prefer `env.action_space.sample()`; fall back to
`np.random.randn(env.info.action_space.shape[0])` for custom space interfaces. Avoid
`np.zeros(dim)` — on an environment that clips, zero is a no-op and L2's reward is then
constant and uninformative.

Back the snippet with something the repo already runs: search its own `tests/` for a
`reset` → `step` pattern with no dataset import. If one exists, that pattern is proven.

## Dependencies

Insert above the `# {{EXTRA_PIP_INSTALLS}}` marker in `docker/Dockerfile`, and nothing else.

```dockerfile
# msgpack can pull a numpy that satisfies itself and breaks the benchmark's pin,
# so capture the version that is already installed and put it back afterwards.
RUN python -c "import numpy; print(numpy.__version__)" > /tmp/np.v 2>/dev/null || true
RUN uv pip install "policy-websocket @ git+https://github.com/YufengJin/policy_websocket.git@<40-char-sha>"
RUN _NP=$(cat /tmp/np.v 2>/dev/null) && if [ -n "$_NP" ]; then \
        uv pip install --force-reinstall "numpy==$_NP" --index-strategy unsafe-best-match; \
    fi && rm -f /tmp/np.v
```

The SHA is not optional. A bare git URL tracking a branch is a promise that some later image
build changes protocol in the middle of an experiment. `git rev-parse HEAD` in a checkout that
has been tested gives the value.

`pip install policy-websocket` from PyPI installs a **different, incompatible** protocol that
reports the same version string; `from policy_websocket import ResetOnInitPolicy` fails at
import and the two wire formats are otherwise indistinguishable at runtime.

## L1 and L2

```bash
docker compose -f docker/docker-compose.headless.yaml exec -T <service> python - <<'PY'
import numpy as np
env = <make_expr>
env.reset(seed=0)
reward = None
for _ in range(10):
    out = env.step(env.action_space.sample())
    reward = out[1]
print("L1 OK")
assert reward is not None and np.isfinite(float(reward)), f"reward is {reward!r}"
print(f"L2 OK: reward={float(reward)}")
PY
```

Capture the exit code. Both tiers come out of one invocation because L2 is one assertion on
top of L1's loop, and splitting them doubles the environment construction cost.

## L3 — the whole path

```bash
CTR="<service>"
COMPOSE="docker compose -f docker/docker-compose.headless.yaml"

# 1. the stub policy server, built from the spec, in the background
$COMPOSE exec -d -T $CTR python tests/stub_policy_server.py \
    --spec .nautilus/benchmark-spec.json --port 8000 --pid-file /tmp/stub.pid

# 2. wait for readiness. /readyz is answered only once the policy is loaded, and
#    unlike a bare TCP connect it does not leave a failed-handshake traceback in
#    the server's log for whoever reads it next.
$COMPOSE exec -T $CTR python - <<'PY'
import sys, time, urllib.request
for _ in range(60):
    try:
        if urllib.request.urlopen("http://127.0.0.1:8000/readyz", timeout=1).status == 200:
            sys.exit(0)
    except Exception:
        time.sleep(0.5)
sys.exit("stub policy server did not become ready within 30s")
PY

# 3. one episode, end to end
$COMPOSE exec -T $CTR python scripts/run_eval.py \
    --policy-addr 127.0.0.1:8000 --episodes 1 --max-steps 50 --log-dir /tmp/smoke

# 4. stop the stub. Only this pid: nothing else in the container is ours.
$COMPOSE exec -T $CTR sh -c 'kill "$(cat /tmp/stub.pid)" 2>/dev/null || true'
```

L3 passes when step 3 exits 0 **and** `/tmp/smoke/eval/*/results.json` exists with
`"episodes": 1`. The success rate is irrelevant — the policy is random.

L3 is not a thin wrapper over L1. Between them lie the handshake, the camera rename, the
resize, the vertical flip, the state width check, chunk merging, the action-dimension guard,
the success predicate and the results file. Every one of those can be wrong while L1 passes.

## When a tier fails

| Symptom | Cause | Fix |
|---|---|---|
| `ConnectionRefused` at step 3 | the stub died at import, or port mismatch | read the stub's own output; the port is 8000 |
| `SCHEMA_MISMATCH: ... expected (256,256,3) ... got (128,128,3)` | the spec's `shape` is not what the environment renders | fix the spec, not the client |
| `SCHEMA_MISMATCH` naming `origin` or `layout` | same, for the axis order or the row origin | re-run the origin probe in `spec-schema.md` |
| `NotImplementedError: {{MAKE_ENV}}` | a REQUIRED slot was left unfilled | fill it; the message names which |
| `policy returns N-D actions, this benchmark takes M-D` | the spec's action `dim` disagrees with the environment | re-read `env.action_space`; `--allow-action-dim-mismatch` is for wire tests only and its success rate means nothing |
| `ImportError: policy_websocket` | the Dockerfile lines went in below the marker, or the image was not rebuilt | re-check the marker, rebuild |
| `libEGL.so.1: cannot open shared object file`, Vulkan ICD errors | the image lacks a rendering dependency | this is `dockerize-repo`'s territory — report it, do not patch `docker/` here |
| L1 fails on import | the editable install is broken | also `dockerize-repo`'s; do not regenerate `docker/` from here |

When a failure is genuinely in the environment rather than in what this skill generated,
report it and stop. Do not silently edit `docker/` to make a tier pass — that moves the defect
somewhere nobody is looking for it, and the image that ships is then not the image that was
tested.
