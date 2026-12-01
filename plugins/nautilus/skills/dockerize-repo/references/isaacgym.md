# IsaacGym

Read this when `probe.json:quirks` contains `is_isaacgym`. IsaacGym Preview 4 is closed source,
and its licence forbids redistribution.

## What the probe and the renderer decide

`is_isaacgym` is a **hard override**, applied after every other quirk, that fixes the stack
Preview 4 is built for:

- Python 3.8
- CUDA 11.8, cuDNN 8, Ubuntu 20.04
- the `runtime` base variant, with `needs_devel_base` and `needs_torch_cuda_arch` removed

`--python`, `--cuda` and `--cuda-variant` still win over it; do not use them to modernise the
image. The renderer also writes `docker/setup.sh` and adds a sibling mount,
`../../isaacgym → /workspace/isaacgym`, to both compose files.

## The sibling mount

IsaacGym lives beside the repo on the host and is mounted at runtime. It is never in the image,
because the image may be pushed:

```
<parent>/
  <repo>/          the repo being dockerized
  isaacgym/        Preview 4, extracted; must contain python/setup.py
```

If the user has a licensed tarball, extract it there before running `setup.sh`. Otherwise
`setup.sh` pulls the community image `uvarc/isaacgym:1.0.preview4-cuda11` (~2 GB, once) and
copies `/opt/isaacgym` out of a container it creates, never starts, and removes, even on
failure. That copy grants no licence.

The mount exists only at runtime, so `/workspace/isaacgym/python` is installed by a
`post_install_hooks` entry, never by an install step. As for any sibling mount, when it is
absent the hook prints a warning and the container still starts.

## Running setup.sh

`setup.sh` replaces `smoke_test.py --build --up` in step 4; do not build by hand, and run it
before anything else starts the container. The tag, container-name and bind-source checks of
step 4 still come first, except that `setup.sh` provides `../isaacgym` itself.

```bash
bash <repo>/docker/check_prereqs.sh
bash <repo>/docker/setup.sh
```

Four stages: obtain IsaacGym if absent, `docker compose build`, `docker compose up -d` then wait
up to 600 s for `/tmp/entrypoint_done`, and check that the repo's package imports. It is
idempotent and does not check host prerequisites. Then run the tiers as step 4 says.

## Acceptance, on top of the skill's

- `python --version` in the container reports 3.8.
- `import isaacgym` succeeds in a fresh process, from `/`, and resolves under
  `/workspace/isaacgym/`.
- One of the repo's own entry scripts, its import order unchanged, gets past its imports in one
  process. Tier 2 does not show this: it imports modules alphabetically, then one per process
  when that fails.
- The image holds no IsaacGym files; this prints nothing:

  ```bash
  docker run --rm --entrypoint find <image> / -xdev \
    \( -name gymapi.py -o -name 'gym_*.so' -o -iname '*isaac*gym*.tar*' \)
  ```

## When to stop

If the repo targets Isaac Lab or Isaac Sim rather than IsaacGym Preview 4, none of this
applies. Those ship their own containers under their own licence terms: say so, point to
upstream's container instructions, and stop.
