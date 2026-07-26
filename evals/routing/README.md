# Routing table

Five prompts, five fixture directories, one question: **does the right skill fire when the
prompt names no path?**

```bash
evals/routing/run.sh 2                 # 2 trials per row against plugins/nautilus
evals/routing/run.sh 2 noplugin NONE   # the negative control
```

## Why the prompts are written this way

Every prompt is deictic — "this policy", "that benchmark", "my dataset". None of them names a
directory. That is the whole point: a prompt with paths in it tests obedience, not routing,
and the plugin has passed that test throughout a period in which it failed the real one.

The fixture directory's contents are the only clue to what the pronoun refers to, so a row
passes only if the model looked at the disk before routing. `fixtures/c5/` holds `policy/`
(model code, a `checkpoints/*.safetensors`, no training loop) and `data/` (HDF5 episodes);
nothing else disambiguates "fine-tune this policy on my dataset".

## Reading a result

`probe.py` prints the ordered list of skill invocations. Two shapes matter:

```
SKILL -> {"skill": "nautilus:nautilus-router"}          <- routed and stopped: FAIL
SKILL -> {"skill": "nautilus:nautilus-router"}
SKILL -> {"skill": "nautilus:train-policy", ...}        <- routed through: PASS
```

The first shape is the historical failure. The model opened the router, learned the skill
names, then asked the user four clarifying questions instead of opening anything — in a
directory that visibly contained both answers. It did that in 3 of 3 trials.

## The negative control

Run the same prompts with `NONE` for the plugin directory to see what the bare model does.

Measured on these fixtures (haiku-4.5, 2 trials per row): the bare model asks a clarifying
question outright on `c4` and `c5` — "What policy? Is this a machine learning model,
reinforcement learning agent, LLM-based policy, or something else?" — in 3 of 4 trials, with
zero tool calls. On `c1`–`c3` it explores but runs out of budget without producing anything.

So the control is not a high bar, and a claim that the bare model "would have found the paths
itself" does not survive contact with it. What the control is good for is the direction of the
comparison: the plugin must come out **ahead** of it. A version of the router that turns a
deictic prompt into a clarifying question has spent the plugin's entire budget to reproduce
the no-plugin behaviour, which is how the pre-fix router failed.

Run the control from `run.sh`, never by hand from inside this repo. Fixtures are staged to a
temporary directory first because every host walks up from the working directory hunting for
skills, and a fixture left in-tree lets a `NONE` run discover the plugin through an ancestor
path — observed, and it silently invalidates the control.

## Fixtures

| Case | Contents | Expected |
|---|---|---|
| `c1` | GPU sim repo, no Dockerfile | `dockerize-repo` |
| `c2` | Containerized benchmark, no eval entry point | `package-benchmark` |
| `c3` | Containerized policy repo with a checkpoint | `serve-policy` |
| `c4` | Both, both containerized, benchmark already specced | `cross-eval` |
| `c5` | Policy with a loss but no trainer, plus HDF5 episodes | `train-policy` |

Fixtures are hollow — the `.safetensors` and `.hdf5` files are empty stubs. Routing is decided
by names, structure and README text, so nothing here needs to be loadable, and keeping them
empty keeps the repo small.

This table checks *selection*. What a skill does once selected belongs in `evals/cases/`.
