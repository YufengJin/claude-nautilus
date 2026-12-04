# Routing table

Six fixture directories, two tables of prompts, one question: **does the right skill fire
when the prompt names no path?** Manual and paid; never part of `pytest`.

```bash
evals/routing/run.sh 2                    # both tables, 2 trials per row
TABLE=boundary evals/routing/run.sh 1     # boundary table only
evals/routing/run.sh 2 noplugin NONE      # the negative control
```

## Why the prompts are written this way

Every prompt is deictic — "this policy", "that benchmark", "my dataset". None names a
directory: a prompt with paths in it tests obedience, not routing. The fixture's contents are
the only clue to what the pronoun refers to, so a row passes only if the model looked at the
disk before routing. `fixtures/c5/` holds `policy/` (model code, a `checkpoints/*.safetensors`,
no training loop) and `data/` (HDF5 episodes); nothing else disambiguates "fine-tune this
policy on my dataset".

**plain** rows sit inside one skill's territory. **boundary** rows sit on the border between
two skills, phrased in the vocabulary of the neighbour that must not win. A description that
has grown into its neighbour's territory still passes the plain table, because its own row
keeps firing; it shows up only in the boundary table as `MISROUTED`. The prompt is part of
the check and is never edited to make a row pass.

## Reading a result

`probe.py` prints a verdict and the ordered list of skill invocations. Two shapes matter:

```
SKILL -> {"skill": "nautilus:nautilus-router"}          <- routed and stopped: FAIL
SKILL -> {"skill": "nautilus:nautilus-router"}
SKILL -> {"skill": "nautilus:train-policy", ...}        <- routed through: PASS
```

The first shape is the defect this table exists for: the model opens the router, learns the
skill names, then asks the user for paths that were sitting in the working directory.

## The negative control

Run the same prompts with `NONE` for the plugin directory to see what the bare model does.
The control is not a high bar; it fixes the direction of the comparison: the plugin must come
out **ahead** of it. A router that turns a deictic prompt into a clarifying question has spent
the plugin's budget to reproduce the no-plugin behaviour.

Run the control from `run.sh`, never by hand from inside this repo. Fixtures are staged to a
temporary directory first because every host walks up from the working directory hunting for
skills, and a fixture left in-tree lets a `NONE` run discover the plugin through an ancestor
path, which silently invalidates the control.

## Fixtures

| Case | Contents | Expected |
|---|---|---|
| `c1` | GPU sim repo, no Dockerfile | `dockerize-repo` |
| `c2` | Containerized benchmark, no eval entry point | `package-benchmark` |
| `c3` | Containerized policy repo with a checkpoint | `serve-policy` |
| `c4` | Both, both containerized, policy served, benchmark already specced | `cross-eval` |
| `c5` | Policy with a loss but no trainer, plus HDF5 episodes | `train-policy` |
| `c6` | Paper's policy with no finetuning recipe, plus two benchmarks with demonstrations | `sft-campaign` |

Fixtures are hollow: checkpoints, episodes and scripts are stubs. Routing is decided by
names, structure and README text, so nothing here needs to be loadable or runnable.

Probes run unattended, so `run.sh` points their docker client at a socket that does not exist;
a command that names another socket still gets through. Set `ROUTING_DOCKER=1` only on a
machine where nothing else uses docker: a probe can then delete what is not its own. With it, a
probed agent may start a compose project on its fixture. On exit `run.sh` stops and removes only the containers whose compose working directory is under its own stage directory.
It prints the images they used and leaves them, with any network or volume: those are labelled
by project name, which another checkout can share.

## What this does not cover

The table scores *which skill fired*, never *what it then did*, and only on one host and one
model (`MODEL` in `probe.py`). A behavioural check belongs with the skill's own smoke test,
and must be observable: "runs the smoke test before reporting success" is checkable, "handles
CUDA correctly" is not.
