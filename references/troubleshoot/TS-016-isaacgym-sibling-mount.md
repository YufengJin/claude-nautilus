---
ts_id: TS-016
slug: isaacgym-sibling-mount
title: closed-source IsaacGym must be sibling-mounted from host
applies_to_tasks: [T03-check-prereqs, T04-build, T05-base-smoke]
symptom_signatures:
  - regex: 'No module named .isaacgym.'
  - regex: 'IsaacGym NOT found at /opt/'
  - regex: 'from isaacgym import gymapi'
  - regex: 'IsaacGym_Preview_4_Package'
severity: hard-fail
---

# TS-016: IsaacGym sibling-mount pattern

## Symptom
Build succeeds but smoke fails:

```
[FAIL] IsaacGym NOT found at /opt/IsaacGym_Preview_4_Package/isaacgym/python
ModuleNotFoundError: No module named 'isaacgym'
File ".../bidexhands/utils/config.py", line 12, in <module>
    from isaacgym import gymapi
```

## Root cause
IsaacGym Preview 4 is closed-source. NVIDIA distributes it as a tarball requiring a developer-account login at https://developer.nvidia.com/isaac-gym. It cannot be `docker pull`-ed, `pip install`-ed, or `git clone`-ed. The only practical install path is to mount the unpacked tarball into the container as a sibling volume and `pip install -e` it from inside.

## Fix
Three pieces, all renderer-injected when isaacgym signal is detected:

1. **Dockerfile snippet** — apt install `libpython3.8-dev`, set `LD_LIBRARY_PATH`. Forces Python 3.8 + Ubuntu 20.04 base.
   ```dockerfile
   RUN apt-get install -y libpython3.8-dev
   ENV LD_LIBRARY_PATH=/opt/isaacgym/python/isaacgym/_bindings/linux-x86_64:$LD_LIBRARY_PATH
   ```

2. **compose snippet** — sibling mount.
   ```yaml
   volumes:
     - ${ISAACGYM_ROOT:-/opt}/isaacgym:/opt/isaacgym
   ```

3. **entrypoint snippet** — detect-and-install on first run.
   ```bash
   if [ -f /opt/isaacgym/python/setup.py ]; then
       uv pip install -e /opt/isaacgym/python
   else
       echo "ERROR: IsaacGym not mounted. See README."
       exit 1
   fi
   ```

## Implementation
Recipe documented here; renderer integration is on the next env-generator pass. Pre-build host check (T03-check-prereqs) should `ls` common locations (`/mnt/.../IsaacGym_Preview_4_Package.tar.gz`, `${HOME}/Downloads/`, `/opt/`) and either find the tarball or red-warn the user in `README.md` and `history.md`.

The same pattern generalizes to any closed-source robotics dep: mujoco-py mjpro150, NVIDIA Isaac Sim binaries, certain Pinocchio releases.

## Cross-references
- Bug log: `bug-logs/04-dexteroushands.md` Bug-L3-1, Bug-L3-2
- skill-improvements.md: P3-1
- Karpathy guideline: surface assumptions — closed-source binaries are an explicit user prerequisite, not a silent failure
