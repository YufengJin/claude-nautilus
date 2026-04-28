# Obs / Action Mapping Guide

How the renderer turns a `(benchmark_spec, model_spec)` pair into a
correct `prepare_obs_from_<bench>` and `postprocess_action_for_env`.
Read this when:

- A `<UNHANDLED>` or `<UNKNOWN>` shows up in a benchmark spec and you
  need to know whether it's safe to ignore.
- The generator emitted code that compiles but produces wrong actions
  at runtime — this guide tells you which spec field to fix.

## Obs mapping decision tree

```
For each model.expected_obs key:
    by kind:
        image_primary -> bench.obs_spec[kind=image_primary][0]
                         apply flipud+fliplr if "upside-down" in notes
        image_wrist   -> bench.obs_spec[kind=image_wrist][0]
                         apply flipud+fliplr if notes say so
        proprio_state -> concat[
                             bench[proprio_pos],
                             axisangle(bench[proprio_quat]),
                             bench[proprio_gripper]
                         ].astype(float64)
                         (8-D state — robosuite layout)
        task_text     -> raw_obs.get("task_description",
                                      raw_obs.get("language_instruction",""))
        scalar / image_other / depth / pointcloud / segmentation
                      -> NOT WIRED IN v1; renderer leaves the model key
                         missing and you see a KeyError at first inference
```

Add a benchmark-spec note like `notes: "depth in millimeters"` to
document semantics; the renderer doesn't read that yet, but
`history.md` includes the notes verbatim so future generations know.

## Action postprocess decision

```
model_g = model_spec.action_output.gripper_convention
bench_g = bench_spec.action_spec.gripper_convention   # same across all compatible benchmarks (renderer enforces)

needs_normalize = (model_g.open in [0,1]) and (model_g.close in [0,1])
post_open = 2*model_g.open - 1 if needs_normalize else model_g.open

needs_invert = sign(post_open) != sign(bench_g.open)

emit:
    if needs_normalize: action = _normalize_gripper_01_to_pm1(action, binarize, idx)
    if needs_invert:    action = _invert_gripper(action, idx)
```

`idx` defaults to the last action dim (`-1`). Override via
`bench_g.index` when the gripper is not the trailing component (rare —
robosuite OSC_POSE puts it at index 6 of a 7-D action, which is `-1`).

## Worked examples

### OpenVLA → LIBERO / RoboCasa

- model_g = `{open: 1, close: 0, binary: true}` (model normalizes [0,1])
- bench_g = `{open: -1, close: 1, binary: true, index: 6}`
- `needs_normalize = True` (both endpoints in [0,1])
- `post_open = 2*1 - 1 = 1`, `sign(1) != sign(-1)` → `needs_invert = True`
- Emitted: `normalize(idx=6) ; invert(idx=6)` ← matches gold-standard
  `vla-scripts/policy_server.py` exactly.

### Diffusion Policy → robosuite (training-time normalization)

- model_g = `{open: 1, close: -1, binary: true}` (already in [-1,1])
- bench_g = `{open: -1, close: 1, binary: true}` (robosuite OSC)
- `needs_normalize = False` (1 not in [0,1])
- `post_open = 1`, signs differ → `needs_invert = True`
- Emitted: `invert(idx=-1)` only.

### LeRobot ACT → robosuite

- model_g = `{open: -1, close: 1}` (lerobot follows robosuite)
- bench_g = `{open: -1, close: 1}`
- Both flags off → emitted: `# Conventions already match — no
  transform needed.`

## What to do when the renderer refuses

| Failure | Cause | Fix |
|---------|-------|-----|
| `Compatible benchmarks disagree on gripper_convention` | Two benchmark specs claim different conventions but you marked them `compatible` together. | Re-capture the offending one (it likely had a stale controller assumption); or split into two `<model>.json` entries with single-benchmark compatibility lists and render twice. |
| `compatible benchmark X has no registry entry` | The model spec lists `X` but `~/.claude/skills/benchmark-env-generator/registry/X.json` does not exist. | Run benchmark-env-generator on the X repo first (its L1 smoke test will populate the registry). |
| `refusing to render from draft spec` | You passed `<name>.draft.json` to render. | Review and edit the draft, fill every `<UNKNOWN>` and `<UNKNOWN_*>`, then `mv <name>.draft.json <name>.json`. |
| `Unresolved placeholders` | A template placeholder is not in the renderer's substitution map (likely a template edit got out of sync). | Add the missing key to `subs` in `render_policy_server.py` or revert the template edit. |

## Extending v1

- **More obs kinds** (depth, pointcloud, segmentation): add a new branch
  in `_gen_prepare_block` that reads the kind, picks the matching
  benchmark key, applies dtype/shape conversion, and writes it under
  the model's expected key. Add a corresponding `kind` enum in both
  registry schemas.
- **Per-benchmark postprocess**: replace the single `postprocess_action_for_env`
  with `postprocess_for_<bench>(action)` blocks and dispatch from
  `infer()` based on which `prepare_obs_from_<bench>` was used. The
  detection result already tells you which one — store it on `self`.
- **Non-gym inference signatures**: if `inference_entry.callable`'s
  signature is `(model_obs, cfg)` instead of `(cfg, *helpers, obs)`,
  add an `inference_call_template` field to the model spec that the
  renderer plugs in literally. Keep the default for OpenVLA-style.
