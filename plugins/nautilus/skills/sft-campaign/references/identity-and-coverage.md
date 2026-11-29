# Identity and coverage — what the policy is, before any clone

Read this at step 1, alongside the user's decisions. A "policy" named in a request is a
name, and the name is not the repo: it may be a post-training method over someone else's
backbone, a family of checkpoints of which one fits the benchmark, or a paper whose title
another field also uses. Ten minutes of research here decides whether the campaign is a
serve-and-eval afternoon or a week of data engineering.

## Establish the identity

Paper (arXiv id, not title — titles collide), official repo and its license, framework and
CUDA pins, the released-checkpoint inventory with the benchmark each was trained for, and
the finetuning recipe the repo ships (most academic VLA repos ship full-parameter only; a
`use_lora` flag is worth a grep before assuming otherwise).

Evidence: "4D-WAM" was a model-agnostic alignment method on two backbones with mutually
incompatible torch/CUDA pins (two containers), and another field's paper shared its name;
"GigaBrain-0.7" is a version number, not a parameter count, and its issue tracker already
recorded the RTX 5090 + torch.compile failure the campaign would otherwise have rediscovered.

## The coverage tier, per (policy, benchmark) pair

| tier | meaning | work |
|---|---|---|
| released checkpoint | official weights for this benchmark | serve + eval only; never retrain |
| recipe, no weights | configs exist, checkpoint doesn't | finetune from their base |
| no support | benchmark absent from the repo | author data config + conversion yourself |

Scope the campaign off this table; the tiers differ by an order of magnitude of work, and a
released checkpoint scored through `cross-eval` is also the baseline any finetune of the
same pair must beat.

## Hidden dependencies to hunt now, not at submit time

- **Auxiliary train-time models** the method needs (alignment or distillation heads) whose
  checkpoints are not in the release, or ship in an incompatible variant, or hard-code
  batch=1 — patch a *copy* of the package on the Python path, verify numerically against
  batch=1, and leave the repo untouched.
- **Gated tokenizers**: a same-base `onnx-community/` or `mlx-community/` derivative usually
  ships them ungated — only weights are truly gated.
- **Base checkpoints that embed a step counter**: a weight-only resume restores
  `global_step` ≈ max and exits "already trained"; strip the counter into a `*_step0.pt` copy.
- **Optional extras**: a policy inside a multi-policy repo installs as
  `pip install repo[thatpolicy]`; the bare package imports and fails deeper in.
- **Second downloads at load time**: the config names a backbone repo id fetched by
  `from_pretrained`; pre-fetch it (on the login node) and prove the load under
  `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1` — files existing is not loading offline.
- **Architecture pins against the host**: an sm_120 card fails old CUDA pins at kernel
  launch, not at import — `torch.cuda.is_available()` still says True.

Artifact: one line per pair in `campaign.md` — tier, base checkpoint, recipe path, and the
hidden dependencies found.
