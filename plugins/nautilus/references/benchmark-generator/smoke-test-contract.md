# Smoke Test Contract

Step 6 runs after the image builds and the container is up. It proves the runtime is not just importable but actually exercising the critical path. **Four tiers, ordered from fastest to strongest. The L3 tier is category-dependent (L3_IL or L3_RL).**

## Tier layout

| Tier | Who runs it | What it proves | Budget | Failure is fatal? |
|------|-------------|----------------|--------|-------------------|
| **L1** | Every Category | `make → reset → step ×10` succeeds | < 30 s | Yes — do not ship |
| **L2** | Every Category | `env.step` returns a finite numeric `reward` | < 30 s | Yes for RL Category; Warning for IL |
| **L3_IL** | **IL only** | `tests/test_random_policy_server.py` + `scripts/run_demo.py --num_resets 1` + `scripts/run_eval.py --num_rollouts 1 --no_save_video` all return 0 | < 90 s | Yes — proves the WebSocket eval pipeline is wired |
| **L3_RL** | **RL only** | `scripts/train_rl_policy.py --algo <first> total_timesteps=5000` completes | < 120 s | Warning only (Step 7 doc records FAIL + tail, image still ships) |

## Why four tiers

- **L1** is the existing "headless sanity" — catches broken imports, missing deps, wrong mount path.
- **L2** is **the reverse-check on the classifier**. If the skill labeled the repo RL but L2 fails (reward is `None` / `NaN` / missing from the tuple), the classifier is wrong — re-probe or reclassify as IL. If labeled IL but L2 passes with a dense shaped reward, that is a hint the repo is RL-capable; record in `history.md` as `classifier_override_candidate: true` but do not auto-flip.
- **L3_IL** proves the **eval protocol itself** (not the env, which L1 already covered). `run_eval.py` and `run_demo.py` are WebSocket clients — they are useless without a server to talk to. Shipping the pair without verifying the wire protocol means the user's first real eval attempt is also the first time anyone confirmed the action-dim handshake, obs serialization, imageio pipeline, and `--no_save_video` flag work together. That is unacceptable risk for a "shippable" image.
- **L3_RL** proves the *training* code is wired end-to-end. A repo with `PPOJax` that jit-compiles but hard-errors at the first loss backward is worse than useless; L3_RL catches that in under two minutes.

## Contract (all tiers)

| Criterion | Rule |
|-----------|------|
| No side effects | No HuggingFace / S3 downloads, no license acceptance, no persistent file writes outside `/tmp` (L3_RL may write a small checkpoint to `/tmp/smoke_ckpt/`; L3_IL writes exactly one MP4 to `/tmp/smoke_demo/**/`). Writes must be cleaned up after the tier regardless of pass/fail. |
| Headless | No `env.render()`, no GUI, no `--gui` flag on any client. L3_IL explicitly forbids `--gui` and requires `--no_save_video` on `run_eval.py`. Explicit `render_mode=None` / `has_renderer=False` / equivalent on the env constructor. |
| Finite termination | Exactly N steps (L1: 10, L3_IL: 1 rollout + 1 reset, L3_RL: 1000–5000 timesteps), print `Lx OK`, exit 0. Never `while True`. |
| Deterministic where possible | `env.reset(seed=0)` when the API supports it. L3_RL uses a fixed wandb-off mode. L3_IL accepts non-determinism from the random server — the test asserts *completion*, not reward. |
| Budget | L1 < 30 s, L2 < 30 s, L3_IL < 90 s, L3_RL < 120 s on a single NVIDIA L4 / RTX 3060 class GPU. |

## Selection rules

### `SMOKE_ENV_BUILD` (L1 / L2)

Pick the benchmark's **plain-env factory**, not the Imitation / Eval / Policy-server client.

- loco-mujoco → `RLFactory.make('UnitreeH1')`, **not** `ImitationFactory`
- LIBERO / robocasa → `robosuite.make(task, has_renderer=False, has_offscreen_renderer=False, use_camera_obs=False)`
- ManiSkill → `gym.make('PickCube-v1', render_mode=None)`
- RoboTwin → plain env constructor, not the policy evaluator

### `SMOKE_ACTION_EXPR` (L1 / L2 / L3)

In order of preference:

1. `env.action_space.sample()` — standard gym/gymnasium
2. `np.random.randn(env.info.action_space.shape[0])` — custom Space interface (loco-mujoco)
3. `np.zeros(env.action_dim)` — robosuite (but see anti-patterns; zero action can be a no-op on clipped envs)

### L3_IL command (IL Category)

Three-step sequence — all inside `<container>`, all headless:

