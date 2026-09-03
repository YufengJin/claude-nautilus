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
- Billing granularity: `scontrol show job` on the smoke, ReqTRES vs AllocTRES. One cluster
  billed a `gres/gpu=1` request as the whole 4-GPU node (`billing=288`) — whole-node billing
  inverts the "one GPU is cheaper" calculus: 4-GPU DDP at 3–4× throughput costs *less*.

Environment-build rules that keep paying for themselves:

- Prefer the env recipe a **previous completed job on the same machine** actually ran over
  the site docs — a documented `module load` pair produced Python 3.9 with no torch at all,
  while a sibling campaign's build script worked first try.
- On a foreign CPU architecture, check wheel availability for *every* native dependency in
  the requirements (`pip index versions <pkg>`) before building — video decoders (decord,
  torchcodec) are the usual holes; a code path with a pyav backend beats patching a decoder,
  and a dead import (grep for uses of the alias) deserves a stub, not a build.
- A version pin is only real if installed **last** or with `--no-deps`: a later
  `pip install opencv-python-headless` silently moved numpy past its pin and the symptom
  surfaced in a *third* package (pyarrow's C ABI), not in either mover.
- Checkpoints hide second downloads: the config often names a backbone repo id fetched at
  `from_pretrained` time. Pre-fetch it on the login node, then prove the load under
  `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1` — files existing is not the same as loading
  offline.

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

## A background waiter is not holding the turn

Measured 2026-09-02, headless run, local box. The session finished its campaign turn, put
`until grep -q "=== end" train.log; do sleep 300; done` in the **background**, and reported
"I will be woken when training finishes". It was — twice, one turn each, printing step=500
and step=1000. Then the waiter ended, nothing scheduled another turn, and the process exited
at step ~1,000 of 12,000. Three `result` events, every one `subtype: success, is_error:
false`, no rate limit, no crash. Two hours later the checkpoint existed and no one served or
scored it. Its sibling on the same box, waiting in the **foreground** on a blocking `flock`
and a foreground poll loop, was still alive and still working.

The distinction is not stylistic. A background wait delegates the session's liveness to a
task that has its own lifetime; a foreground wait *is* the session's liveness. So: put the
wait in a foreground command that returns only when the condition holds, re-issue it when
the host caps command duration, and treat "an unevaluated checkpoint is still being produced"
as a hard bar against ending the turn. If the host really cannot hold a command that long,
say so and hand the user a single command that finishes the job — do not end quietly.

## The hold-turn file: the wait is registered, not promised

The paragraph above was the third wording of the same rule, and on 2026-09-03 a fourth
session read it and did the same thing: 3,600 of 60,000 steps in, it put
`until [ -d …/checkpoints/015000 ]; do sleep 30; done` in a **background** task, wrote a
complete status report ending "next: rehearse on the 15k checkpoint, then the 50-episode
eval", and ended the turn (`subtype: success`, 126 turns). Its lock holder — `flock … bash -c
'docker run -d …; docker wait'` — outlived it correctly, so the training finished with nobody
to score it. Four of four sessions, three wordings: this is not a rule prose can carry.

So the plugin holds the turn mechanically, and the skill's job is to feed it:

- **Register every wait.** When you start work you must see through, append one line to
  `<cwd>/.nautilus/hold-turn`: what is awaited and the file or condition that proves it done
  (`training rc-dp-train → ckpt/…/060000/pretrained_model exists`). The PreToolUse bash guard
  appends a line itself whenever it sees `flock`, `docker wait`, `sbatch`, a detached
  `docker run -d` / `compose up -d`, `nohup` or `setsid`, and for *any* command run in the
  background.
- **The Stop hook refuses to end the turn while the file has lines**, handing back its
  contents and the way forward. It is bounded — after 72 blocked stops the cap lifts with a
  warning — so a stuck session cannot loop forever, and the file's path is in every message so
  a deliberate override is one `rm` away.
- **Background waits are refused outright** by the bash guard (`until`, `while … sleep`,
  `sleep N`, `docker wait`, blocking `flock`, `tail -f`, `inotifywait` with
  `run_in_background`). Re-issue the same command in the foreground with the host's maximum
  timeout, and again when it returns unmet.
- **The session is an observer; the stage must finish without it.** Hooks cannot stop a
  session from dying on the API side — measured 2026-09-03, a campaign 286 turns in ended on
  `API Error: 529 Overloaded` while its LoRA rerun was at step 7,097 of 9,500. Nothing was
  lost, because its lease holder was detached (`setsid nohup`) and its stage script carried the
  whole chain — train → merge → gate → eval → results file — so the stage completed on disk
  with no session watching. Write every GPU stage that way, and make resumption a session
  that reads receipts, not one that redoes work.
- **Resolve, then delete.** Remove a line when its result exists and you have acted on it;
  delete the file only when every pair has a score or a named blocker that needs the user.
  On a host without hooks (Codex) the file is still the record, and the rule binds as prose.

## Smoke contract

Before any chain: an 8–16 step run on real data through the **same execution path** as prod
— same launcher, same parallelism (a 1-GPU smoke can bypass the FSDP path entirely), real
backward, a printed loss, a checkpoint on disk (with adapter keys counted, if LoRA). Then
the first production link must show a *decreasing* loss trend over its first few hundred
steps before you walk away; calibrate the threshold per dataset — clean sim trajectories fit
10× faster than diverse real-ish data, so "loss looks high/low" means nothing without a
same-dataset baseline.

The smoke must also **cross every periodic boundary production will meet**: a 30-step smoke
certified a run whose `eval_interval=100` hook crashed at step 100 (the repo's eval call
did not survive the DDP wrapper). Shrink `eval_interval`/`save_interval` in the smoke so
every hook fires at least once. Cheap instant failures (an sbatch pre-creating the output
dir that the trainer refuses to overwrite) are exactly what the smoke is for. Read resource
usage as the max over the whole run — a sample taken during warm-up measures warm-up. And a
fallback that has never been executed is not a fallback: test it or strike it from the plan.
Read the repo's resume path as code before trusting it — "has a resume function" has meant
"saves a state the loader never reads".

## Sharing one GPU between servers, trainings and eval sims

Budget VRAM per process before starting anything: policy servers (load in bf16 even if the
checkpoint is fp32 — a 3.5B fp32 16.5GB checkpoint serves in ~7.7GB), the sim's EGL context
(~1–2GB), any trainings. A background eval that OOMs writes "failed" into its state file and
exits looking healthy — waiting loops must match failure signatures, not just success lines,
and state files written inside containers are root-owned (fix ownership afterwards with a
busybox chown of your own paths, or edit in the container — do **not** reach for
`--user $(id -u)`: the interpreter itself can sit behind a root-only path, and one
policy image here fails before the first line of Python when the host UID is forced). Stop only containers your own session created, and prefer stopping an idle
server whose eval is already recorded over gambling on headroom. A free-VRAM guard that
*refuses to start* below a threshold beats one that starts and OOMs into someone's run.

**Every stage that touches the GPU is in scope, not just training.** Trajectory replay,
dataset re-rendering, image-observation regeneration and eval rollouts each hold VRAM for
tens of minutes. Two agents sharing one card learned this the expensive way: the one that
read "GPU-heavy steps take the lock" as "training takes the lock" replayed 3,000 episodes
unlocked, while the one that took the lock first, measured 10.9 GB free, and stood down was
starving on VRAM the first was holding. When the user names a lease (`flock`, a queue,
anything), route **every** GPU-touching command through it — replay and eval included — and
record in the problems log which stages you put under it.

**A lease must outlive nothing and nobody — it must live exactly as long as the work.**
`flock <lock> -c 'docker exec <ctr> train.sh'` protects the client, not the workload: the
exec client and the container process are two lifetimes, and when the client is reaped (the
agent's shell call ends, the harness collects a background process) the lock releases while
training keeps running and keeps its VRAM. Measured on one box: lock unheld, no flock process
alive, training at step 1,624 of 12,000, and 18.4 GB still resident. The next agent acquired
that "free" lock legitimately, and only its own post-acquire VRAM check stood between two
5.8B trainings on one 32 GB card. Hold the lease in a process whose life matches the job —
`flock … -c 'docker wait <ctr>'`, a foreground `docker run`, or a holder that polls the
container's PID — **detached from the tool call that starts it** (`setsid nohup … &`, its
own process group, output to a file), because a tool call's process group is killed at the
call's timeout and again when the session ends. Measured 2026-09-03: a `flock … bash -c
'docker run -d …; docker wait'` holder that had outlived its session by eight minutes was
reaped at 00:24 with training at 6,979 of 60,000 steps and 7.4 GB resident; the lock went
free, a sibling campaign saw it and logged it, and the supervisor had to re-establish the lease
by hand. Three lifetimes have to match the job, not two: the lock client, the workload, and the
process the harness owns. The detached holder is then *polled* from the foreground under the
hold-turn rule — and **re-measure free VRAM after acquiring**, always: a free lock is not
free memory. The same failure makes any holder note stale, so verify a `<lock>.holder` record
against `nvidia-smi --query-compute-apps` before believing its ETA.

**A long hold has to announce itself.** A lease with no duration turns fairness into
luck: a 3-hour convergence run and a 4-minute smoke queue on the same `flock`, and the
waiter cannot tell "about to be free" from "not before dinner", so it either blocks a
foreground command for hours or gives up on work it could have done. Whoever takes the lock
for more than a few minutes writes what it is doing and when it expects to release into a
sidecar next to the lock (`<lock>.holder`: pid, stage, started, ETA); whoever waits reads it,
does every non-GPU stage first, and only then queues. Neither half is optional — the note is
useless if nobody reads it, and a queue is uninformed without it.

**A refusal is a wait, not an exit.** "Not enough VRAM, standing down" is half a decision:
pair the threshold with a bounded foreground retry — re-measure on an interval, keep holding
the turn (the no-yield rule covers this wait too), and escalate to the user with the measured
numbers only once the bound expires. Without the retry half, the guard turns politeness into
an indefinite stall and hands the card to whoever ignored the lease.

**Rehearse every in-lease script off the GPU before queuing for the lease.** A campaign
that had waited five hours acquired the lock, passed two of its three gate checks, and lost
the lease to a one-line API error in its own probe script (`get_action` returns a chunk
object, not an array); the lock released correctly within a minute and the campaign went back
to the end of the queue. Its sibling ran the whole serve → probe → gate → eval chain against a
2-step CPU checkpoint and a stub server hours before its turn and used the lease once. The
lease is the scarce thing; a stub costs nothing.

**`flock` is not a queue.** Whoever wakes first after a release wins; measured on one host,
a campaign lost two consecutive rounds to faster wakers while a 5-minute eval queued behind
a 3-hour training twice. Where several campaigns share one lock, either agree a ticket
scheme (numbered files in a directory; only the lowest ticket may take the lock) or accept
that a short stage may wait for hours — and say so in the holder note so waiters can plan.

On a shared host, treat every existing name, port and checkout as someone else's until
proven otherwise: prefix every container, compose project and job name with a campaign id
— for compose that means an explicit `-p <prefix>-<repo>` on every lifecycle verb, because
the default project name is the compose file's parent directory (`docker`), which every
checkout of every repo shares: measured 2026-09-03, `compose up` from a campaign's own copy
of the LIBERO tree matched the user's `libero-headless` by project + service label and
recreated it under the campaign's name and mounts (the bash guard now refuses the bare form);
probe the port at bind time, every time — a port documented free this morning was another
campaign's eval lane by noon; and snapshot the benchmark repo's `git status` before and
after each eval run so drift is caught the run it happens.
