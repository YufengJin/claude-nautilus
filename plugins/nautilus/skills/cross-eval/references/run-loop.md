# Running the two sides in containers

Read this before starting either side in a container, and for the benchmark-tree baseline.
If both sides run as plain processes on one host, only *Finding the two trees*, *Keeping the
benchmark tree clean*, *Ports* and *Teardown* apply.

## Finding the two trees

Derive both from the workspace; do not wait for an argument.

1. Any path the request names.
2. The container mounts, when they exist: `/app` is the policy tree, `/app_bench` the
   benchmark tree.
3. Otherwise the working directory and its immediate subdirectories: a repo holding
   `checkpoints/` or `scripts/policy_server.py` is the policy side; one holding
   `.nautilus/benchmark-spec.json`, `bddl/` or `tasks/` + `envs/` is the benchmark side.

Two candidates: take the one whose markers are complete, naming both. None: stop and
report each lookup, its result and what a caller must supply.

## Where each side runs

Both compose profiles — the benchmark's `docker-compose.headless.yaml` and serve-policy's
`docker-compose.serve.yaml` — use `network_mode: host`. The server binds
`127.0.0.1:<port>` in the host's port namespace and the client dials `127.0.0.1:<port>`,
from a container or from the host. That is the namespace `pick_endpoint.py` checks, so the
port it returns is the one to pass as `PORT=`. Set `HOST=0.0.0.0` only when the client is
on a bridge network or another machine; that exposes the port.

The client's `--log-dir <run dir>` is the run directory itself, wherever the client runs,
so its results and trace land there as written, never copied in from elsewhere. A client
in a container therefore runs in one it starts for the purpose, under a project of its own,
with the run directory mounted at the same path:

```
docker compose -p <name>-client -f <bench>/docker/docker-compose.headless.yaml run --rm \
  -v <run dir on the daemon's host>:<run dir> <service> <client command>
```

On the daemon's host the two paths are the same.

## Bringing a side up without touching anything else

Run `scripts/pick_endpoint.py --name <base>` with the compose file's `container_name` as
the base. If that name is taken it returns the first free `<base>-<n>`; set it as
`container_name` in the policy-side override (below). Pass the returned name as `-p`. A
`container_name_note` means Docker could not be asked: the name is unchecked and
`container_name_collided` is `null`. Never `docker rm -f` a collision: that container
belongs to somebody, possibly to a concurrent run of this same skill.

Start detached, then wait on readiness rather than on a sleep:

```
PORT=<port> docker compose -p <name> -f <policy>/docker/docker-compose.serve.yaml \
  [-f <policy>/docker/cross-eval-<benchmark>.yaml] up -d
timeout 300 sh -c 'until curl -sf http://127.0.0.1:<port>/readyz >/dev/null; do sleep 2; done'
```

Only `200 READY` from `/readyz` means the server is up: the policy is loaded and can
serve. `/healthz` returns `200 OK` as soon as the process is listening. Both answer while
inference is in flight, so neither says whether a rollout is still running. Keep the wait
bounded: if it exits non-zero, the server was not ready in time. That is a `server_start`
failure, and its container log is the evidence.

## Keeping the benchmark tree clean

The benchmark tree is an input. Anything this skill leaves in it corrupts the next run and,
in an experiment, the measurement.

- **Eval logs go to the run directory**, never to a path inside the benchmark tree.
- **The run leaves no file there**, ignored and generated files included.
- **Any compose override lives on the policy side.** Write
  `<policy>/docker/cross-eval-<benchmark>.yaml` and pass it with a second `-f`; do not
  edit the benchmark's own compose file.

Verify at the end: `git -C <bench> status --porcelain --untracked-files=all --ignored`
must print what it printed before the run. Capture that baseline before starting the
client, not before delegating to `package-benchmark`, whose job legitimately includes
writing there.
If the tree has no `.git`, say so in the summary instead of inventing a check.

## Ports

`pick_endpoint.py` binds the candidate port to test it, then releases it, so a port it
reports free can still be taken by something else a second later. Start the server
promptly after picking.

An explicitly requested port that is busy is an error, not an invitation to move: the
number was chosen by whoever is going to connect. Report it with what holds the port
(`ss -ltnp 'sport = :<port>'`) and stop.

## Teardown

Do not tear either side down after a successful run. Whoever reads the summary needs to
be able to attach to the server, re-run the client, and see the same numbers. Stopping the
containers destroys the only reproduction that was ever verified.

Do stop a side you started that then failed to come up, and only that side, by the exact
name you gave it.
