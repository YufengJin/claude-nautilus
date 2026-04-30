---
ts_id: TS-026
slug: multiline-run
title: Dockerfile multi-line RUN parser foot-guns
applies_to_tasks: [T02-render-base, T04-build]
symptom_signatures:
  - regex: 'unknown instruction'
  - regex: 'Dockerfile parse error'
  - regex: 'unexpected end of statement'
  - regex: 'continuation line.*expected'
severity: warn
---

# TS-026: multi-line RUN parser foot-guns

## Symptom
```
Dockerfile parse error line N: unknown instruction
```

most often when:

- A `RUN` line ends with `\` followed by a comment on the next line.
- A heredoc inside a `RUN` is mixed with shell `\` continuations.
- `&&` / `;` is dropped between two install commands joined by `\`.

## Root cause
Dockerfile's parser is line-oriented: only `\<newline>` is a continuation, and only at the *exact* end of the line. Trailing whitespace, a `#` comment, or a stray space breaks the join. Shell continuations (`&&` / `;`) are separate from line-continuations.

## Fix
1. Use heredoc form for any RUN with > 3 lines — clearer than `\` chains:
   ```dockerfile
   RUN <<'EOF'
   set -eux
   apt-get update
   apt-get install -y vulkan-tools
   rm -rf /var/lib/apt/lists/*
   EOF
   ```
2. When using `\`, **never** put a comment inside the chain. Move comments above the RUN.
3. Lint the rendered Dockerfile with `docker buildx build --check` (Dockerfile linter).

## Implementation
Lint hook for T02-render-base. The render audit (`audit_render.py`) should call the Dockerfile linter on every rendered Dockerfile and surface warnings.

## Cross-references
- skill-improvements.md: C-bucket / template-style item
- Karpathy guideline: prefer the form that is hardest to misuse (heredoc > backslash chains for long RUN blocks)
