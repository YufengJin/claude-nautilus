# Smoke tests

Read this before step 5 (*Dependencies*) and step 6.

Tiers run cheapest first, and each has to produce a captured exit code.

| Tier | Runs for | Proves | Budget | Failure |
|---|---|---|---|---|
| L1 | every benchmark | `make → reset → 10 × step` | < 30 s | fatal |
| L2 | every benchmark | `step` returns a finite numeric reward | < 30 s | fatal for RL, warning for IL |
| L3 | IL | the stub server stays up and one `run_eval.py` episode against it exits 0 | < 120 s | fatal |
| L3_RL | RL | every delivered algorithm trains, as `rl-benchmarks.md` requires | < 180 s per algorithm | warning — see `rl-benchmarks.md` |

L2 is the reverse-check on the classifier. If the verdict was RL and the reward is `None`,
`NaN` or absent from the tuple, go back to step 2 and leave the smoke command as it is. If
the verdict was IL and L2 passes with a dense multi-term reward, note
`classifier_override_candidate: true` in `history.md` but do not auto-flip.

## Rules that hold for every tier

- **Headless.** No `render()`, no `render_mode="human"`, no `--gui`, no X11. Set
  `has_renderer=False` / `render_mode=None` / the benchmark's equivalent explicitly.
- **Bounded.** A fixed step count, then a printed `Lx OK` and exit 0. Never `while True`.
- **No side effects.** No dataset or checkpoint download, no license prompt, no writes outside
  `/tmp`. Clean up whatever was written, pass or fail.
- **Seeded** where the API allows it.
- **Started and stable.** `/tmp/entrypoint_done` exists in the container before the first tier,
  and `uv pip freeze` is identical before the first tier and after the last, so every result
  belongs to the same versions.
- **The environment alone.** L1 and L2 build it through the benchmark's plain factory, not its
  imitation, evaluation or policy-server wrapper, so they measure the environment. A
  `reset` → `step` pattern in the repo's own `tests/` is the best evidence for the expression.
- **Real actions.** The ten actions are sampled, not constant, and they change at least one
  declared state key (an image, if it declares no state) between reset and the last step;
  print both. Without motion, L2's reward says nothing.

## Dependencies

Step 5 says where the edit goes; make no other. The install is one line of this form; RL puts
its own requirements in it:

```dockerfile
RUN uv pip install "policy-websocket @ git+https://github.com/YufengJin/policy_websocket.git@<40-char-sha>" --index-strategy unsafe-best-match
```

`policy-websocket` comes from its git repository at a full commit, never from PyPI or a
branch, so a rebuild installs the same protocol code. The test of that commit is L3, passed in
the image that holds it. A tree that already vendors `docker/wheels/policy_websocket-*.whl`
installs that file by path instead; record its SHA-256 in `history.md`.

After the edit, before the rebuild, this prints no `[FAIL]` or `[warn]` line that it did not
print before the edit:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/dockerize-repo/scripts/check_rendered.py" <repo>
```

After the rebuild, these must hold in the running container:

- IL: `importlib.metadata.distribution("policy-websocket").read_text("direct_url.json")` names
  that repository and its `commit_id` is that SHA, or it names that wheel file.
- `numpy`, and every other package the benchmark declares or pins, has the version it had
  before the edit. Compare `uv pip freeze` from before the edit and after the rebuild.
- If that comparison shows a new GPU compute library, whatever `dockerize-repo`'s *Compute*
  check then makes due again holds. Run its smoke test with only `--container <name>`.

## L1 and L2

```bash
docker compose -p <slug> -f docker/docker-compose.headless.yaml exec -T <service> python - <<'PY'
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

Capture the exit code. Both tiers come out of one invocation; add the prints *Real actions*
asks for.

## L3 — the whole path

```bash
CTR="<service>"
COMPOSE="docker compose -p <slug> -f docker/docker-compose.headless.yaml"

# 1. the stub policy server, built from the spec, in the background
$COMPOSE exec -d -T $CTR sh -c 'rm -f /tmp/stub.pid; exec python tests/stub_policy_server.py \
    --spec .nautilus/benchmark-spec.json --port 8000 --pid-file /tmp/stub.pid > /tmp/stub.log 2>&1'

# 2. wait for readiness: /readyz returns 200 only once the policy is loaded.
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

# 3. one episode, end to end. --episodes is per task, so --max-tasks 1 makes it one.
$COMPOSE exec -T $CTR python scripts/run_eval.py --policy-addr 127.0.0.1:8000 \
    --max-tasks 1 --episodes 1 --max-steps 50 --log-dir /tmp/smoke

# 4. stop the stub. The container shares the host's PIDs, so signal that pid only while it
#    is still the stub. Exit 0 means the stub stayed up until now. Run this pass or fail.
$COMPOSE exec -T $CTR sh -c 'pid=$(cat /tmp/stub.pid) &&
    grep -q stub_policy_server.py "/proc/$pid/cmdline" && kill "$pid"'
```

L3 passes when steps 3 and 4 exit 0 **and** the `results.json` on that run's own `results`
line has all of:

- `"episodes": 1`, from a run whose `policy` line names `stub:<benchmark_name>`, so the server
  that answered was this stub;
- `"action_dim_mismatch_allowed": false`, because `--allow-action-dim-mismatch` runs measure
  only the wire;
- one `per_episode` record with `steps` of at least 1 and no `error`. An exception in the
  environment is recorded there, and the run still exits 0.

The success rate is irrelevant: the policy is random. L3 asserts that the handshake completes,
that each camera the stub asks for (at most one per `primary`, `wrist` and `secondary` role)
has its declared shape and dtype, that each state key has its declared width, that the
environment accepts actions of the declared width, and that chunks are requested and executed.
The *Acceptance* checks in `spec-schema.md` cover what it cannot detect: a false `origin`,
`color`, slot order or unit, the remaining cameras, and a `layout` that fits the shape.
