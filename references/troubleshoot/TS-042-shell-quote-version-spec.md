---
ts_id: TS-042
slug: shell-quote-version-spec
title: pip install "setuptools>=62.3,<81" — '<' is shell input redirection
applies_to_tasks: [T02-render-base, T04-build]
symptom_signatures:
  - regex: "cannot open 81: No such file"
  - regex: "cannot open .* No such file"
  - regex: "RUN uv pip install --no-deps setuptools.*<81"
severity: hard-fail
---

# TS-042: shell-quote version spec when emitting `RUN` lines

## Symptom

`docker build` fails at:

```
#13 0.319 /bin/sh: 1: cannot open 81: No such file
#13 ERROR: process "/bin/sh -c uv pip install --no-deps setuptools>=62.3,<81 --index-strategy unsafe-best-match" did not complete successfully: exit code: 2
```

## Root cause

`docker build` runs `RUN <cmd>` through `/bin/sh -c`. The shell parses `<81` as **input redirection from a file named `81`**, not as part of the version spec. The string is split before reaching `pip`/`uv`.

This bites version specs containing `<` or `>` (also `;`, `&`, `(`, etc.):

| Bad | Good |
|-----|------|
| `setuptools>=62.3,<81` | `"setuptools>=62.3,<81"` |
| `numpy<2` | `"numpy<2"` |
| `torch<2.5,>=2.3` | `"torch<2.5,>=2.3"` |

## Fix

When the renderer emits a `RUN uv pip install <args>` line from `installation_steps`, **shell-quote each arg**:

```python
import shlex
args = " ".join(shlex.quote(a) for a in step.get("args") or [])
lines.append(f"RUN uv pip install {args} --index-strategy unsafe-best-match")
```

`shlex.quote("setuptools>=62.3,<81")` → `"'setuptools>=62.3,<81'"` (single-quoted; safe inside any shell).

This is in `scripts/env-generator/render_base.py:_plan_install_block` since the env-generator refactor. The legacy `_legacy_install_block` already hard-coded the quotes inside the literal string, so it was unaffected.

For `kind: "shell"` steps the `cmd` is passed through verbatim — author owns shell semantics. For `git_clone` and `apt_install`, the renderer also `shlex.quote`s URL / dest / pkg names defensively.

## How to detect (for future agents)

If `build_log_tail` contains `cannot open <number>: No such file` or any `cannot open <thing>: No such file` after a `RUN uv pip install ...` line, this TS is the cause. Don't try to "escape" by adding more backslashes — fix the renderer's quoting.
