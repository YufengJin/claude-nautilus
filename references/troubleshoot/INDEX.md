# Troubleshoot Library — Index

| TS-ID | Title | Severity | Applies To |
|-------|-------|----------|-----------|
| TS-001 | render_base.py template path missing 'base/' subdirectory | hard-fail | T02-render-base |
| TS-002 | docker image tag must be lowercase (PEP 503-style slug) | hard-fail | T02-render-base, T04-build, T09-bench-extend, T10-bench-rebuild, T11-extend-docker |
| TS-003 | rendered compose silently uses Hub image instead of local build | hard-fail | T02-render-base |
| TS-004 | torch wheel cuXXX exceeds host driver max | hard-fail | T01-probe, T03-check-prereqs, T05-base-smoke |
| TS-005 | uv multi-index resolver requires --index-strategy unsafe-best-match | hard-fail | T04-build, T10-bench-rebuild |
| TS-006 | NVIDIA cuda image tag scheme changed at 12.4 (cudnn no digit) | hard-fail | T02-render-base, T04-build |
| TS-008 | setuptools >= 81 removed pkg_resources; pin <81 for legacy users | hard-fail | T04-build, T05-base-smoke, T10-bench-rebuild, T12-smoke-l2 |
| TS-009 | TORCH_CUDA_ARCH_LIST must be set when building CUDA cpp_extension packages | hard-fail | T04-build, T10-bench-rebuild |
| TS-010 | lerobot/diffusers/transformers/peft re-resolve torch and numpy; pin in last layer | hard-fail | T04-build, T10-bench-rebuild, T12-smoke-l2 |
| TS-011 | gym==0.21.0 sdist trips PEP-440 strict parsers (trailing dot) | hard-fail | T04-build, T10-bench-rebuild |
| TS-012 | requirements.txt 'mujoco' without pin selects sdist with MUJOCO_PATH check | hard-fail | T04-build, T12-smoke-l2 |
| TS-013 | 'soft optional' deps (robosuite_models, mimicgen) are de-facto required | warn | T12-smoke-l2, T13-smoke-l3 |
| TS-014 | SAPIEN downloads physx GPU binary at runtime; mount /root/.sapien | warn | T05-base-smoke, T12-smoke-l2, T13-smoke-l3 |
| TS-015 | SAPIEN headless requires Vulkan ICD env + libvulkan1 | warn | T05-base-smoke, T12-smoke-l2 |
| TS-016 | closed-source IsaacGym must be sibling-mounted from host | hard-fail | T03-check-prereqs, T04-build, T05-base-smoke |
| TS-017 | common pyproject typos resolve to stub packages | warn | T01-probe, T04-build, T10-bench-rebuild |
| TS-018 | PyPI name != Python import name; smoke must use the right name | warn | T05-base-smoke, T12-smoke-l2 |
| TS-019 | smoke test must use importlib.metadata.version, not pkg.__version__ | warn | T05-base-smoke, T12-smoke-l2 |
| TS-020 | uv-managed venv has no 'pip' binary; use 'uv pip' or 'python -m pip' | warn | T05-base-smoke, T12-smoke-l2 |
| TS-021 | upstream __init__.py calls input() or loads assets at import time | warn | T05-base-smoke, T12-smoke-l2, T13-smoke-l3 |
| TS-022 | tail -f /dev/null + entrypoint editable install race | warn | T05-base-smoke, T11-smoke-l1, T12-smoke-l2 |
| TS-023 | (OBSOLETE) classify.py deleted; classification now semantic in env-generator agent | obsolete | T06-classify |
| TS-024 | python_requires lower-bound is unreliable; check pyproject/.python-version/CI first | warn | T01-probe |
| TS-025 | conda_env.yaml-only repos need semi-automated migration to uv/pip | warn | T01-probe |
| TS-026 | Dockerfile multi-line RUN parser foot-guns | warn | T02-render-base, T04-build |
| TS-027 | README vs setup.py vs conda_env.yaml disagree on versions | warn | T01-probe |
| TS-028 | benchmark soft-deps detected via stderr WARNING scan | warn | T12-smoke-l2, T13-smoke-l3 |
| TS-029 | smoke must support strict / partial-degraded / blocked grades | info | T05-base-smoke, T11-smoke-l1, T12-smoke-l2, T13-smoke-l3 |
| TS-030 | 'imports mujoco' alone is not a benchmark signal; require dual signals | warn | T06-classify |
| TS-033 | IL template's env.get_observation fallback breaks robosuite envs | hard-fail | T08-il-templates, T12-smoke-l2, T13-smoke-l3 |
| TS-034 | policy_websocket → msgpack silently downgrades numpy | hard-fail | T09-bench-extend, T10-bench-rebuild, T12-smoke-l2 |
| TS-035 | docker-compose.serve.yaml lacks --mock / --port toggles | warn | T11-extend-docker, T13-smoke-l3, T14-integration |
| TS-036 | BENCHMARK_PROPRIO_REGEX["maniskill"] included extra.* (task-specific) | warn | T13-smoke-l3, T15-spec-capture |
| TS-037 | capture_spec.py controller introspection misses ManiSkill | warn | T15-spec-capture |
| TS-038 | IL template missing sys.path bootstrap → ModuleNotFoundError on nested-pkg layouts | warn | T08-il-templates, T13-smoke-l3 |
| TS-042 | render_base.py must shlex.quote install_plan args; `<81` parsed as shell redirection | hard-fail | T02-render-base, T04-build |
| TS-043 | torch wheel built against newer CUDA than host driver supports → `cuda_available=False` | hard-fail | T02-render-base, T05-base-smoke, T12-smoke-l2 |

## Statistics
- Total recipes: 37
- Severity breakdown — hard-fail: 16, info: 1, warn: 20
- Coverage by task:
  - T01-probe: 5
  - T02-render-base: 5
  - T03-check-prereqs: 2
  - T04-build: 11
  - T05-base-smoke: 11
  - T06-classify: 2
  - T09-bench-extend: 1
  - T10-bench-rebuild: 7
  - T11-extend-docker: 1
  - T11-smoke-l1: 2
  - T12-smoke-l2: 13
  - T13-smoke-l3: 5
