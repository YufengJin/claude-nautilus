# The nautilus registry

A small, curated, read-only index of simulation benchmarks: for each one, a
source pin, a container image where there is one, and an
observation/action spec precise enough for a policy to bind to without a
hand-written adapter.

It is exposed as an MCP server (`nautilus/server.py`) rather than as files a
skill reads, because a tool boundary is what keeps "what the registry says" a
single answer. Skills are told never to open `data/` or `specs/` directly.

**Benchmarks only.** There is no policy registry: no policy server image has
been verified, a tool that can only answer "not found" is worse than no tool,
and a stored compatibility list is a prediction. Compatibility is decided per
connection by the policy-websocket handshake.

## Tools

`list_benchmarks`, `lookup_benchmark` and `get_benchmark_spec`. Their
model-facing descriptions are the docstrings in `nautilus/server.py`
(`lib/ci/check_mcp_tools.py` holds the surface to exactly these three); how an
agent should read the answers is in
`skills/nautilus-router/references/registry-tools.md`.

Two rules the code enforces and a reviewer should not loosen: every negative
carries a `reason` (a bare `{"found": false}` is indistinguishable from a broken
tool), and `get_benchmark_spec` takes an entry name, not a path, so `../` is
refused.

## The entry contract

```yaml
- name: libero
  status: verified          # or unverified
  category: il              # il | rl | mixed
  image: yufengjin/libero:latest
  image_id: 005a8ee480d5
  image_digest: sha256:28a5b57f…
  size: 9.52GB
  github: https://github.com/YufengJin/LIBERO
  branch: master
  commit: 49ffb15
  user_id: YufengJin
  submitted_at: '2026-05-04'
  verified_at: '2026-05-04'
  spec: libero              # or `null` plus spec_absent_reason
  notes: >-
    …
```

- `status: verified` means a maintainer built the image and verified it
  locally. Whether it can be pulled is `image_pullable`'s answer alone.
  A verified entry needs non-empty `image`, `image_id`, `image_digest`,
  `size` and `verified_at`. `list_benchmarks` shows only these by default.
- `status: unverified` means no maintainer has verified an image; a submitted
  entry may already name one. The source pin and any spec are still usable.
- `spec: <name>` points at `specs/benchmarks/<name>.json`, which must exist and
  validate. `spec: null` requires a `spec_absent_reason` that
  `get_benchmark_spec` returns verbatim.
- `image_pullable` is `true`, `false`, or absent when not checked. `false`
  (with `pullability_checked_at`, and optionally a `build` block recording a
  verified rebuild command) makes `lookup_benchmark` return an `image_hint` to
  rebuild from the entry's own pin.
- Dates are quoted. Unquoted `2026-05-03` is a `datetime.date` to PyYAML, and a
  plain `json.dumps` of the entry then raises `TypeError`. `github`, `branch`,
  `commit` and `user_id` must read back as strings, so a `1.10` or an all-digit
  commit is quoted too.

`lib/ci/validate_registry.py` enforces all of that, plus: no orphan spec files,
every spec carries a `provenance` block, every spec's `benchmark_name` matches
its entry, and every tool answers consistently with the data. Run it before
opening a registry PR; CI runs it on every push.

## The spec directories

- `specs/benchmarks/` is registry data, reached only through an entry's `spec:`
  field. `_schema.json` there is a symlink to
  `skills/package-benchmark/assets/benchmark-spec.schema.json`, so the registry
  and the skill that captures specs cannot hold them to different schemas.
  Registry specs must also carry a `provenance` block (optional in the schema):
  a reader of the registry was not at the capture, and `provenance.derived`
  says which fields were reasoned to rather than measured.
- `specs/benchmarks/unmigrated/` holds 2026-04-26 v1 captures that could not be
  carried into the v2 schema without inventing fields v1 never recorded. Nothing
  reads it; it is kept as real measurements to check a re-capture against.
- `specs/datasets/` and `specs/policies/` belong to `train-policy`: its dataset
  spec and policy training-block schemas (held by `tests/test_schemas.py`) and
  the captures it writes. Not registry data; no tool serves them.

## Adding an entry

The registry is read-only at runtime. Adding one is a repo change under review:

```bash
python3 lib/registry/registry_submit.py --name <name> --user-id <gh-user> \
    --github <url> --branch <branch> --commit <sha> --category il \
    --docker-user <hub-user> --image-digest sha256:<...> \
    --spec <name>                        # or --spec-absent-reason "<why>"
# once the pushed image, pulled where needed, has passed the smoke tests here
python3 lib/registry/registry_verify.py --name <name>
python3 lib/ci/validate_registry.py
```

Both scripts append or replace lines in place rather than round-tripping the
YAML, so the diff a reviewer sees is the entry and nothing else.

## Registering the server on each host

The launch command is the same everywhere:

```
uv run --no-project <plugin>/mcp/nautilus/server.py
```

`server.py` carries PEP 723 inline metadata, so `uv` reads the dependency list
out of the file itself and there is no second copy to drift. Under an
interpreter that already has `mcp` and `pyyaml`, `python3 server.py` also works.

**Claude Code** discovers `plugins/nautilus/.mcp.json` automatically when the
plugin is enabled. `${CLAUDE_PLUGIN_ROOT}` is expanded in MCP `command`, `args`
and `env`, so the file is portable across installs. Nothing to configure.

**Codex CLI** reads `[mcp_servers.<id>]` from `$CODEX_HOME/config.toml` and has
no plugin-root variable, so the path is absolute. Let the CLI write it:

```bash
codex mcp add nautilus -- uv run --no-project /abs/path/plugins/nautilus/mcp/nautilus/server.py
```

which produces exactly:

```toml
[mcp_servers.nautilus]
command = "uv"
args = ["run", "--no-project", "/abs/path/plugins/nautilus/mcp/nautilus/server.py"]
```

**OpenCode** reads the `mcp` object in `opencode.json`. `type` is required and
`command` is an array, never a string. Note that `${VAR}` is *not* expanded here
— only `{env:VAR}` and `{file:path}` are — so a shell-style variable would be
passed through literally:

```json
{
  "mcp": {
    "nautilus": {
      "type": "local",
      "enabled": true,
      "command": ["uv", "run", "--no-project", "/abs/path/plugins/nautilus/mcp/nautilus/server.py"]
    }
  }
}
```

**OpenHands** is registered through its CLI:

```bash
openhands mcp add nautilus --transport stdio -- \
    uv run --no-project /abs/path/plugins/nautilus/mcp/nautilus/server.py
```

which writes `$OPENHANDS_PERSISTENCE_DIR/mcp.json` (default `~/.openhands/`).
The skills that query the registry also ship a `.mcp.json` beside `SKILL.md`,
where OpenHands looks for a skill's own servers: a symlink to
`mcp/nautilus/openhands.mcp.json`, which uses the `${SKILL_ROOT}` variable
OpenHands expands. It does not replace the CLI registration.

No skill requires the registry to finish its work. If the tools are absent, say
so once and carry on.

## Querying it without MCP

`nautilus/registry.py` holds all the reading and has no MCP dependency. The
server is a thin wrapper over it, and so is the CI gate, which is what stops the
three from disagreeing.

```bash
python3 mcp/nautilus/registry.py list --status any
python3 mcp/nautilus/registry.py lookup https://github.com/huggingface/gym-aloha
python3 mcp/nautilus/registry.py spec libero
```

Exit 0 when the query succeeded, 1 when nothing matched, 2 when the registry
itself is broken. `--json` prints the same structure the tools return.
