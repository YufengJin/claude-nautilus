# The registry

Read this at step 7, when a packaged benchmark is to be published, or at step 0 when one is
already registered.

The registry is an MCP server, not a file. Query it through its tools
(`skills/nautilus-router/references/registry-tools.md`) and never read or edit
`mcp/nautilus/data/*.yaml` directly: it is read-only by design, and every write is a git diff
a human reviews.

## Checking the pin before trusting an entry

A registry entry's image and spec were built from exactly the tree it names. Adopting either
onto a divergent checkout mismatches them silently, because everything still starts. Apply
*The source pin* in `nautilus-router` first.

## Publishing

Submission **publishes and registers**. It does not touch the benchmark repository: no commit,
no push, no edit to `docker/docker-compose*.yaml`. The compose default stays at
`${IMAGE:-<slug>:local}` and pulling the published image is opt-in:

```bash
IMAGE=<user>/<name>:latest docker compose -p <slug> -f docker/docker-compose.headless.yaml up -d
```

Before anything else, gather and show the user what will happen. Hard-fail, without doing any
work, when: the working tree is dirty; the local branch is ahead of its remote; the remote
branch is unreachable; Docker Hub is not logged in; the local image named by the compose file
does not exist; or the registry already has an entry with this name.

The GitHub user (from the repo's remote) and the Docker Hub user (from `docker info`) are
different identities: the first is `--user-id`, the second `--docker-user`.

The submission names its spec, and the spec must already be in the registry: copy
`<repo>/.nautilus/benchmark-spec.json` to `mcp/nautilus/specs/benchmarks/<name>.json` first,
with a `provenance` block, which every registry spec must carry.
That file is what lets the policy side read the obs/action layout through
`get_benchmark_spec`; a benchmark with no spec is an image nobody can target. Only when there
is genuinely none to give (an IsaacGym short-circuit, say) pass `--spec-absent-reason` with
a sentence the reader of an empty `get_benchmark_spec` can act on.

Then, on one confirmation:

```bash
docker tag  <local_image> <docker_user>/<name>:latest
docker push <docker_user>/<name>:latest
docker image inspect --format '{{join .RepoDigests " "}}' <docker_user>/<name>:latest

python3 "${CLAUDE_PLUGIN_ROOT}/lib/registry/registry_submit.py" \
    --name <name> \
    --user-id <github_user> --docker-user <docker_user> \
    --github <remote_url> --branch <default_branch> --commit <short_sha> \
    --image-digest <the sha256:… of the <docker_user>/<name>@sha256:… entry of that line> \
    --category il|rl|mixed --spec <name> --notes "<one line>"
```

That appends a `status: unverified` entry and prints the git commands to open a pull request.
Run those yourself only if asked; printing them and letting the user commit is the default.

On failure, **do not roll back**. No `git reset --hard`, no `docker rmi`. Print which steps
completed, the stderr verbatim, and what is left to do. `docker push` is idempotent.

## Verifying

`verified` means the image the entry's `image_digest` names passed the smoke tests
(`references/smoke-tests.md`) on this host; whether others can pull it is the separate
`image_pullable` field. That image is local under the entry's `image` tag where it was pushed
from, and anywhere else after `docker pull <image>`. With it smoke-tested, a maintainer runs:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/lib/registry/registry_verify.py" --name <name> [--verified-at YYYY-MM-DD] [--dry-run]
```

It inspects the local image tagged as the entry's `image`, fills `image_id` and `size` from
it and flips the status. It exits non-zero, writing nothing, if that image is not local or
the entry's `image_digest` is neither its id nor one of its RepoDigests. Print its output
verbatim, never type the numbers in by hand, and leave the commit to the user. `--dry-run`
prints the whole file instead of writing it; save that output and validate it in place of
the real file:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/lib/ci/validate_registry.py" --benchmarks <saved output>
```

Until verification, nothing about the local setup changes: the registry is a discovery index,
not a runtime dependency.
