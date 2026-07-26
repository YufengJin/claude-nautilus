# The registry

Read this at step 7, when a packaged benchmark is to be published, or at step 0 when one is
already registered.

The registry is an MCP server, not a file. Query it through its tools and never read or edit
`mcp/nautilus/data/*.yaml` directly: it is read-only by design, and every write is a git diff
a human reviews.

| Tool | Use |
|---|---|
| `list_benchmarks` | Browse. Takes `status` (`verified`, `unverified`, or null for all) and `category`. Print its `formatted_table` verbatim rather than paraphrasing — it is already the answer. |
| `lookup_benchmark` | Resolve a name or a GitHub URL to an entry, fork-tolerantly. |
| `get_benchmark_spec` | The obs/action spec of a verified benchmark, for the policy side. |

## Checking the pin before trusting an entry

A registry entry names a repository and a commit, and its image and spec were built from
exactly that tree. Adopting either onto a divergent checkout mismatches BDDL paths,
entry points and the rendered compose file — silently, because everything still starts.

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/skills/package-benchmark/scripts/check_source_pin.py" \
    --repo <repo> --expect-remote <entry.github> --expect-commit <entry.commit>
```

Three outcomes:

- **match** (exit 0) — proceed.
- **absent** (exit 0, warning) — the tree has no `.git`. Proceed with what is mounted and
  record the warning in `history.md`. This is the ordinary case inside an evaluation harness,
  which rsyncs the source in and deletes `.git` on purpose.
- **differ** (exit 1) — report both values and stop. Ask which tree is wanted.

**Never re-clone to resolve a mismatch, and never delete the checkout.** The earlier version
of this instruction ordered `rm -rf <repo>; git clone …` on any non-match. Because the harness
strips `.git`, the check could never match, so it demanded a clone on every single run — and
the bolded "do not skip this step" overrode the harness's own explicit instruction not to
download anything. That is why the third branch exists and why nothing here is destructive.

## Publishing

Submission **publishes and registers**. It does not touch the benchmark repository: no commit,
no push, no edit to `docker/docker-compose*.yaml`. Overwriting the compose default with a
maintainer-prefixed image tag leaks that prefix into everyone's checkout and breaks
reproducibility for anyone who is not you. The compose default stays at
`${IMAGE:-<slug>:local}` and pulling the published image is opt-in:

```bash
IMAGE=<user>/<name>:latest docker compose -f docker/docker-compose.headless.yaml up -d
```

Before anything else, gather and show the user what will happen. Hard-fail, without doing any
work, when: the working tree is dirty; the local branch is ahead of its remote; the remote
branch is unreachable; Docker Hub is not logged in; the local image named by the compose file
does not exist; or the registry already has an entry with this name.

The GitHub user (from the repo's remote) and the Docker Hub user (from `docker info`) are
different identities and are used for different fields. Conflating them puts the wrong owner
in the registry.

Then, on one confirmation:

```bash
docker tag  <local_image> <docker_user>/<name>:latest
docker push <docker_user>/<name>:latest

python3 "${CLAUDE_PLUGIN_ROOT}/lib/registry/registry_submit.py" \
    --kind benchmark --name <name> \
    --user-id <github_user> --docker-user <docker_user> \
    --github <remote_url> --branch <default_branch> --commit <short_sha> \
    --image-digest <digest from docker manifest inspect> \
    --category il|rl|mixed --notes "<one line>"
```

That appends a `status: unverified` entry and prints the git commands to open a pull request.
Run those yourself only if asked; printing them and letting the user commit is the default.

On failure, **do not roll back**. No `git reset --hard`, no `docker rmi`. Print which steps
completed, the stderr verbatim, and what to do next. `docker push` is idempotent, so re-running
after fixing authentication is safe.

## Verifying

A maintainer graduates the entry once the image is pullable:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/lib/registry/registry_verify.py" --kind benchmark --name <name>
```

It fills `image_id` and `size` from `docker image inspect` and flips the status. If the image
is not local it exits non-zero with a `docker pull` hint — surface that rather than
substituting numbers from somewhere else. Print its output verbatim and leave the commit to
the user.

For an IL benchmark, the last verification step is copying
`<repo>/.nautilus/benchmark-spec.json` into `mcp/nautilus/specs/benchmarks/<name>.json`, which
is what lets the policy side read the obs/action layout through `get_benchmark_spec`. A
verified benchmark with no spec is an image nobody can target.

Until verification, nothing about the local setup changes: the registry is a discovery index,
not a runtime dependency.
