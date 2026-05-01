---
ts_id: TS-033
slug: il-obs-fallback-robosuite
title: IL template's env.get_observation() / env.observation fallback breaks robosuite-derived envs
applies_to_tasks: [T08-il-templates, T12-smoke-l2, T13-smoke-l3]
symptom_signatures:
  - regex: 'AttributeError.*get_observation'
  - regex: 'AttributeError.*has no attribute .observation'
  - regex: 'env\.get_observation\(\) if hasattr'
severity: hard-fail
---

# TS-033: IL template's env.get_observation fallback breaks robosuite envs

## Symptom
The agent renders `scripts/run_demo.py` / `scripts/run_eval.py` from
`templates/benchmark-generator/scripts/run_*.py.template`, then fails inside
the per-step loop with one of:

```
AttributeError: 'PickPlace...' object has no attribute 'get_observation'
AttributeError: 'PickPlace...' object has no attribute 'observation'
```

Triggers on every robosuite-derived benchmark (robocasa, robomimic, mimicgen,
LIBERO, ALOHA-via-robosuite, …) — i.e. anywhere `env.step()` returns the obs
in its tuple instead of letting you fetch it after the fact.

## Root cause
Original template line:

```python
obs = env.get_observation() if hasattr(env, "get_observation") else env.observation
```

Both branches assume an idempotent obs fetch API. Gymnasium envs don't
generally expose either; robosuite envs definitely don't. The fetched
observation is the one **already returned by `env.reset()` / `env.step()`** —
the template was throwing it away (see the `_obs, reward, ...` unpacking
where `_obs` was unused) and re-fetching from a non-existent attribute.

## Fix
Track `obs` across `reset()` → `step()` instead of re-fetching:

```python
# After reset — gymnasium returns (obs, info); gym 0.21 / robosuite returns obs directly.
try:
    reset_out = env.reset(seed=...)
except TypeError:
    reset_out = env.reset()
obs = reset_out[0] if isinstance(reset_out, tuple) and len(reset_out) == 2 else reset_out

# In the per-step loop:
for i in range(N):
    action = policy.infer(obs)["actions"]
    step_out = env.step(action)
    if len(step_out) == 5:
        obs, reward, terminated, truncated, info = step_out
        done = terminated or truncated
    else:
        obs, reward, done, info = step_out
    # `obs` is now the post-step observation; don't re-fetch
```

## Implementation
Already enforced (2026-04-30) in:
- `templates/benchmark-generator/scripts/run_demo.py.template`
- `templates/benchmark-generator/scripts/run_eval.py.il.template`

The RL template (`run_eval.py.rl.template`) uses sb3 / hydra and is unaffected.

## Cross-references
- bugs.md: P1 #3
- bug-logs/01-robocasa.md (case 1b agent's manual workaround)
