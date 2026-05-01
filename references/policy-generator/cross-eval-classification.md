# Cross-eval classification (reserved for future cross-eval feature)

> **NOT invoked by current `policy-generator`.** This file is reference material
> preserved for a planned `/nautilus:cross-eval policy=A benchmark=B` slash
> command. The standalone `policy-generator` produces a benchmark-agnostic
> `scripts/policy_server_naive.py`; per-benchmark adaptation lives here for
> the moment.
>
> When cross-eval lands, this file will be moved into a dedicated agent or
> CLI script. Until then the logic exists in two places:
>
> - This document (English narrative + pseudo-code) — the contract.
> - `scripts/policy-generator/match_benchmarks.py` — runnable CLI that
>   implements buckets 1–6 below. Currently uncalled at runtime.

---

## Goal

Given a `policy-spec.json` that the standalone policy-generator wrote, plus the
read-only MCP benchmark registry, classify every verified benchmark into one of
three buckets — so the user can pick which benchmark(s) to bind a per-benchmark
policy server to.

Decision is **per benchmark**, not "best match". The user may opt into multiple
buckets (e.g. one `native` benchmark for primary eval + one
`compatible_zero_shot` for transfer testing).

---

## 3 buckets

| Bucket | Required signals | Default selected? | User-facing message |
|---|---|---|---|
| `native` | (a) action_dim match, (b) `image_primary` obs key, (c) `released_checkpoints[*].benchmark == <name>` exists in policy spec | ✓ — auto-included | "policy ships a checkpoint trained on this benchmark — full success expected" |
| `compatible_zero_shot` | (a) + (b) hold, **but** policy has no released checkpoint tagged with this benchmark | ☐ — user opt-in only | warn "wire protocol works; no published checkpoint trained on this benchmark — success rate likely 0; run if you want to test transfer" |
| `incompatible_action` | (a) fails (action_dim mismatch) **or** (b) fails (no `image_primary`) | ☐ — user opt-in only | strong warn "action_dim mismatch ({{policy_dim}} vs {{bench_dim}}) — server will accept obs but its emitted action will be the wrong shape; run only if you want to verify the wire protocol shape" |

**Hard rule signals** (action_dim match + image_primary present) are still the
underlying gate; they distinguish `incompatible_action` from the other two. The
historical "controller match" hard rule is **demoted to a soft mismatch** —
the renderer's `_postprocess_for_<bench>` already handles cross-controller
diffs, and forcing equality blocks legitimate compositions like LIBERO
(OSC_POSE) ↔ ManiSkill (PD_EE).

---

## MCP read pattern

```python
benchmarks = mcp__plugin_nautilus_nautilus__list_benchmarks({"status": "verified"})
specs = {}
for b in benchmarks["benchmarks"]:
    s = mcp__plugin_nautilus_nautilus__get_benchmark_spec({"name": b["name"]})
    if s["found"]:
        specs[b["name"]] = s["spec"]
```

