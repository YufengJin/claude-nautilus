# IsaacGym

Read this when `probe.json:quirks` contains `is_isaacgym`. IsaacGym Preview 4 is closed source
under a licence that forbids redistribution, it was last built against Python 3.8 and
CUDA 11.8, and it is end-of-life upstream in favour of Isaac Lab. Everything below follows from
those three facts.

## What the probe already decided

`is_isaacgym` is a **hard override**, applied after every other quirk. The probe forces:

- Python 3.8
- CUDA 11.8, cuDNN 8, Ubuntu 20.04
- the `runtime` base variant, and it *removes* `needs_devel_base` and `needs_torch_cuda_arch`
  if an earlier rule had set them

An explicit `--python` or `--cuda` on the command line still wins, because CLI overrides are
applied last. Do not use that to "modernise" the image: Preview 4 ships prebuilt `.so` files
linked against Python 3.8, so a 3.10 image gives an `ImportError` on `isaacgym._bindings` that
no amount of pip work will fix.

The renderer also, without being asked:

- writes `docker/setup.sh` from the IsaacGym template
- adds a sibling mount `../../isaacgym → /workspace/isaacgym` to both compose files

## The sibling mount, and why the tarball is not in the image

The licence forbids redistributing the tarball, so it cannot be baked into an image that might
be pushed. It lives beside the repo on the host and is mounted at runtime:

```
<parent>/
  <repo>/          the repo being dockerized
  isaacgym/        Preview 4, extracted; must contain python/setup.py
```

`docker/setup.sh` obtains it if it is missing, by pulling the community image
`uvarc/isaacgym:1.0.preview4-cuda11` (~2 GB, once) and `docker cp`-ing `/opt/isaacgym` out of a
created-but-never-started container. That is a distribution workaround, not a blessing: if the
user already has a licensed tarball, extract that instead and skip the pull.

Because the mount only exists at runtime, `uv pip install -e /workspace/isaacgym/python`
**cannot** be an `installation_steps` entry. It belongs in `post_install_hooks` behind an
existence guard:

```json
{"kind": "shell", "when": "first_run",
 "cmd": "if [ -d /workspace/isaacgym/python ]; then cd /workspace/isaacgym/python && uv pip install -e .; else echo 'WARN: isaacgym not mounted'; fi"}
```

## Running setup.sh

```bash
bash <repo>/docker/setup.sh
```

Four stages: obtain IsaacGym if absent, `docker compose build`, `docker compose up -d`, then
wait for `/tmp/entrypoint_done` (up to 600 s — the first editable install is slow) and check
that the repo's package imports. It is idempotent, and it deliberately does not check host
prerequisites; run `docker/check_prereqs.sh` separately.

Use `setup.sh` instead of building by hand. Its extraction step traps on exit so a failed
`docker cp` does not leave a stray created container behind — hand-rolling that step is exactly
how orphaned containers accumulate.

## Gotchas specific to this path

- **`libpython3.8.so.1.0: cannot open shared object file`.** IsaacGym's bindings dlopen
  libpython at runtime. Add the interpreter's lib directory to `LD_LIBRARY_PATH` in the
  Dockerfile — under uv that is `/opt/venv/lib`, and the file itself lives wherever uv put the
  3.8 toolchain. Find it with `find / -name 'libpython3.8.so*' 2>/dev/null` inside the
  container rather than guessing the path.
- **`ImportError: numpy.core.multiarray failed to import`.** Preview 4 predates NumPy 2 and
  breaks against it. Pin `numpy<2` in the plan and quote the constraint in
  `evidence.ambiguities`.
- **`AttributeError: module 'numpy' has no attribute 'float'`.** Same era, different removal.
  Either pin `numpy<1.24` or patch the call site — pinning is less invasive and easier to
  explain in the receipt.
- **IsaacGym must be imported before torch.** Its own examples do this and it is not
  negotiable; importing torch first produces a segfault or a CUDA context error with no useful
  message. If the repo's entry scripts get the order right, leave them alone.
- **Tier 2 will report failures that are not yours to fix.** The AST import probe does not know
  about the import-order rule, so `import isaacgym` may fail inside a batch that imported torch
  first. Check the per-import fallback results before concluding the image is broken.
- **The `nvidia/cuda:11.8` base is old enough that `apt-get update` can fail** on repositories
  that have since rotated keys. If it does, the fix is a fresher patch tag from the same 11.8
  minor, not a jump to CUDA 12.

## When to stop

If the repo targets Isaac Lab or Isaac Sim rather than IsaacGym Preview 4, none of this
applies — those ship their own containers and their own licence terms, and the right move is to
follow upstream's container instructions rather than render one here. Say so and stop.
