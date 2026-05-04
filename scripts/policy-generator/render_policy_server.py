#!/usr/bin/env python3
"""Render <repo>/scripts/policy_server.py from a model spec + benchmark specs.

Reads:
  - one model spec  (~/.claude/skills/policy-generator/registry/<model>.json)
  - one or more benchmark specs (~/.claude/skills/benchmark-generator/registry/<bench>.json),
    one per `compatible_benchmarks` entry on the model spec.

Writes:
  - <repo>/scripts/policy_server.py   (single-file multi-branch server)

Design choices (all settled in the plan, kept here as docstrings for readers):
  - Per-benchmark prepare_obs blocks are generated from each benchmark's
    obs_spec.kind tags + notes ("upside-down" flips, xyzw quats), not from
    hand-written partials. This keeps adding a new benchmark to "drop a new
    spec.json into the benchmark registry and re-run".
  - Postprocess is per-benchmark (one ``_postprocess_for_<bench>`` per
    compatible benchmark + a ``POSTPROCESS_DISPATCH`` dict keyed by the name
    that ``remap_obs_to_model`` returns). Benchmarks may disagree on
    gripper_convention (e.g. LIBERO open=-1 vs ManiSkill open=+1) without
    blocking the render — each branch gets its own normalize/invert decision.
  - The chunk/single-step decision lives in the model spec
    (action_output.is_chunk) and is reflected in EXECUTE_STEPS_DEFAULT and
    in main()'s ActionChunkBroker wrap.

Usage:
    python render_policy_server.py \\
        --model-spec ~/.claude/skills/policy-generator/registry/openvla-oft.json \\
        --repo /home/yjin/repos/openvla-oft \\
        --output scripts/policy_server.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple


SKILL_DIR = Path(__file__).resolve().parent.parent.parent
TEMPLATE_DIR = SKILL_DIR / "templates" / "policy-generator"
TEMPLATE_PATH = TEMPLATE_DIR / "policy_server.py.template"
NAIVE_TEMPLATE_PATH = TEMPLATE_DIR / "policy_server_naive.py.template"
if not TEMPLATE_PATH.is_file():
    raise SystemExit(
        f"render_policy_server.py: TEMPLATE_PATH not found: {TEMPLATE_PATH}\n"
        f"  Expected layout: <claude-nautilus>/templates/policy-generator/policy_server.py.template"
    )
DEFAULT_BENCH_REGISTRY = SKILL_DIR / "mcp" / "nautilus" / "specs" / "benchmarks"
DEFAULT_NAIVE_OUTPUT = Path("scripts/policy_server_naive.py")
DEFAULT_OUTPUT = Path("scripts/policy_server.py")


# ---------------------------------------------------------------------------
# Spec helpers
# ---------------------------------------------------------------------------

def _load_json(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"missing spec: {path}")
    return json.loads(path.read_text())


def _kind_to_keys(spec: Dict[str, Any]) -> Dict[str, List[str]]:
    """Index obs_spec keys by `kind` for convenient lookup."""
    by_kind: Dict[str, List[str]] = {}
    for k, v in spec.get("obs_spec", {}).items():
        by_kind.setdefault(v.get("kind", "<UNKNOWN>"), []).append(k)
    return by_kind


def _has_upside_down(notes: str | None) -> bool:
    if not notes:
        return False
    n = notes.lower()
    return ("upside-down" in n) or ("flipud" in n and "fliplr" in n)


def _model_preprocess_for_kind(model_spec: Dict[str, Any], kind: str) -> List[str]:
    """Return the ``preprocess`` tag list declared on the model's image key matched by ``kind``.

    Model spec authors record per-camera training-time preprocessing on
    ``expected_obs[<key>].preprocess`` — a list of tags applied (in order) to
    the raw benchmark image before the model sees it. The renderer unions
    these with benchmark-derived transforms so the adapter ends up doing
    everything either side asks for, even when only one side knows about it.

    Returns ``[]`` when the matched key has no ``preprocess`` field, when no
    matching key exists, or when ``expected_obs`` is missing entirely.
    Backward-compatible — every spec written before this field was introduced
    keeps producing the same adapter.

    Recognized tags (others are ignored with a warning at render time):
      * ``"rotate_180"`` — emit ``np.fliplr(np.flipud(img))``.
    """
    for v in (model_spec.get("expected_obs") or {}).values():
        if isinstance(v, dict) and v.get("kind") == kind:
            tags = v.get("preprocess") or []
            return list(tags) if isinstance(tags, list) else []
    return []


_KNOWN_PREPROCESS_TAGS = {"rotate_180"}


def _warn_unknown_preprocess(model_spec: Dict[str, Any]) -> None:
    """Print a one-line warning for every preprocess tag the renderer doesn't recognise.

    Keeps unknown tags visible (instead of silently ignored) so downstream
    contributors can either add support for the tag or fix a typo.
    """
    seen: List[str] = []
    for k, v in (model_spec.get("expected_obs") or {}).items():
        if not isinstance(v, dict):
            continue
        for tag in (v.get("preprocess") or []):
            if isinstance(tag, str) and tag not in _KNOWN_PREPROCESS_TAGS and tag not in seen:
                seen.append(tag)
                print(
                    f"  warn: expected_obs[{k!r}].preprocess tag {tag!r} not recognised by "
                    "render_policy_server.py — will be IGNORED. Recognised tags: "
                    f"{sorted(_KNOWN_PREPROCESS_TAGS)}",
                    file=sys.stderr,
                )


# ---------------------------------------------------------------------------
# Per-benchmark prepare_obs block generation
# ---------------------------------------------------------------------------

def _gen_prepare_block(
    bench_spec: Dict[str, Any],
    model_spec: Dict[str, Any],
) -> Tuple[str, List[str], List[str]]:
    """Return (function_source, required_keys, image_keys_for_detection)."""
    bench_name = bench_spec["benchmark_name"]
    bench_by_kind = _kind_to_keys(bench_spec)

    primary_key = bench_by_kind.get("image_primary", [None])[0]
    wrist_key = bench_by_kind.get("image_wrist", [None])[0]
    eef_pos_key = bench_by_kind.get("proprio_pos", [None])[0]
    eef_quat_key = bench_by_kind.get("proprio_quat", [None])[0]
    gripper_key = bench_by_kind.get("proprio_gripper", [None])[0]

    expected = model_spec["expected_obs"]
    model_primary = next((k for k, v in expected.items() if v.get("kind") == "image_primary"), None)
    model_wrist = next((k for k, v in expected.items() if v.get("kind") == "image_wrist"), None)
    model_state = next((k for k, v in expected.items() if v.get("kind") == "proprio_state"), None)
    model_task = next((k for k, v in expected.items() if v.get("kind") == "task_text"), "task_description")

    required: List[str] = [k for k in (primary_key, wrist_key) if k]

    primary_notes = bench_spec["obs_spec"].get(primary_key, {}).get("notes", "") if primary_key else ""
    wrist_notes = bench_spec["obs_spec"].get(wrist_key, {}).get("notes", "") if wrist_key else ""
    primary_bench_flip = _has_upside_down(primary_notes)
    wrist_bench_flip = _has_upside_down(wrist_notes)
    # Model-side preprocess tags: training-time per-camera transforms the model
    # checkpoint expects to be applied BEFORE inference, regardless of what the
    # benchmark physically renders. Union with benchmark-derived flips so the
    # adapter applies everything either side declares (deduped — one flip line
    # max per camera, even when both sides ask for rotate_180).
    primary_model_pp = _model_preprocess_for_kind(model_spec, "image_primary")
    wrist_model_pp = _model_preprocess_for_kind(model_spec, "image_wrist")
    primary_model_rot = "rotate_180" in primary_model_pp
    wrist_model_rot = "rotate_180" in wrist_model_pp
    primary_flip = primary_bench_flip or primary_model_rot
    wrist_flip = wrist_bench_flip or wrist_model_rot

    def _flip_source_comment(bench_flip: bool, model_rot: bool) -> str:
        """Build the inline comment that explains where this flip came from."""
        if bench_flip and model_rot:
            return "  # rotate_180 (benchmark spec note + model spec preprocess)"
        if bench_flip:
            return "  # rotate_180 (benchmark spec note: render is upside-down)"
        return "  # rotate_180 (model spec preprocess)"

    # State semantics: if model expects 8-D [eef_pos(3), axis_angle(3), gripper(2)]
    # and bench gives quat — convert. Otherwise pass concat as-is. Robosuite-y
    # benchmarks always provide eef_pos / eef_quat / gripper_qpos.
    state_components_have_quat = bool(eef_quat_key)

    lines: List[str] = []
    lines.append(f"REQUIRED_KEYS_{bench_name.upper()} = {tuple(required)!r}")
    lines.append("")
    lines.append(f"def prepare_obs_from_{bench_name}(raw_obs):")
    lines.append(f'    """Convert raw {bench_name} obs dict -> model obs dict."""')
    lines.append(
        f"    _validate_keys(raw_obs, REQUIRED_KEYS_{bench_name.upper()}, {bench_name!r})"
    )
    lines.append("    out = {}")
    if primary_key and model_primary:
        lines.append(f"    primary = np.asarray(raw_obs[{primary_key!r}])")
        if primary_flip:
            lines.append(
                "    primary = np.fliplr(np.flipud(primary))"
                + _flip_source_comment(primary_bench_flip, primary_model_rot)
            )
        lines.append(f"    out[{model_primary!r}] = primary")
    if wrist_key and model_wrist:
        lines.append(f"    wrist = np.asarray(raw_obs[{wrist_key!r}])")
        if wrist_flip:
            lines.append(
                "    wrist = np.fliplr(np.flipud(wrist))"
                + _flip_source_comment(wrist_bench_flip, wrist_model_rot)
            )
        lines.append(f"    out[{model_wrist!r}] = wrist")
    if model_state:
        if eef_pos_key and state_components_have_quat and gripper_key:
            lines.append(f"    if {eef_pos_key!r} in raw_obs and raw_obs[{eef_pos_key!r}] is not None:")
            lines.append(f"        out[{model_state!r}] = np.concatenate([")
            lines.append(f"            np.asarray(raw_obs[{eef_pos_key!r}]),")
            lines.append(f"            _quat2axisangle(raw_obs[{eef_quat_key!r}]),")
            lines.append(f"            np.asarray(raw_obs[{gripper_key!r}]),")
            lines.append("        ]).astype(np.float64)")
            lines.append("    else:")
            lines.append(f"        out[{model_state!r}] = np.zeros(8, dtype=np.float64)")
        else:
            lines.append(f"    out[{model_state!r}] = np.zeros(8, dtype=np.float64)")
    # Task description: try common keys (task_description, language_instruction).
    lines.append(
        f"    out[{model_task!r}] = raw_obs.get('task_description', "
        "raw_obs.get('language_instruction', ''))"
    )
    lines.append("    return out")

    image_keys_for_detection = [k for k in (primary_key, wrist_key) if k]
    return "\n".join(lines), required, image_keys_for_detection


# ---------------------------------------------------------------------------
# Detection + postprocess
# ---------------------------------------------------------------------------

def _gen_format_detection(per_bench: List[Dict[str, Any]]) -> str:
    """Return the body of remap_obs_to_model() from column 0 (renderer reindents).

    Each branch returns ``(prepared_obs, benchmark_name)`` so the caller can
    dispatch the matching ``_postprocess_for_<bench>`` without re-sniffing.
    """
    out_lines: List[str] = []
    for entry in per_bench:
        primary = entry["primary_key"]
        if primary is None:
            continue
        out_lines.append(f"if {primary!r} in obs and obs[{primary!r}] is not None:")
        out_lines.append(
            f"    return prepare_obs_from_{entry['name']}(obs), {entry['name']!r}"
        )
    if not out_lines:
        out_lines.append("pass")
    return "\n".join(out_lines)


def _decide_postprocess(model_g: Dict[str, Any], bench_g: Dict[str, Any]
                        ) -> Tuple[bool, bool, str]:
    """Return (needs_normalize, needs_invert, reason)."""
    mo, mc = model_g.get("open"), model_g.get("close")
    bo, bc = bench_g.get("open"), bench_g.get("close")
    if any(v == "<UNKNOWN>" for v in (mo, mc, bo, bc)):
        return False, False, "<UNKNOWN> gripper convention — postprocess left as no-op; please fill manually"

    needs_normalize = (
        isinstance(mo, (int, float)) and isinstance(mc, (int, float))
        and 0 <= mo <= 1 and 0 <= mc <= 1
    )
    if needs_normalize:
        post_open = 2 * mo - 1
    else:
        post_open = mo
    if isinstance(post_open, (int, float)) and isinstance(bo, (int, float)):
        same_sign = (post_open >= 0) == (bo >= 0)
    else:
        same_sign = True
    needs_invert = not same_sign
    reason = (
        f"model open/close={mo}/{mc} -> "
        f"{'normalize ' if needs_normalize else ''}"
        f"{'invert' if needs_invert else 'no invert'} "
        f"to match benchmark open/close={bo}/{bc}"
    )
    return needs_normalize, needs_invert, reason


def _gen_postprocess_one(bench_name: str, model_g: Dict[str, Any],
                         bench_g: Dict[str, Any]) -> str:
    """Render the body of one ``_postprocess_for_<bench>(action) -> action``.

    Convention diff is per-benchmark, so this never raises on disagreement —
    every benchmark gets its own normalize/invert decision.
    """
    needs_norm, needs_inv, reason = _decide_postprocess(model_g, bench_g)
    idx = bench_g.get("index", -1)
    binarize = bool(model_g.get("binary", True)) and bool(bench_g.get("binary", True))

    lines: List[str] = []
    lines.append(f"def _postprocess_for_{bench_name}(action):")
    lines.append(f"    \"\"\"{reason}\"\"\"")
    lines.append(f"    action = np.asarray(action, dtype=np.float64)")
    if needs_norm:
        lines.append(
            f"    action = _normalize_gripper_01_to_pm1(action, "
            f"binarize={binarize}, index={idx})"
        )
    if needs_inv:
        lines.append(f"    action = _invert_gripper(action, index={idx})")
    if not needs_norm and not needs_inv:
        lines.append(f"    # Conventions already match — no transform needed.")
    lines.append(f"    return action")
    return "\n".join(lines)


def _gen_postprocess(model_spec: Dict[str, Any],
                     bench_specs: List[Dict[str, Any]]
                     ) -> Tuple[str, str]:
    """Return ``(definitions_block, dispatch_dict_literal)``.

    Always emits one ``_postprocess_for_<bench>`` per compatible benchmark
    even when conventions agree — keeps the dispatch surface uniform across
    benchmarks (no asymmetry between "shared block" and "per-bench block"
    when a future benchmark gets added with a divergent convention).
    """
    model_g = model_spec["action_output"]["gripper_convention"]
    if not bench_specs:
        defs = "def _postprocess_noop(action):\n    return np.asarray(action)"
        dispatch = "{}"
        return defs, dispatch

    defs_blocks: List[str] = []
    dispatch_pairs: List[str] = []
    for b in bench_specs:
        bname = b["benchmark_name"]
        bench_g = b["action_spec"]["gripper_convention"]
        defs_blocks.append(_gen_postprocess_one(bname, model_g, bench_g))
        dispatch_pairs.append(f"    {bname!r}: _postprocess_for_{bname},")

    defs_block = "\n\n\n".join(defs_blocks)
    dispatch_block = "{\n" + "\n".join(dispatch_pairs) + "\n}"
    return defs_block, dispatch_block


# ---------------------------------------------------------------------------
# Inference init + call blocks
# ---------------------------------------------------------------------------

def _gen_inference_blocks(model_spec: Dict[str, Any]) -> Tuple[str, str]:
    entry = model_spec["inference_entry"]
    module = entry["module"]
    callable_name = entry["callable"]
    init_callables: List[str] = entry.get("init_callables", [])
    init_kwargs: Dict[str, Any] = entry.get("init_kwargs", {})

    init_lines: List[str] = []
    init_lines.append(f"from {module} import {callable_name}")
    if init_callables:
        init_lines.append(
            f"from {module} import {', '.join(init_callables)}"
        )
    init_lines.append("self._inference = " + callable_name)
    init_lines.append("# Spec-declared init helpers (cfg-only signature).")
    for fn in init_callables:
        attr = fn[4:] if fn.startswith("get_") else fn
        init_lines.append(f"self._{attr} = {fn}(cfg)")
    if init_kwargs:
        init_lines.append("# Extra kwargs from inference_entry.init_kwargs:")
        for k, v in init_kwargs.items():
            init_lines.append(f"self._{k} = {v!r}")
    init_block = "\n".join(init_lines)

    pos_args = ["self.cfg"]
    for fn in init_callables:
        attr = fn[4:] if fn.startswith("get_") else fn
        pos_args.append(f"self._{attr}")
    pos_args.append("model_obs")
    # T12-001 (H-C): thread init_kwargs into the call as keyword args so
    # complex callables like openvla-oft's
    #   get_vla_action(cfg, vla, processor, obs, task_label, *, action_head=...)
    # actually receive task_label / action_head.  Without this, the
    # init_kwargs become dead `self._<k>` assignments and the call falls
    # short by exactly the kwargs count, surfacing as a TypeError on the
    # first forward pass — far from the root cause.
    kw_args = [f"{k}=self._{k}" for k in init_kwargs]
    all_args = pos_args + kw_args
    call_lines = [
        "# Spec-driven inference call (edit if the callable's signature differs).",
        "actions = self._inference(" + ", ".join(all_args) + ")",
    ]
    call_block = "\n".join(call_lines)
    return init_block, call_block


# ---------------------------------------------------------------------------
# Top-level render
# ---------------------------------------------------------------------------

def _require_filled(d: dict, *keys: str, ctx: str = "") -> None:
    """T11-002: bail out cleanly if any spec field still holds the <UNKNOWN>
    placeholder.  Without this guard, ``bool("<UNKNOWN>")`` silently coerces
    to True (chunked behavior wrongly enabled) and ``int("<UNKNOWN>")``
    crashes deeper in the pipeline with a confusing ValueError.
    """
    bad = [k for k in keys if d.get(k) == "<UNKNOWN>"]
    if bad:
        prefix = f"{ctx}." if ctx else ""
        raise RuntimeError(
            "Unfilled <UNKNOWN> placeholder(s) in policy spec: "
            + ", ".join(f"{prefix}{k}" for k in bad)
            + " — fill these in the draft spec before rendering."
        )


def render_naive(model_spec_path: Path, repo: Path, output_rel: Path) -> Path:
    """Render scripts/policy_server_naive.py — no benchmark adapters.

    The model spec is the only input. ``compatible_benchmarks`` is ignored
    (may be absent or empty). Per-benchmark prepare/postprocess blocks and
    POSTPROCESS_DISPATCH are not emitted.
    """
    if not NAIVE_TEMPLATE_PATH.is_file():
        raise SystemExit(
            f"render_policy_server.py: naive template missing: {NAIVE_TEMPLATE_PATH}"
        )
    model_spec = _load_json(model_spec_path)
    if model_spec_path.name.endswith(".draft.json"):
        raise RuntimeError(
            f"refusing to render from draft spec {model_spec_path.name}; "
            "rename to <model>.json after agent confirmation."
        )

    init_block, call_block = _gen_inference_blocks(model_spec)

    action_output = model_spec["action_output"]
    _require_filled(action_output, "is_chunk", "chunk_horizon", "execute_steps_default", ctx="action_output")
    is_chunk = bool(action_output.get("is_chunk", False))
    chunk_horizon = int(action_output.get("chunk_horizon", 1))
    execute_default = int(action_output.get("execute_steps_default", chunk_horizon if is_chunk else 1))
    action_dim = int(action_output["shape"][0])

    expected_obs = model_spec.get("expected_obs", {}) or {}
    # Native obs keys: every key the model expects, except text fields
    # (text doesn't trip the handshake heuristic — empty string is valid).
    native_keys = [
        k for k, v in expected_obs.items()
        if not (isinstance(v, dict) and v.get("kind") == "task_text")
    ]
    if not native_keys:
        # No expected_obs declared — fall back to the literal keys present in
        # the spec so the validator at least rejects empty payloads.
        native_keys = list(expected_obs.keys())

    native_keys_repr = ", ".join(repr(k) for k in native_keys) + (
        "," if len(native_keys) == 1 else ""
    )
    native_keys_doc = (
        ", ".join(f"`{k}`" for k in native_keys) if native_keys else "(none declared)"
    )

    template = NAIVE_TEMPLATE_PATH.read_text()
    multi_line_subs = {
        "INFERENCE_INIT_BLOCK": init_block,
        "INFERENCE_CALL_BLOCK": call_block,
    }
    for k, v in multi_line_subs.items():
        template = _indent_aware_sub(template, k, v)

    subs: Dict[str, str] = {
        "POLICY_SERVER_DOCSTRING_TITLE":
            f"{model_spec['model_name']} naive policy server (model-native obs/action)",
        "POLICY_NAME": model_spec["model_name"],
        "INFERENCE_MODULE": model_spec["inference_entry"]["module"],
        "INFERENCE_CALLABLE": model_spec["inference_entry"]["callable"],
        "ACTION_SHAPE": str(action_output["shape"]),
        "ACTION_CONTROLLER": str(action_output.get("controller", "<unspecified>")),
        "ACTION_DIM": str(action_dim),
        "IS_CHUNK_BOOL": "True" if is_chunk else "False",
        "EXECUTE_STEPS_DEFAULT": str(execute_default),
        "CHECKPOINT_DEFAULT":
            (model_spec.get("captured_from", {}).get("checkpoint_default") or ""),
        "MODEL_NATIVE_OBS_KEYS": native_keys_repr or "''",
        "MODEL_NATIVE_OBS_KEYS_DOC": native_keys_doc,
    }
    rendered = template
    for k, v in subs.items():
        rendered = rendered.replace("{{" + k + "}}", str(v))

    leftover = []
    for line_no, line in enumerate(rendered.splitlines(), 1):
        if "{{" in line and "}}" in line:
            leftover.append((line_no, line))
    if leftover:
        msg = "Unresolved placeholders in naive render:\n" + "\n".join(
            f"  L{n}: {l}" for n, l in leftover
        )
        raise RuntimeError(msg)

    out_path = repo / output_rel
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(rendered)
    print(f"✓ wrote {out_path} ({len(rendered)} bytes, naive)")
    return out_path


# Indent-aware multi-line substitution helper (shared by both render paths).
def _indent_aware_sub(text: str, name: str, body: str) -> str:
    token = "{{" + name + "}}"
    out_lines: List[str] = []
    for line in text.splitlines(keepends=False):
        if line.strip() == token:
            indent = line[: len(line) - len(line.lstrip())]
            body_lines = body.splitlines() or [""]
            for body_line in body_lines:
                out_lines.append(indent + body_line if body_line else "")
        else:
            out_lines.append(line.replace(token, body))
    return "\n".join(out_lines) + ("\n" if text.endswith("\n") else "")


def render(model_spec_path: Path, repo: Path, output_rel: Path,
           bench_registry: Path,
           single_benchmark: str | None = None,
           benchmark_spec_file: Path | None = None) -> Path:
    """Render scripts/policy_server.py with per-benchmark obs/action adapters.

    Modes:
      * Default: iterate over ``model_spec["compatible_benchmarks"]``, look up
        each spec in ``bench_registry/<name>.json``.
      * ``single_benchmark`` set: render adapter for ONLY that one benchmark.
        Looks up the spec at ``benchmark_spec_file`` (if given) or falls back
        to ``bench_registry/<single_benchmark>.json``. Used by /nautilus:eval
        when the policy spec was produced by the naive policy-generator and
        does not carry compatible_benchmarks.
    """
    model_spec = _load_json(model_spec_path)
    if model_spec_path.name.endswith(".draft.json"):
        raise RuntimeError(
            f"refusing to render from draft spec {model_spec_path.name}; "
            "rename to <model>.json after user confirmation."
        )
    _warn_unknown_preprocess(model_spec)

    if single_benchmark is not None:
        bench_targets = [(single_benchmark, benchmark_spec_file)]
    else:
        bench_targets = [
            (n, bench_registry / f"{n}.json")
            for n in model_spec.get("compatible_benchmarks", [])
        ]
        if not bench_targets:
            raise RuntimeError(
                "model spec has empty compatible_benchmarks and --single-benchmark "
                "was not given; nothing to render. Use --naive for a benchmark-agnostic "
                "server, or pass --single-benchmark <name> for cross-eval."
            )

    bench_specs: List[Dict[str, Any]] = []
    per_bench_meta: List[Dict[str, Any]] = []
    block_sources: List[str] = []
    image_keys_all: List[str] = []
    required_all: List[str] = []
    for bench_name, spec_path in bench_targets:
        spec_path = (
            spec_path if spec_path is not None
            else bench_registry / f"{bench_name}.json"
        )
        if not spec_path.is_file():
            raise FileNotFoundError(
                f"benchmark {bench_name!r} spec not found at {spec_path}. "
                "Run benchmark-generator on that benchmark first, or pass "
                "--benchmark-spec-file pointing at <bench-repo>/.nautilus/benchmark-spec.json."
            )
        bspec = _load_json(spec_path)
        bench_specs.append(bspec)
        block, req, img_keys = _gen_prepare_block(bspec, model_spec)
        block_sources.append(block)
        required_all.extend(req)
        image_keys_all.extend(img_keys)
        primary_key = next(
            (k for k, v in bspec["obs_spec"].items() if v.get("kind") == "image_primary"),
            None,
        )
        per_bench_meta.append({"name": bench_name, "primary_key": primary_key})

    detection_block = _gen_format_detection(per_bench_meta)
    postprocess_definitions, postprocess_dispatch = _gen_postprocess(
        model_spec, bench_specs
    )
    init_block, call_block = _gen_inference_blocks(model_spec)

    action_output = model_spec["action_output"]
    _require_filled(action_output, "is_chunk", "chunk_horizon", "execute_steps_default", ctx="action_output")
    is_chunk = bool(action_output["is_chunk"])
    chunk_horizon = int(action_output.get("chunk_horizon", 1))
    execute_default = int(action_output.get("execute_steps_default", chunk_horizon if is_chunk else 1))
    action_dim = int(action_output["shape"][0])

    image_keys_unique = sorted(set(image_keys_all))
    image_detection_keys_repr = ", ".join(repr(k) for k in image_keys_unique) + (
        "," if len(image_keys_unique) == 1 else ""
    )

    template = TEMPLATE_PATH.read_text()

    # Indent-aware multi-line substitutions: the template has bare-token lines
    # like `    {{NAME}}` indented to the target column; ``_indent_aware_sub``
    # (module level) prepends that leading whitespace to every body line.
    multi_line_subs = {
        "PER_BENCHMARK_PREPARE_BLOCKS": "\n\n\n".join(block_sources),
        "OBS_FORMAT_DETECTION": detection_block,
        "POSTPROCESS_DEFINITIONS": postprocess_definitions,
        "POSTPROCESS_DISPATCH": postprocess_dispatch,
        "INFERENCE_INIT_BLOCK": init_block,
        "INFERENCE_CALL_BLOCK": call_block,
    }
    for k, v in multi_line_subs.items():
        template = _indent_aware_sub(template, k, v)

    # In single-benchmark (cross-eval) mode the model spec may not carry
    # compatible_benchmarks at all (naive policy-gen drops the field). Use the
    # resolved bench list — same as what the renderer actually emitted.
    bench_names_resolved = [name for name, _ in bench_targets]
    subs: Dict[str, str] = {
        "POLICY_SERVER_DOCSTRING_TITLE":
            f"{model_spec['model_name']} policy server (multi-benchmark, WebSocket)",
        "POLICY_NAME": model_spec["model_name"],
        "COMPATIBLE_BENCHMARKS_CSV": ", ".join(bench_names_resolved),
        "COMPATIBLE_BENCHMARKS_PYLIST": json.dumps(bench_names_resolved),
        "INFERENCE_MODULE": model_spec["inference_entry"]["module"],
        "INFERENCE_CALLABLE": model_spec["inference_entry"]["callable"],
        "ACTION_SHAPE": str(action_output["shape"]),
        "ACTION_CONTROLLER": str(action_output["controller"]),
        "ACTION_DIM": str(action_dim),
        "IS_CHUNK_BOOL": "True" if is_chunk else "False",
        "EXECUTE_STEPS_DEFAULT": str(execute_default),
        "CHECKPOINT_DEFAULT":
            (model_spec.get("captured_from", {}).get("checkpoint_default") or ""),
        "IMAGE_DETECTION_KEYS": image_detection_keys_repr or "''",
    }
    rendered = template
    for k, v in subs.items():
        rendered = rendered.replace("{{" + k + "}}", str(v))

    # Sanity: no placeholder left.
    leftover = []
    for line_no, line in enumerate(rendered.splitlines(), 1):
        if "{{" in line and "}}" in line:
            leftover.append((line_no, line))
    if leftover:
        msg = "Unresolved placeholders:\n" + "\n".join(
            f"  L{n}: {l}" for n, l in leftover
        )
        raise RuntimeError(msg)

    out_path = repo / output_rel
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(rendered)
    print(f"✓ wrote {out_path} ({len(rendered)} bytes)")
    return out_path


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--model-spec", required=True, type=Path)
    p.add_argument("--repo", required=True, type=Path)
    p.add_argument("--output", default=None, type=Path,
                   help="output path relative to --repo (default: scripts/policy_server_naive.py "
                        "in --naive mode, scripts/policy_server.py otherwise)")
    p.add_argument("--bench-registry", default=DEFAULT_BENCH_REGISTRY, type=Path)
    p.add_argument("--naive", action="store_true",
                   help="Render the benchmark-agnostic naive server (no per-benchmark "
                        "adapters, no POSTPROCESS_DISPATCH). Reads the naive template "
                        "instead of the multi-benchmark template; ignores --bench-registry.")
    p.add_argument("--single-benchmark", default=None,
                   help="Render adapter for only this one benchmark (cross-eval mode). "
                        "Overrides model spec compatible_benchmarks. Default output filename "
                        "becomes scripts/policy_server_<name>.py.")
    p.add_argument("--benchmark-spec-file", default=None, type=Path,
                   help="Explicit path to the benchmark spec JSON (e.g. "
                        "<bench-repo>/.nautilus/benchmark-spec.json). Used with "
                        "--single-benchmark to bypass the registry lookup. "
                        "Falls back to <bench-registry>/<name>.json if omitted.")
    args = p.parse_args()

    if not args.repo.is_dir():
        print(f"ERROR: --repo {args.repo} not a directory", file=sys.stderr)
        return 1

    if args.naive:
        out_rel = args.output or DEFAULT_NAIVE_OUTPUT
        render_naive(args.model_spec, args.repo, out_rel)
    elif args.single_benchmark:
        out_rel = args.output or Path(f"scripts/policy_server_{args.single_benchmark}.py")
        render(args.model_spec, args.repo, out_rel, args.bench_registry,
               single_benchmark=args.single_benchmark,
               benchmark_spec_file=args.benchmark_spec_file)
    else:
        out_rel = args.output or DEFAULT_OUTPUT
        render(args.model_spec, args.repo, out_rel, args.bench_registry)
    return 0


if __name__ == "__main__":
    sys.exit(main())
