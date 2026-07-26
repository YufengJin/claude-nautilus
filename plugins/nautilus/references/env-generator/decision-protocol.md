# Decision protocol (env-generator)

Common pattern used twice in `agents/env-generator.md`: once at Step 0 (registry pre-flight) and once at Step 7 (classification confirmation). Both follow the same three-tier resolution order.

## The three tiers

1. **Main-thread pre-election (highest priority).**
   Scan the dispatch prompt the subagent received from the main thread. If it contains any of the step's pre-elect keywords, apply the directive directly and proceed. Do **not** call `AskUserQuestion`.

2. **`AskUserQuestion` (interactive fallback).**
   If main-thread pre-election is silent, call `AskUserQuestion` with the step's question text and options.

3. **Default-on-no-response (non-interactive fallback).**
   If `AskUserQuestion` returns `null` / fails / is unsupported in the current execution context (e.g. the surrounding harness lacks `SendMessage`-style continuation), or if no answer arrives within the tool call, **apply the step's default branch and continue silently**. Do not exit. Do not block. Record the fallback in the final receipt so the operator can see it fired.

## Step-specific bindings

Each step that uses this protocol must specify:

- **pre-elect keywords** — phrases in the dispatch prompt that bypass `AskUserQuestion`
- **question** — exact question text + options for `AskUserQuestion`
- **default branch** — which option to apply when no response arrives
- **receipt field** — JSON field name where the chosen path is recorded

### Step 0 — registry pre-flight

| Binding | Value |
|---------|-------|
| pre-elect keywords | `"skip registry pre-check"` / `"skip pre-check"` / `"skip precheck"` / `"force from-scratch"` / `"force rebuild"` / `"rebuild from scratch"` / `"from scratch"` / `"从头"` → option (b)<br>`"use verified"` / `"use verified image"` / `"use registry image"` → option (a)<br>**Soft signal:** dispatch prompt's clone URL ≠ `verified_match.github` → assume fork test, prefer (b) silently |
| question | "Verified registry has '\<name\>' (image: \<image\>). Use the verified image, or rebuild from scratch?" |
| options | (a) Use verified image — Recommended. Fast: docker pull + compose up. Skips probe / build / classify.<br>(b) Rebuild from scratch — Run full env-generator pipeline against this exact repo state (useful for forks, modified upstream, or testing this skill itself). |
| default branch | (b) Rebuild from scratch |
| receipt field | `pre_elect` (values: `"main_thread_keyword"`, `"user_chose_a"`, `"user_chose_b"`, `"default_rebuild_no_response"`) |

### Step 7 — classification confirmation

| Binding | Value |
|---------|-------|
| pre-elect keywords | `classification = <benchmark\|policy\|robot\|plain>` or equivalent prose ("this is a policy repo" / "treat as benchmark") in the dispatch prompt → use the pre-elected value |
| question | "I read README + N markdown files. My read is: \<classification\>. Reason: \<one-sentence rationale quoting README\>. Confirm or override?" |
| options | (A) benchmark — provides simulation environments / tasks **(Recommended if my read is benchmark)**<br>(B) policy — provides a model + inference recipe<br>(C) robot — integrates with real hardware (ROS / Franka / Realsense)<br>(D) plain — none of the above<br>The agent's own pick is tagged `(Recommended)` and listed first. |
| default branch | `plain` — safe fallback that terminates the pipeline cleanly without misrouting |
| receipt field | `classification_confidence` (values: `"high_user_confirmed"`, `"high_user_corrected"`, `"high_pre_elected"`, `"default_no_user_response"`) |

### (Optional) Step 4 — InstallationPlan confirmation

This step **also** uses the protocol. Bindings:

| Binding | Value |
|---------|-------|
| pre-elect keywords | `"trust readme"` / `"auto-confirm install plan"` → option (a)<br>`"plan-only"` / `"skip readme"` / `"probe-only install"` → option (c) |
| question | "Generated InstallationPlan from README has N steps. Top 3: \<step summaries\>. Confirm, edit, or fall back to probe-only?" |
| options | (a) Confirm — render Dockerfile from this plan<br>(b) Edit — let the user paste edits to install_plan.json before render<br>(c) Fall back to probe-only — ignore plan, use legacy Option A/C |
| default branch | (a) Confirm |
| receipt field | `install_plan_confidence` (values: `"high_user_confirmed"`, `"high_user_edited"`, `"high_pre_elected"`, `"fallback_probe_only"`, `"default_no_user_response"`) |

## Implementation notes

- The protocol is a **prompt convention**, not code. There is no shared library function; each step in the agent's prompt references this file for the pattern and lists its bindings inline.
- `receipt field` values become part of the JSON returned to the main thread (Step 0 → top-level `pre_elect`, Step 4 → `install_plan_confidence`, Step 7 → `classification_confidence`). The operator inspects these to detect when interactive prompts didn't reach the user.
- When adding a new step that needs three-tier resolution, add a new sub-table here and reference it from the step.
