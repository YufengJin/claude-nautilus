# Training runtime — discovery, universal discipline, scheduler shapes

Read this at step 4. The compute substrate is an unknown, not an assumption: local box or
cluster, Slurm or Kubernetes or bespoke. Establish it first, then apply the universal
discipline; the Slurm section applies only where the probe (or the user) says Slurm.

## Discover the substrate before any training command

Ask the user first — their rules beat anything you can probe: which machines, scheduler and
partition names, walltime/quota limits, storage layout (node-local fast disk vs shared/quota
filesystems), whether compute nodes have internet, submission etiquette, and any standing
"do not touch" jobs. If they have no rules to give, discover and write them down as the
campaign's rules:

- Scheduler: `command -v sbatch squeue sinfo` (Slurm), `kubectl get nodes` (k8s), `qstat`
  (PBS/SGE); none of these → assume bare-metal local runs.
- Hardware: `nvidia-smi` inventory per machine; CPU core count (it decides malloc-arena and
  worker defaults); RAM.
- Storage: `df -h` on the candidate output/data paths; find the node-local NVMe; check
  quotas before writing checkpoints measured in tens of GB.
- Network: can a compute node reach the internet? (On many clusters only login nodes can —
  downloads then happen there, and jobs need offline switches like `HF_HUB_OFFLINE=1`.)
- Environment: module system? (`module avail`) Container runtime allowed? A different CPU
  architecture than your workstation (aarch64 clusters invalidate x86 images and wheels)?
- Billing granularity: `scontrol show job` on the smoke, ReqTRES vs AllocTRES. Whole-node
  billing (one cluster billed `gres/gpu=1` as the 4-GPU node) inverts the "one GPU is
  cheaper" calculus: 4-GPU DDP at 3–4× throughput costs *less*.

Environment-build rules:

- Prefer the env recipe a **previous completed job on the same machine** actually ran over
  the site docs — a documented `module load` pair produced Python 3.9 with no torch.
- On a foreign CPU architecture, check wheel availability for *every* native dependency
  (`pip index versions <pkg>`) before building; a code path with a pyav backend beats
  patching a decoder, and a dead import (grep for uses of the alias) deserves a stub, not a
  build.
