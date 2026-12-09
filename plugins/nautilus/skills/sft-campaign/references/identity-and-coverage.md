# Identity and coverage — what the policy is, before any clone

Read this at step 1, alongside the user's decisions. A "policy" named in a request is a
name, and the name is not the repo: it may be a method over someone else's backbone, a
family of checkpoints of which one fits the benchmark, or a title two papers share. This
research decides whether the campaign is serve-and-eval or data engineering.

## Establish the identity

Record the paper (arXiv id, not title), the official repo and its license, framework and
CUDA pins, the released-checkpoint inventory with the benchmark each was trained for, the
finetuning recipe and modes the repo ships (read from its code), and what its issue tracker
says about the hardware the campaign will use.

## The coverage tier, per (policy, benchmark) pair

| tier | meaning | work |
|---|---|---|
| released checkpoint | official weights for this benchmark | serve + eval; retrain only when the user asks |
| recipe, no weights | configs exist, checkpoint doesn't | finetune from their base |
| no support | benchmark absent from the repo | author data config + conversion yourself |

Scope the campaign off this table. A released checkpoint scored through `cross-eval` is also
the baseline any finetune of the same pair must beat.

## Dependency inventory, before anything is submitted

List everything the run loads besides the base checkpoint: auxiliary train-time models,
tokenizers, backbones the config fetches by repo id, optional package extras. For each,
record where it comes from and whether this account has access; name to the user anything
behind a gate it cannot pass.

## Acceptance criteria (by the end of the smoke)

- **Load.** The model loads end to end from the pre-fetched files under
  `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1`. Files existing is not loading offline.
- **Device.** One forward pass executes on a GPU of the target type.
  `torch.cuda.is_available()` is not evidence.
- **Start point.** The base checkpoint starts a *new* run: the first logged step is the
  intended start, and the number of optimizer steps executed equals the number requested.
  Exit status 0 is not evidence of either.
- **Auxiliary models.** Any auxiliary model run differently from its release (a variant,
  another batch size, a modified copy) matches the released form numerically on the same
  inputs, difference recorded; the policy repo is untouched (`git status`).

Artifact: one line per pair in `campaign.md` — tier, base checkpoint, recipe path, and the
dependencies found — and a line naming the context that runs the campaign from step 2 on,
`subagent` or `main`.
