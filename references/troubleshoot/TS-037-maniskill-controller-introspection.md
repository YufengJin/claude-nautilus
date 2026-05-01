---
ts_id: TS-037
slug: maniskill-controller-introspection
title: capture_spec.py controller field is <UNKNOWN> on ManiSkill (only handles robosuite)
applies_to_tasks: [T15-spec-capture]
symptom_signatures:
  - regex: 'action_spec.*controller.*<UNKNOWN>'
  - regex: 'maniskill.*controller.*<UNKNOWN>'
  - regex: 'CombinedController.*hand-typed|manually filled'
severity: warn
---

# TS-037: capture_spec controller introspection misses ManiSkill

## Symptom
`scripts/benchmark-generator/capture_spec.py --benchmark-name maniskill ...`
produces a JSON whose `action_spec.controller` is `"<UNKNOWN>"` and whose
`action_spec.components` is empty (or filled with `<UNKNOWN>`). The agent
has to hand-type a value like:
```
"controller": "CombinedController(arm=PDJointPosController, gripper=PDJointPosMimicController)",
"components": ["arm_0", ..., "arm_6", "gripper"]
```

## Root cause
The original introspection block only knew two robosuite shapes:
1. **legacy robosuite**: `env.robots[0].controller.<name|control_type|input_type>`
2. **robosuite ≥ 1.5**: `env.robots[0].composite_controller.part_controllers`
   (an OrderedDict-like mapping part-name → sub-controller)

ManiSkill uses neither — there is no `env.robots`. Instead:
- `env.agent` is the robot wrapper.
- `env.agent.controller` is a CombinedController-like dispatcher.
- `env.agent.controller.controllers` is the dict mapping
  `"arm"` / `"gripper"` / `"base"` / `"torso"` → sub-controller instance.

Each sub-controller exposes its joint count via `control_dim` (modern path)
or `action_space.shape[0]` (older path).

## Fix
Add a third branch after the two robosuite branches in
`capture_spec.py`. Only fire if branches 1+2 left `controller` as
`<UNKNOWN>` (so we don't disturb robosuite envs that already worked):

```python
if controller == "<UNKNOWN>":
    try:
        agent = getattr(env, "agent", None)
        ms_ctrl = getattr(agent, "controller", None) if agent is not None else None
        ms_parts = getattr(ms_ctrl, "controllers", None) if ms_ctrl is not None else None
        if ms_parts:
            ordered_keys = [p for p in PART_ORDER if p in ms_parts]
            ordered_keys += [p for p in ms_parts if p not in PART_ORDER]
            pieces, comps = [], []
            for pname in ordered_keys:
                pc = ms_parts[pname]
                pcname = type(pc).__name__
                pieces.append(f"{pname}={pcname}")
                cd = int(getattr(pc, "control_dim", 0) or 0)
                if cd == 0:
                    aspace = getattr(pc, "action_space", None)
                    cd = int(getattr(aspace, "shape", [0])[0]) if aspace else 0
                if cd > 0:
                    if cd == 1: comps.append(pname)
                    else: comps.extend([f"{pname}_{i}" for i in range(cd)])
            if pieces:
                controller = "CombinedController(" + ", ".join(pieces) + ")"
            if comps:
                components_from_composite = comps
    except Exception:
        pass
```

Use `PART_ORDER` (extended with `arm`, `gripper`, `base`, `torso`) to keep
component naming reproducible across runs. Fall back to dict order for
unknown parts.

## Implementation
Already enforced (2026-04-30) in:
- `scripts/benchmark-generator/capture_spec.py` (after the two robosuite branches)

Fixture-tested with a stub env producing
`CombinedController(arm=PDJointPosController, gripper=PDJointPosMimicController)`
and `components = ['arm_0', ..., 'arm_6', 'gripper']`.

## Cross-references
- bugs.md: P2 #7
- bug-logs/01-maniskill3.md (case 1a benchmark-generator's manual override)
- TS-036 (maniskill regex sibling — also fixed in same session)
