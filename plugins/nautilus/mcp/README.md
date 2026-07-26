# The nautilus registry

A small, curated, read-only index of simulation benchmarks: for each one, a
source pin, a published container image where there is one, and an
observation/action spec precise enough for a policy to bind to without a
hand-written adapter.

It is exposed as an MCP server (`nautilus/server.py`) rather than as files a
skill reads, because a tool boundary is what keeps "what the registry says" a
single answer. Skills are told never to open `data/` or `specs/` directly.

## What it holds, and what it deliberately does not

**Benchmarks only.** There is no policy registry. There used to be a
`policies.yaml`, three tools over it, and four example policy specs; the file
contained the literal text `policies: []` for the registry's entire life, so
`list_policies` returned zero rows and `lookup_policy` returned "not found" for
every input ever passed to it, while `get_policy_spec` happily returned specs
for policies that by the other two tools did not exist.

That half was removed rather than filled, for three reasons.

1. No policy server image has been verified. The images that exist on the
   development host are the eval harness's own agent shells and one image an
   agent built an hour ago on top of one of them. Registering either would be
   inventing a result, which is the first thing this plugin tells an agent never
   to do.
2. A tool that can only answer "not found" is worse than no tool. The model
   spends a turn learning nothing and reads the negative as "this policy is not
   supported".
3. The concept lost its meaning. `list_policies` filtered on
   `compatible_benchmarks`, a hand-maintained list. Under the policy-websocket
   handshake the server states its contract, the benchmark states its
   observations, and the negotiated result decides compatibility per connection.
   A stored list is a prediction, not a fact.

`specs/policies/_schema.json` survives, because `train-policy` validates a
repo-local `<repo>/.nautilus/policy-spec.json` against it. That is a per-repo
artifact, not registry data.

## Tools

| Tool | Arguments | Returns |
|---|---|---|
| `list_benchmarks` | `status` (default `"verified"`, `null` for all), `category` (`il`/`rl`/`mixed`) | `{count, benchmarks, formatted_table}` |
| `lookup_benchmark` | `name_or_url` | `{found: true, benchmark, match_type}` or `{found: false, reason}` |
| `get_benchmark_spec` | `name` | `{found: true, spec}` or `{found: false, reason}` |

`lookup_benchmark` tries, in order: exact name, exact GitHub URL, the URL's
basename against the entry name case-insensitively, then both sides lowercased
with trailing digits and punctuation stripped. The last rule is why a fork at
`github.com/someone/ManiSkill3` finds `maniskill`. `match_type` tells you which
rule fired, so a surprising hit is legible rather than magic.

Every negative carries a `reason`. A bare `{"found": false}` is
indistinguishable from a broken tool, and it cost this project an entire
experiment row: `lookup_benchmark("gym-aloha")` returned one, the agent had no
way to tell "unknown benchmark" from "registry unavailable", and the cell was
void. `get_benchmark_spec` now also sets `registered: true` when the benchmark
exists but ships no spec on purpose, so the two cases never look alike.

`name` in `get_benchmark_spec` is an entry name, not a path; `../` is refused.
It used to be joined unchecked, and `get_benchmark_spec("../policies/openpi")`
returned a policy spec.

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

- `status: verified` means the image exists and the digest was read off it.
  `image`, `image_id`, `image_digest`, `size` and `verified_at` are then all
  required and non-empty. `list_benchmarks` shows only these by default.
- `status: unverified` means there is no image yet. The source pin and any spec
  are still usable, and packaging one is most of what is left.
- `spec: <name>` points at `specs/benchmarks/<name>.json`, which must exist and
  validate. `spec: null` requires a `spec_absent_reason` that
  `get_benchmark_spec` returns verbatim.
- Dates are quoted. Unquoted `2026-05-03` is a `datetime.date` to PyYAML, and a
  plain `json.dumps` of the entry then raises `TypeError`.

`lib/ci/validate_registry.py` enforces all of that, plus: no orphan spec files,
every spec carries a `provenance` block, every spec's `benchmark_name` matches
its entry, and every tool answers consistently with the data. Run it before
opening a registry PR; CI runs it on every push.

## Adding an entry

The registry is read-only at runtime. Adding one is a repo change under review:

```bash
python3 lib/registry/registry_submit.py --name <name> --user-id <gh-user> \
    --github <url> --branch <branch> --commit <sha> --category il \
    --docker-user <hub-user> --image-digest sha256:<...> \
    --spec <name>                        # or --spec-absent-reason "<why>"
# once the image is pushed and pullable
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

**OpenHands** is the awkward one. Its documented mechanism for an AgentSkills
skill is a `.mcp.json` sibling to `SKILL.md`, and one is shipped: every skill
directory carries a symlink to `mcp/nautilus/openhands.mcp.json`, which uses the
`${SKILL_ROOT}` variable OpenHands expands. That declaration is parsed and
validated on skill load — but on the SDK version tested here, `Skill.mcp_tools`
is stored and never attached to the agent, so it does nothing yet. What works
today is the CLI:

```bash
openhands mcp add nautilus --transport stdio -- \
    uv run --no-project /abs/path/plugins/nautilus/mcp/nautilus/server.py
```

which writes `$OPENHANDS_PERSISTENCE_DIR/mcp.json` (default `~/.openhands/`).
The shipped symlinks cost nothing and start working the moment the SDK honours
them.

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