```bash
# 3a. Start the generated random-policy server in the background.
docker exec -d <container> python tests/test_random_policy_server.py --port 8765

# 3b. Wait for the port to listen (≤ 3 s). Use python stdlib — `ss` / `nc`
#     are not installed in minimal cuda:*-runtime bases.
docker exec <container> python -c "
import socket, sys, time
for _ in range(30):
    s = socket.socket()
    try:
        s.connect(('localhost', 8765)); s.close(); sys.exit(0)
    except (ConnectionRefusedError, OSError):
        s.close(); time.sleep(0.2)
sys.exit('server did not start within 6s')
"

# 3c. One reset each of demo + eval against that server. No --gui, no video writes
#     for eval (keep the test fast). Demo writes exactly one MP4 to prove the
#     video pipeline works; L3_IL fails if the MP4 is missing or 0 bytes.
docker exec <container> python scripts/run_demo.py \
    --policy_server_addr localhost:8765 \
    --{{TASK_FLAG}} {{TASK_EXAMPLE}} --num_resets 1 --demo_log_dir /tmp/smoke_demo

docker exec <container> python scripts/run_eval.py \
    --policy_server_addr localhost:8765 \
    --{{TASK_FLAG}} {{TASK_EXAMPLE}} --num_rollouts 1 --no_save_video --log_dir /tmp/smoke_eval

# 3d. Cleanup — prefer PID file (clean kill), fall back to pkill for legacy renders.
docker exec <container> sh -c 'kill "$(cat /tmp/policy_server_8765.pid 2>/dev/null)" 2>/dev/null || pkill -f test_random_policy_server'
```

L3_IL passes when **both** `run_demo` and `run_eval` exit 0 **and** exactly one `.mp4` exists under `/tmp/smoke_demo/**/`. Print `L3_IL OK`.

The random-policy client that the server advertises MUST have `action_dim` equal to the env's action dim, or `run_eval.py`'s guard raises `ValueError: server returned X, expected Y`. This is a feature — a silent mismatch would produce successful-looking rollouts with garbage actions.

### L3_RL command (RL Category)

```bash
python scripts/train_rl_policy.py \
  --algo <first_from_RL_ALGO_LIST> \
  experiment.total_timesteps=5000 \
  experiment.num_envs=8 \
  experiment.num_steps=16 \
  experiment.debug=true \
  wandb=null
```

Overrides cap the training to a single rollout round on CPU or tiny GPU. Keep `num_envs` small for L3_RL (some JAX backends allocate per-env buffers eagerly). For sb3 flavor, use `--total_timesteps 5000 --n_envs 4`.

## Validation sources

Every generated smoke test must be backed by a pattern that already exists in the target repo's tests. `grep tests/` for `env.reset() ... env.step(...)` without dataset imports; if the pattern exists, snippet is proven. For loco-mujoco, `tests/test_task_factories.py:55-57` is the validation source for `RLFactory.make(...)`.

## Anti-patterns (observed)

- Using `examples/tutorials/*.py` blindly — they often call `env.render()` in a `while True` loop, or require a dataset. Reject if first 15 lines contain `render()` or `while True`.
- `env.step(np.zeros(action_dim))` on envs with bounded clipping that makes zero a no-op — L2 `reward` will be constant and uninformative. Use `.sample()` or `randn`.
- Putting smoke tests inside `docker/entrypoint.sh` — would block container start; keep smoke tests as post-`up` `docker exec` steps run explicitly.
- **IL: skipping L3_IL because "run_demo/run_eval are just thin wrappers"** — they are NOT thin; they handle msgpack serialization, action_dim handshake, imageio video writing, signal handlers, eval log formatting. Any of those can silently break while L1/L2 still pass. Do not skip.
- **IL: running L3_IL with `--gui` or without `--no_save_video`** — L3_IL must be headless and bounded; `--gui` requires X11 and `save_video` on every rollout balloons the budget past 90 s.
- **IL: shipping a test server whose `action_dim` differs from the env** — the client-side guard will reject every connection with `ValueError`. Pick `{{ACTION_DIM}}` from the env's `action_space.shape[0]` at generation time.
- Running L3_RL with `total_timesteps` large enough to allocate a replay buffer that OOMs — 5000 steps × 8 envs × continuous action space is the ceiling for smoke.
- Treating L3_RL failure as image-invalid. L3_RL failure = "training code has a bug" — record it, ship the image, tell the user in `history.md`. L3_IL is **different**: a failure here means eval is broken, do not ship.

## Reporting into history.md

Step 7 pulls the stdout tail of each tier (last 5 lines) and formats as:

```markdown
| Tier | Status | Last output |
|------|--------|-------------|
| L1   | ✅ OK  | `smoke test OK` |
| L2   | ✅ OK  | `L2 OK: reward=-0.0123 (finite, float32)` |
| L3_IL | ✅ OK | `run_demo: 1 reset, 1 mp4 (220KB) / run_eval: 1 rollout, success_rate=0%` |
| L3_RL | ⚠️ FAIL | `RuntimeError: jit cache miss during backward pass` |
```

Exactly one of `L3_IL` / `L3_RL` appears per row depending on classifier output. Both being absent signals the classifier was skipped, which is a doc-generation bug.

Even a FAIL tier goes into the doc — silent omission is worse than a visible failure.
