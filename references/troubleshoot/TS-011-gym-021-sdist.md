---
ts_id: TS-011
slug: gym-021-sdist
title: gym==0.21.0 sdist trips PEP-440 strict parsers (trailing dot)
applies_to_tasks: [T04-build, T10-bench-rebuild]
symptom_signatures:
  - regex: 'ParserSyntaxError: Expected end or semicolon \(after version specifier\)'
  - regex: "opencv-python>=3\\."
  - regex: 'gym==0\.21'
  - regex: 'wheel\.vendored\.packaging\._tokenizer\.ParserSyntaxError'
severity: hard-fail
data_files: [data/known-broken-sdist.json]
---

# TS-011: gym==0.21.0 sdist trips strict PEP-440 parsers

## Symptom
Installing `gym==0.21.0` fails with:

```
wheel.vendored.packaging._tokenizer.ParserSyntaxError:
Expected end or semicolon (after version specifier)
    opencv-python>=3.
                 ~~~^
```

## Root cause
`gym==0.21.0`'s `setup.py` declares `'atari': ['opencv-python>=3.', ...]` — the version specifier has a trailing dot, which violates PEP 440. Old wheel/setuptools tolerated it; modern parsers reject. PyPI only ships an sdist for 0.21.0, so every install runs the broken `setup.py`.

## Fix
Downgrade pip / setuptools / wheel before installing gym, then install gym with `--no-deps`:

```dockerfile
RUN uv pip install "pip==23.3.1" "setuptools==59.8.0" "wheel==0.37.1"
RUN python -m pip install "gym==0.21.0" --no-deps
```

Same recipe rescues IsaacGymEnvs, SafePO, and other RL repos pinned to gym 0.21.x.

## Implementation
Recipe encoded in [`data/known-broken-sdist.json`](data/known-broken-sdist.json) under `package_spec: "gym==0.21.x"` with the prelude bash lines listed there. The renderer should grep the repo's deps for `gym==0.21` and prepend the prelude to the install block when matched.

## Cross-references
- Bug log: `bug-logs/04-dexteroushands.md` Bug-L2-1
- skill-improvements.md: P3-4
- Karpathy guideline: surface assumptions — strict PEP-440 is not retroactive; old sdists need old toolchains
