# Running the two sides in containers

Read this when a containerised side will not come up, or when the benchmark tree gains
files it should not have. If both sides run as plain processes on one host, none of this
applies — start the server, probe it, run the client.

## Where each side runs

The policy server and the benchmark client are two processes that must reach each other
over TCP. Three arrangements work, in order of preference:

1. **Both as processes on one host.** Simplest. The client connects to `127.0.0.1:<port>`.
2. **Server in a container with the port published, client on the host** (or the reverse).
   The containerised side publishes `-p <port>:<port>`; the other side dials the host
   address. From inside a container, the host is `host.docker.internal` where the runtime
   provides it, otherwise the bridge gateway from `docker network inspect bridge`.
3. **Both in containers on one user-defined network**, addressing each other by service
   name. Only worth it when both images already exist.

Do not reach for `network_mode: host` reflexively. It removes the port namespace, so two
runs on one machine collide on the same port, and it makes `pick_endpoint.py`'s answer
meaningless.

## Bringing a side up without touching anything else

Take the container name from `scripts/pick_endpoint.py --name <base>` and use it. If the
base name was taken it hands back `<base>-2`; run under that. Never `docker rm -f` a
collision — a container that was already there belongs to somebody, possibly to a
concurrent run of this same skill.

Start detached, then wait on readiness rather than on a sleep:

```
docker run -d --name <name> --gpus all -p <port>:<port> <image> <server cmd>
until curl -sf http://127.0.0.1:<port>/readyz >/dev/null; do sleep 2; done
```

`/readyz` returns `200 READY` only once the policy is loaded and able to serve;
`/healthz` returns `200 OK` as soon as the process is listening, which is earlier than you
want. Both answer while inference is in flight, so neither is a useful liveness proxy for
"is a rollout still running". Cap the wait — a model that has not loaded in a few minutes
has usually failed, and the container's own log will say so.

If neither endpoint answers, read the container's log before changing anything. A server
that exits during model load leaves a traceback there and nothing on the socket.

## Keeping the benchmark tree clean

The benchmark tree is an input. Anything this skill leaves in it corrupts the next run and,
in an experiment, the measurement.

- **Eval logs go to the run directory**, never to a path inside the benchmark tree. When
  the client insists on writing under its own tree, bind-mount the run directory over the
  path it writes to.
- **Set `PYTHONDONTWRITEBYTECODE=1`** in the benchmark container's environment, or the run
  scatters `__pycache__` through a read-only-by-intent tree.
- **Any compose override lives on the policy side.** Write
  `<policy>/docker/cross-eval-<benchmark>.yaml` and pass it with a second `-f`; do not
  edit the benchmark's own compose file.

Verify at the end: `git -C <bench> status --porcelain --untracked-files=all` must be
unchanged from before the run. Capture the baseline before starting the client — not
before delegating to `package-benchmark`, whose job legitimately includes writing there.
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

## GPUs

Both sides may need the GPU: the policy for inference, the benchmark for rendering. Pass
`--gpus all` to each. If they contend for memory, run the benchmark's renderer on EGL
rather than shrinking the episode count — reducing the run to fit the hardware changes the
measurement, which the anti-fabrication rule forbids.
