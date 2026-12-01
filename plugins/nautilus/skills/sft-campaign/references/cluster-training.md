# Training runtime — discovery, smoke, chains, monitoring, shared GPUs

Read this at step 4. The compute substrate is an unknown, not an assumption: local box or
cluster, Slurm or Kubernetes or bespoke. Establish it first; the Slurm section applies only
where the probe (or the user) says Slurm.

## Discover the substrate before any training command

Ask the user first — their rules beat anything you can probe: which machines, scheduler and
partition names, walltime/quota limits, storage layout (node-local fast disk vs shared/quota
filesystems), whether compute nodes have internet, submission etiquette, and any standing
"do not touch" jobs. If they have no rules to give, discover and write them down as the
campaign's rules:

- Scheduler: `command -v sbatch squeue sinfo` (Slurm), `kubectl get nodes` (k8s), `qstat`
  (PBS/SGE); none of these → assume bare-metal local runs.
- Hardware: `nvidia-smi` inventory per machine; CPU architecture and core count; RAM.
- Storage: `df -h` on the candidate output/data paths; find the node-local disk; check
  quotas before writing checkpoints measured in tens of GB.
- Network: whether a compute node, not only the login node, reaches the internet.
- Environment: module system, allowed container runtime, and the recipe a completed job on
  the same machine actually ran, which outranks the site docs.
- Billing granularity: requested vs allocated resources of the smoke (on Slurm, ReqTRES vs
  AllocTRES in `scontrol show job`). Size the real job from what is billed.

Accept the environment when, inside a job on the target machine:

- the job log prints the Python, torch and CUDA versions and paths in effect (and `module
  list` where used), and they are the intended ones;
- the installed versions, read after the *last* install, equal every pin;
- the load and device criteria of `identity-and-coverage.md` hold there.

## Smoke contract

Before any chain: an 8–16 step run on real data through the **same execution path** as prod
— same launcher, same parallelism, real backward. Accept it when:

- it prints a loss and writes a checkpoint (with adapter keys counted, if LoRA);
- it read decoded frames that pass the frame criterion of `io-reconciliation.md`;
- **every periodic boundary production will meet** was crossed: with `eval_interval` /
  `save_interval` and the like shrunk, the log shows each hook firing at least once;
- resource usage is reported as the max over the whole run — a warm-up sample measures
  warm-up;
- every fallback the run relies on has been executed: test it or strike it;
- any resume the run relies on is proven, not inferred from the presence of a resume
  function: stopped and resumed once, the next step is the saved step + 1, and the model,
  optimizer and scheduler state after loading equal what was saved (for LoRA, also the
  resume criterion in `finetune-decision.md`).

Then the first production link must show a *decreasing* loss trend over its first few
hundred steps before you walk away. Judge a loss *level* only against the loss floor or a
same-dataset baseline.

## Slurm-specific: walltime chains

(Only where the substrate is Slurm; on other schedulers rediscover, do not transplant.)

Submit N links with `--dependency=afterany:<prev>`. Each link's script must:
1. exit 0 as a no-op if the latest checkpoint already reaches max_steps;
2. otherwise resume from the newest state dir;
3. run the trainer in the foreground and propagate its exit code.

Each link logs a hash of the script it is executing and of every file it sources; both must
equal the versions you intend for that link, above all after an edit made while links were
queued.

`save_every` is a recompute-tolerance decision: measure seconds per step, budget how many
hours you are willing to redo, and derive the interval.

## Precompute caches

Count before you compute: unique keys × per-item size. Reduce a cache from the data side,
never by patching sampling code. Accept it when every key the training subset references
has an entry and the sampling code is unchanged.

## Monitoring

One monitor per campaign, polling the scheduler and the newest log per chain. It must emit
on: progress (throttled), every failure signature (`Traceback`, CUDA OOM, `loss=nan`, a
process ended by a non-zero exit or a signal with no traceback, job-level
FAILED/NODE_FAIL), and queue departure — silence must be impossible to confuse with health.
A wait ends on failure markers as well as success markers.

Prove it on this run's own log before relying on it: the step and loss it parses equal the
log's, a sample of each failure signature triggers it, and a healthy excerpt — including
any metric that is legitimately `nan` — does not.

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
  `inotifywait` with `run_in_background`). If the turn needs the result, wait in the
  foreground with the host's maximum timeout.
- **The session is an observer; the stage must finish without it.** A session can end at any
  time and no hook prevents that. Detach the lease holder (`setsid nohup`) and make the
  stage script carry the whole chain — train → merge → gate → eval → result collection;
  resumption reads receipts, it does not redo work.

## Sharing one GPU between servers, trainings and eval sims

Budget VRAM per process before starting anything: policy servers, the simulator's rendering
context, any trainings. Every start is guarded: below its free-VRAM threshold it *refuses to
start* rather than risk someone else's run. Stop only containers your own session created,
and a server only once its eval is recorded. Change ownership only of your own paths.

- **Every GPU-touching stage is in scope** — trajectory replay, re-rendering, observation
  regeneration and eval rollouts too. When the user names a lease (`flock`, a queue,
  anything), route **every** GPU-touching command through it and record in the problems log
  which stages you put under it.
- **The lease lives exactly as long as the work.** The lock must guard the workload, not the
  client that launched it. Hold it in a process whose life matches the job — `flock … -c
  'docker wait <ctr>'`, a foreground `docker run`, or a holder polling the container's PID —
  **detached from the tool call** (`setsid nohup … &`, own process group, output to a file),
  because the call's process group is killed at its timeout and when the session ends. Lock
  client, workload and harness-owned process must all match the job's life. Check it from a
  separate call: while the workload is in `nvidia-smi --query-compute-apps`, your holder's
  PID is alive and `flock -n <lock> true` fails; once the workload exits, so has the holder.
  Poll the detached holder from the foreground when the turn needs the result.
- **Re-measure free VRAM after acquiring**, always: a free lock is not free memory. Verify a
  `<lock>.holder` record against `nvidia-smi --query-compute-apps` before believing its ETA.
- **A long hold announces itself.** Whoever holds the lock for more than a few minutes
  writes `<lock>.holder` (pid, stage, started, ETA); whoever waits reads it, does every
  non-GPU stage first, and only then queues.
- **A refusal is a wait, not an exit.** Pair a VRAM threshold with a bounded foreground
  retry — re-measure on an interval, keep holding the turn, escalate to the user with the
  measured numbers only once the bound expires.
- **Rehearse every in-lease script off the GPU** (a 2-step CPU checkpoint and a stub server)
  before queuing; it must run to completion there.
- **`flock` is not a queue** — whoever wakes first wins. Where several campaigns share one
  lock, agree a ticket scheme (numbered files; only the lowest ticket takes the lock) or
  accept the wait and say so in the holder note.

On a shared host, treat every existing name, port and checkout as someone else's until
proven otherwise: prefix every container, compose project and job name with a campaign id —
for compose an explicit `-p <prefix>-<repo>` on every lifecycle verb, because the default
project name is the compose file's parent directory (`docker`), shared by every checkout
(the bash guard refuses the bare form); probe the port at bind time, every time; and
snapshot the benchmark repo's `git status` before and after each eval run — the two are
identical.