Registry access stays read-only (CLAUDE.md hard constraint #3); this pattern
remains identical whether invoked from the future cross-eval agent or from a
CLI.

---

## Native checkpoint detection (alias map + per-checkpoint dim)

Many policies label their checkpoints by **hardware platform** (aloha, droid,
ur5e, panda) but the MCP benchmark registry uses the **simulator repo name**
(act = ALOHA sim, robocasa = robosuite mobile, etc.). The alias map below
bridges that gap.

```python
BENCH_ALIASES = {
    "act":      ["act", "aloha", "alohav2"],
    "robocasa": ["robocasa"],
    "libero":   ["libero", "libero_spatial", "libero_object", "libero_goal", "libero_10"],
    "maniskill":["maniskill", "mani_skill", "mani-skill"],
    "robotwin": ["robotwin"],
    # Add more as new benchmark/policy combinations land.
}


def _claims_benchmark(ck, bench_name):
    """Does this released_checkpoint target the given benchmark?

    Match priority:
      1. Explicit ck["benchmark"] == bench_name.
      2. Explicit ck["benchmark"] is a known alias of bench_name.
      3. Any alias of bench_name appears as a word in ck["url"] or ck["name"].
    """
    aliases = set(BENCH_ALIASES.get(bench_name, [bench_name]))
    if ck.get("benchmark") in aliases:
        return True
    blob = (ck.get("url", "") + " " + ck.get("name", "")).lower()
    tokens = set(blob.replace("/", " ").replace("-", " ").replace("_", " ").split())
    return bool(aliases & tokens)


def _checkpoint_dim_matches(ck, bench_action_dim):
    """If checkpoint specifies action_dim, it must equal benchmark's. If
    unspecified, fall back to the policy spec's global action_output.shape[-1]
    (caller's decision)."""
    ck_dim = ck.get("action_dim")
    if ck_dim is None:
        return None  # caller falls back to global policy action_dim
    return int(ck_dim) == int(bench_action_dim)
```

If the policy spec has empty `released_checkpoints`, **no** benchmark is
`native` — every match is at best `compatible_zero_shot`. This is a strong
hint to fill `released_checkpoints` in the spec before promoting.

---

## Classifier (per-checkpoint dim + zero-shot transfer aware)

```python
def classify(policy_spec, bench_name, bench_spec):
    """3-bucket classifier supporting multi-head policies.

    Decision order:
      1. No `image_primary` in benchmark obs            → incompatible_action.
      2. Any ckpt that *claims* this bench AND emits its dim → native.
      3. Any ckpt that *emits* this bench's dim (without claiming) → compatible_zero_shot.
         (e.g. ALOHA-14d ckpt zero-shot transferred to RoboTwin-14d env)
      4. Policy's default dim matches AND some ckpt claims this bench → native.
      5. Policy's default dim matches AND no claiming ckpt → compatible_zero_shot.
      6. Otherwise (no dim match in any ckpt and default also wrong) → incompatible_action.
    """
    policy_dim_default = (policy_spec["action_output"]["shape"] or [0])[-1]
    bench_dim = (bench_spec["action_spec"]["shape"] or [0])[-1]
    has_primary_image = any(
        isinstance(v, dict) and v.get("kind") == "image_primary"
        for v in (bench_spec.get("obs_spec") or {}).values()
    )
    if not has_primary_image:
        return ("incompatible_action", "benchmark has no obs key with kind=image_primary")

    released = policy_spec.get("released_checkpoints") or []

    # 2: native via per-ckpt match (alias-aware) + dim agreement
    for ck in released:
        if _claims_benchmark(ck, bench_name) and int(ck.get("action_dim", -1)) == bench_dim:
            return ("native", f"checkpoint {ck.get('name')!r} (dim={ck['action_dim']}) targets this benchmark")

    # 3: compatible_zero_shot — policy can emit bench_dim via SOME ckpt that does NOT claim this bench
    same_dim_cks = [ck for ck in released if int(ck.get("action_dim", -1)) == bench_dim]
    if same_dim_cks:
        return ("compatible_zero_shot",
                f"policy emits {bench_dim}-dim via {same_dim_cks[0].get('name')!r} but it was not trained on this benchmark")

    # 4 + 5: fall back to default policy dim
    if policy_dim_default == bench_dim:
        matching = [ck for ck in released if _claims_benchmark(ck, bench_name)]
        if matching:
            return ("native", "released checkpoint targets this benchmark (default-dim, no per-ckpt action_dim recorded)")
        return ("compatible_zero_shot", "default policy dim matches; no checkpoint trained on this benchmark")

    # 6: no path emits bench_dim
    return ("incompatible_action", f"no checkpoint emits {bench_dim}-dim; policy default = {policy_dim_default}")
```

The output `_classification: {"native": [...], "compatible_zero_shot": [...], "incompatible_action": [{"name": ..., "reason": ...}, ...]}`
is **internal scratch** consumed by the user-confirmation step below; it is
not part of the final policy-spec schema and may be stripped before persistence.

---

## User confirmation pattern (single AskUserQuestion, multiSelect)

```python
options = []
for n in classification["native"]:
    options.append({
        "label": f"{n} (native — has released checkpoint)",
        "description": "Recommended. Full success expected.",
    })
for n in classification["compatible_zero_shot"]:
    options.append({
        "label": f"{n} (zero-shot — action+obs match, no checkpoint trained on this benchmark)",
        "description": "Wire protocol works; success rate likely 0. Use to test cross-benchmark generalization or to verify the obs/action mapping.",
    })
for entry in classification["incompatible_action"]:
    options.append({
        "label": f"{entry['name']} (incompatible — {entry['reason']})",
        "description": "Server will accept obs but its emitted action shape will be wrong. Use only to test the wire protocol; do NOT use for evaluation.",
    })
AskUserQuestion(
    question="Which benchmarks should this policy server expose adapters for?",
    header="Target benchmarks",
    options=options,
    multiSelect=True,
)
```

**Defaults**: pre-check all `native` entries, leave the other two buckets
unchecked. If the user opts in to a `compatible_zero_shot` or
`incompatible_action` benchmark, do NOT silently allow it — issue an explicit
one-line confirmation in your follow-up text:

> ⚠ robocasa selected despite action_dim mismatch — proceeding will generate
> the mapping but eval will fail at the env.step boundary.

The renderer's per-benchmark template emits `prepare_obs_from_<bench>` and
`_postprocess_for_<bench>` for **every** benchmark in the user's selection
regardless of bucket — the warnings above are user-facing only; rendering is
unconditional.

---

## Handoff to renderer

After user confirmation, the user's selection becomes the
`compatible_benchmarks` list on the policy-spec. The renderer
(`render_policy_server.py` without `--naive`) reads this list and emits one
adapter pair per entry, plus a `POSTPROCESS_DISPATCH` dict. See
`obs-action-mapping-guide.md` and `mismatch-rules.md` for the exact rules
the renderer follows.
