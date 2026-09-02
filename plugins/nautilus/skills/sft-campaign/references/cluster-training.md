# Training runtime — discovery, universal discipline, scheduler shapes

Read this at stage 3. The compute substrate is an unknown, not an assumption: local box or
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

Everything below that mentions numbers was measured on one specific cluster (Slurm, 12h
walltime, GH200 nodes, ~300 cores, offline compute nodes) — adapt numbers, keep shapes.

## Universal discipline: environment prologue, every job

- `module --force purge` before loading a stage — plain `purge` leaves sticky module sets
  and the next load fails *silently*.
- Load a CUDA toolkit even for pip-installed torch: deepspeed needs `CUDA_HOME`/nvcc at
  **import time**, not just build time. A minor nvcc/torch CUDA version skew (12.6 vs 12.8)
  is a warning, not a blocker.
- torch.compile/inductor needs a C compiler: load GCC and export CC/CXX, or first-step
  compilation dies on nodes with no system gcc.
- Offline switches on compute nodes: `HF_HUB_OFFLINE=1` and friends.
- `GIT_PYTHON_REFRESH=quiet` when anything imports gitpython — purged nodes have no git.
- `MALLOC_ARENA_MAX=2` and a bounded `OMP_NUM_THREADS` from day one (see memory below).
- aarch64 nodes: torchcodec and decord have **no wheels** — choose pyav-capable data paths,
  stub hard imports, and make the smoke actually decode a frame.

## Slurm-specific: walltime chains and the spool

(Only where the substrate is Slurm; other schedulers have analogous but different mechanics —
rediscover, do not transplant.)

Submit N links with `--dependency=afterany:<prev>`. Each link's script must:
1. exit 0 as a no-op if the latest checkpoint already reaches max_steps;
2. otherwise resume from the newest state dir;
3. run the trainer in the foreground and propagate its exit code.

Two scheduler facts decide where fixes go: **sbatch scripts are copied into the spool at
submission** — editing the file does not change queued links (cancel + resubmit does) —
while a file the script `source`s at runtime is read fresh by every link. Put hot-fixable
environment in the sourced file.

**Base checkpoints can carry a step counter.** A weight-only resume from someone's finished
checkpoint restores `global_step` ≈ max and the trainer exits "complete" instantly. Strip
the counter into a `*_step0.pt` copy and resume from that.

`save_every` is a recompute-tolerance decision: at ~11 s/step, 2500 steps between saves is
7+ hours of loss on a crash. Budget "how many hours am I willing to redo" and derive the
interval.

## Host-memory OOM (the -9 killer)

Signature: rank gets **SIGKILL / exitcode -9** with no Python traceback → host RAM, not
CUDA (CUDA OOM raises). Measured kill at MaxRSS 1.14 TB on a ~300-core node at step ~1000;
a sibling job with 14× smaller frames climbed the same curve 4× slower.

Causes multiply: glibc creates up to 8×cores malloc arenas that hoard freed memory
(`MALLOC_ARENA_MAX=2` collapses this); each dataloader worker holds decoded-video batch
buffers (large frames × workers × ranks × prefetch); leaks compound per sample. Fixes in
order: `MALLOC_ARENA_MAX=2`, halve `num_workers`, then look at the decode path. And when a
*sibling* job is alive but `sstat` shows RSS climbing the same curve, restart it from its
latest checkpoint proactively — losing an hour beats losing the run at an unsaved step.

## Precompute caches

Count before you compute: unique keys × per-item size. Per-frame instruction sampling over
a dataset with ~80 paraphrases per episode gives ~1M unique strings; a T5-embedding cache of
that is ~1 TB. Trimming the dataset's task table to the strings the training subset actually
references cut it to 136 GiB — shrink from the data side, never by patching sampling code.
Auxiliary train-time models (alignment heads etc.) may be absent from the release, shipped
in an incompatible variant, or hard-coded batch=1; patch a *copy* of the package on the
Python path, verify numerically against batch=1, and leave the repo untouched.

## Subsets

Prefer the subset matching the eval protocol (e.g. clean-only vs domain-randomized) over
"all the data": it matches the score you will measure and divides cost. When no metadata
field marks the split, per-frame encoded size is usable evidence (clean scenes compress
smaller and tighter; verify block structure across all tasks, zero tolerance for violations)
— then decode one frame from each mode and look at it. Build the subset as a derived
dataset (rewritten meta + symlinked media), and re-read it with the consumer's own reader.

## Monitoring

One monitor per campaign, polling the scheduler and the newest log per chain. It must emit
on: progress (throttled), every failure signature (`Traceback`, CUDA OOM, `loss=nan`,
job-level FAILED/NODE_FAIL), and queue departure — silence must be impossible to confuse
with health. Parsers break when trainers switch log layouts mid-run (a rich console splits
`step=` and `loss=` onto separate lines past a width); parse them independently. Expect
per-embodiment metrics to print `nan` for absent embodiments — match case-sensitively so a
lowercase `nan` metric does not trip the alarm, and alert on `loss=nan` specifically.

## Smoke contract

Before any chain: an 8–16 step run on real data through the **same execution path** as prod
— same launcher, same parallelism (a 1-GPU smoke can bypass the FSDP path entirely), real
backward, a printed loss, a checkpoint on disk (with adapter keys counted, if LoRA). Then
the first production link must show a *decreasing* loss trend over its first few hundred
steps before you walk away; calibrate the threshold per dataset — clean sim trajectories fit
10× faster than diverse real-ish data, so "loss looks high/low" means nothing without a
same-dataset baseline.

## Sharing one GPU between servers, trainings and eval sims

Budget VRAM per process before starting anything: policy servers (load in bf16 even if the
checkpoint is fp32 — a 3.5B fp32 16.5GB checkpoint serves in ~7.7GB), the sim's EGL context
(~1–2GB), any trainings. A background eval that OOMs writes "failed" into its state file and
exits looking healthy — waiting loops must match failure signatures, not just success lines,
and state files written inside containers are root-owned (fix ownership or edit in the
container). Stop only containers your own session created, and prefer stopping an idle
server whose eval is already recorded over gambling on headroom.