- A version pin is only real if installed **last** or with `--no-deps`: a later
  `pip install opencv-python-headless` moved numpy past its pin and the symptom surfaced in
  a *third* package (pyarrow's C ABI).

Numbers below were measured on one cluster (Slurm, 12h walltime, GH200 nodes, ~300 cores,
offline compute nodes) — adapt numbers, keep shapes.

## Universal discipline: environment prologue, every job

- `module --force purge` before loading a stage — plain `purge` leaves sticky module sets
  and the next load fails *silently*.
- Load a CUDA toolkit even for pip-installed torch: deepspeed needs `CUDA_HOME`/nvcc at
  **import time**. A minor nvcc/torch CUDA skew (12.6 vs 12.8) is a warning, not a blocker.
- torch.compile/inductor needs a C compiler: load GCC and export CC/CXX, or first-step
  compilation dies on nodes with no system gcc.
- Offline switches on compute nodes: `HF_HUB_OFFLINE=1` and friends.
- `GIT_PYTHON_REFRESH=quiet` when anything imports gitpython — purged nodes have no git.
- `MALLOC_ARENA_MAX=2` and a bounded `OMP_NUM_THREADS` from day one (see the -9 killer).
- aarch64 nodes: torchcodec and decord have **no wheels** — choose pyav-capable data paths,
  stub hard imports, and make the smoke actually decode a frame.

## Slurm-specific: walltime chains and the spool

(Only where the substrate is Slurm; other schedulers have analogous but different mechanics —
rediscover, do not transplant.)

Submit N links with `--dependency=afterany:<prev>`. Each link's script must:
1. exit 0 as a no-op if the latest checkpoint already reaches max_steps;
2. otherwise resume from the newest state dir;
3. run the trainer in the foreground and propagate its exit code.

**sbatch scripts are copied into the spool at submission** — editing the file does not
change queued links (cancel + resubmit does) — while a file the script `source`s is read
fresh by every link. Put hot-fixable environment in the sourced file.

`save_every` is a recompute-tolerance decision: budget how many hours you are willing to
redo and derive the interval (at ~11 s/step, 2500 steps between saves is 7+ hours lost).

## Host-memory OOM (the -9 killer)

Signature: rank gets **SIGKILL / exitcode -9** with no Python traceback → host RAM, not
CUDA (CUDA OOM raises). Measured: killed at MaxRSS 1.14 TB on a ~300-core node at step ~1000.

Causes multiply: glibc creates up to 8×cores malloc arenas that hoard freed memory; each
dataloader worker holds decoded-video batch buffers (frames × workers × ranks × prefetch);
leaks compound per sample. Fixes in order: `MALLOC_ARENA_MAX=2`, halve `num_workers`, then
the decode path. When a *sibling* job's `sstat` RSS climbs the same curve, restart it from
its latest checkpoint proactively.

## Precompute caches

Count before you compute: unique keys × per-item size. ~80 paraphrases per episode gave
~1M unique strings, a ~1 TB T5-embedding cache; trimming the task table to the strings the
training subset references cut it to 136 GiB — shrink from the data side, never by patching
sampling code.

## Monitoring

One monitor per campaign, polling the scheduler and the newest log per chain. It must emit
on: progress (throttled), every failure signature (`Traceback`, CUDA OOM, `loss=nan`,
job-level FAILED/NODE_FAIL), and queue departure — silence must be impossible to confuse
with health. Parse `step=` and `loss=` independently (a rich console splits them onto
separate lines past a width). Per-embodiment metrics print `nan` for absent embodiments —
match case-sensitively and alert on `loss=nan` specifically.

## Holding the turn

SKILL step 4 states the rule. Mechanics where hooks exist:

- **Register only what this turn needs**, as a command of its own:
  `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/hold.py" add "<what> | done when: <condition>"`. On
  Claude Code and OpenCode the Stop hook then refuses to end the turn (main thread or the
  subagent that registered it) until `hold.py done <n|all>`; `hold.py list` shows what is
  open. Nothing registers by itself. It is for waits of minutes; an hours-long run is
  reported and resumed from its receipts.
- **The block is bounded.** After 12 blocked stops the hold is dropped with a warning;
  releasing every hold resets the count.
- **A background waiter is not holding the turn.** The bash guard warns on background waits
  (`until`, `while … sleep`, `sleep N`, `docker wait`, blocking `flock`, `tail -f`,
  `inotifywait` with `run_in_background`); sessions that relied on one ended while their
  checkpoint went unscored. If the turn needs the result, wait in the foreground with the
  host's maximum timeout.
- **The session is an observer; the stage must finish without it.** Hooks cannot stop a
  session dying API-side (one ended on `529 Overloaded` at step 7,097 of 9,500 and lost
  nothing). Detach the lease holder (`setsid nohup`) and make the stage script carry the
  whole chain — train → merge → gate → eval → results file; resumption reads receipts, it
  does not redo work.

## Smoke contract

Before any chain: an 8–16 step run on real data through the **same execution path** as prod
— same launcher, same parallelism (a 1-GPU smoke can bypass the FSDP path entirely), real
backward, a printed loss, a checkpoint on disk (with adapter keys counted, if LoRA). Then
the first production link must show a *decreasing* loss trend over its first few hundred
steps before you walk away; calibrate per dataset — clean sim trajectories fit 10× faster
than diverse real-ish data, so "loss looks high/low" means nothing without a same-dataset
baseline.

- **Cross every periodic boundary production will meet**: shrink `eval_interval` /
  `save_interval` so every hook fires at least once (a 30-step smoke certified a run whose
  `eval_interval=100` hook crashed at step 100).
- Cheap instant failures (an sbatch pre-creating the output dir the trainer refuses to
  overwrite) are exactly what the smoke is for.
- Read resource usage as the max over the whole run — a warm-up sample measures warm-up.
- A fallback that has never been executed is not a fallback: test it or strike it.
- Read the repo's resume path as code before trusting it — "has a resume function" has meant
  "saves a state the loader never reads".

## Sharing one GPU between servers, trainings and eval sims

Budget VRAM per process before starting anything: policy servers (load in bf16 even if the
checkpoint is fp32 — a 3.5B fp32 16.5GB checkpoint serves in ~7.7GB), the sim's EGL context
(~1–2GB), any trainings. A background eval that OOMs can write "failed" into its state file
and exit looking healthy — waiting loops match failure signatures, not just success lines.
State files written inside containers are root-owned: fix ownership with a busybox chown of
your own paths, not `--user $(id -u)` (an interpreter behind a root-only path fails before
the first line of Python). Stop only containers your own session created; prefer stopping an
idle server whose eval is already recorded over gambling on headroom. A free-VRAM guard that
*refuses to start* below a threshold beats one that starts and OOMs into someone's run.

- **Every GPU-touching stage is in scope** — trajectory replay, re-rendering, observation
  regeneration and eval rollouts hold VRAM for tens of minutes too. When the user names a
  lease (`flock`, a queue, anything), route **every** GPU-touching command through it and
  record in the problems log which stages you put under it.
- **The lease lives exactly as long as the work.** `flock <lock> -c 'docker exec <ctr> …'`
  protects the client, not the workload: when the client is reaped the lock releases while
  training keeps its VRAM (measured: lock free, 18.4 GB still resident). Hold it in a process
  whose life matches the job — `flock … -c 'docker wait <ctr>'`, a foreground `docker run`,
  or a holder polling the container's PID — **detached from the tool call** (`setsid nohup …
  &`, own process group, output to a file), because the call's process group is killed at
  its timeout and when the session ends. Lock client, workload and harness-owned process
  must all match the job's life. Poll the detached holder from the foreground when the turn
  needs the result.
- **Re-measure free VRAM after acquiring**, always: a free lock is not free memory. Verify a
  `<lock>.holder` record against `nvidia-smi --query-compute-apps` before believing its ETA.
- **A long hold announces itself.** Whoever holds the lock for more than a few minutes
  writes `<lock>.holder` (pid, stage, started, ETA); whoever waits reads it, does every
  non-GPU stage first, and only then queues.
- **A refusal is a wait, not an exit.** Pair a VRAM threshold with a bounded foreground
  retry — re-measure on an interval, keep holding the turn, escalate to the user with the
  measured numbers only once the bound expires.
- **Rehearse every in-lease script off the GPU** (a 2-step CPU checkpoint and a stub server)
  before queuing; a one-line API error in a probe script once cost a lease after a five-hour
  wait.
- **`flock` is not a queue** — whoever wakes first wins (a 5-minute eval queued behind a
  3-hour training twice). Where several campaigns share one lock, agree a ticket scheme
  (numbered files; only the lowest ticket takes the lock) or accept the wait and say so in
  the holder note.

On a shared host, treat every existing name, port and checkout as someone else's until
proven otherwise: prefix every container, compose project and job name with a campaign id —
for compose an explicit `-p <prefix>-<repo>` on every lifecycle verb, because the default
project name is the compose file's parent directory (`docker`), shared by every checkout
(a campaign's `compose up` once recreated the user's `libero-headless` under its own mounts;
the bash guard refuses the bare form); probe the port at bind time, every time; and snapshot
the benchmark repo's `git status` before and after each eval run.
