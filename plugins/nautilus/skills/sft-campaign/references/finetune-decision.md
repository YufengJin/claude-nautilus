# Full-parameter vs LoRA — ask first; inputs and steps for when they are needed

Read this at step 1, after the user has been asked (SKILL step 1). The decision table is for
the user who says "you tell me"; do not gather inputs before asking. The sample budget
applies to every mode, the rest to LoRA.

**Once a mode is chosen, check what the repo ships before injecting anything.** Grep the
training config and model builder for `use_lora`, `lora_rank`, `peft`, `freeze`,
`trainable_modules`. The injection steps below apply only when the repo has none.

## Decision inputs (only when the user asks for a recommendation)

Start from what the repo ships: its own recipe keeps its loss, schedule and checkpoint
machinery, and that argument usually wins. LoRA by injection is code the campaign owns, so
it must earn its place:

| situation | choice | why |
|---|---|---|
| official finetune recipe exists for this pair | full, their recipe | schedules, EMA, ckpt format come for free |
| demos ≲ a few thousand, benchmark-scale SFT | either | compute and storage decide, not expected success |
| GPU budget is one workstation card | LoRA (or freeze-backbone) | params + grads + optimizer state set the cost, not batch size |
| stack is plain HF transformers | LoRA arm is cheap | PEFT composes |
| stack is a bespoke DiT/DeepSpeed/JAX pipeline | full, unless the comparison is the goal | injection costs more than the information gained |
| many pairs share one base | LoRA per pair | adapters are far smaller than full checkpoints |

## The sample budget and the learning rate (every mode)

VRAM decides whether a step *runs*; the sample budget decides whether the run *means*
anything. At step 1, record beside the VRAM estimate in `campaign.md`:

- the recipe's steps × effective batch, and the fraction of it the user's budget buys;
- the learning rate, and how it was derived from the recipe's for this mode and for the
  effective batch you can afford.

Before training, compute the **loss floor**: the loss of the best constant predictor of the
trainer's own target (normalized actions, or whatever it derives from them), under its own
loss. A run whose final loss is not below that floor is reported as one that did not learn,
whatever its slope.

## Injection steps (PyTorch / PEFT), zero source edits

1. **Dry-run the module tree** (meta device is fine): print `named_modules()` and write down
   the modules meant to carry LoRA and those meant to be trained densely and saved with the
   adapter (`modules_to_save`). LoRA covers the attention and MLP Linears of the language
   model, action expert and vision tower; anything left out is listed with its reason.
2. **Match and compare** the modules PEFT selects with that list.
3. **Wrap without forking the trainer.** Subclass the repo's trainer in a *new* file,
   override only model construction to apply `get_peft_model` after the pretrained load, and
   print the trainable-parameter count.
4. **Distributed**: start from the repo's existing distributed config, unchanged.
5. **Smoke on the prod path**, multi-GPU whenever the real run is, then open its checkpoint.

Accept the injection when, read from the instantiated model and the smoke's files:

- the modules matched by LoRA and by `modules_to_save` equal the written list exactly, none
  missing and none extra, and counted before training;
- every action-specific, embodiment-specific or newly initialized module is trainable: state
  and action projections, time embeddings, expert-path modulation norms, and every tensor
  absent from the base checkpoint;
- the trainable count is a low single-digit percentage plus `modules_to_save`;
- the parameters across all optimizer groups are exactly those with `requires_grad`, and
  after one optimizer step every frozen tensor is bit-identical to before;
- the first checkpoint holds the expected count of `lora_A` / `lora_B` / `modules_to_save`
  keys, its EMA copy (checked separately, if any) does too, and the optimizer file is sized
  for the trainable parameters, not the whole model.

## Resuming a LoRA run

A resume that ran is not evidence. Before relying on any resume path, load the checkpoint
the way the trainer does and compare a handful of `lora_A` / `lora_B` tensors with the saved
adapter **after** every wrapping step the trainer performs: they are equal, and the
trainable count equals the original run's, which is above 0. Until that passes, no chain or
save interval may assume the run can resume. Changing the trainer's semantics is the
campaign's decision to record, not the probe's to make silently.

## Comparison hygiene

A full-vs-LoRA claim needs matched data, steps, global batch, schedule shape and eval
protocol — vary only the finetuning method, and the learning rate stated per arm with its
derivation. Report the gap between the two loss curves at matched steps. Evaluate both on the
identical benchmark subset and seed and report Wilson CIs; overlapping intervals support no
ranking.

## Serving a LoRA checkpoint

Merge offline once, then serve the merged weights through the unmodified full-checkpoint
path. All of these must hold; the merge script refuses to write its output otherwise:

1. with the PEFT wrapping rebuilt exactly as the training runner did,
   `load_state_dict(strict=False)` reports **missing=0 and unexpected=0** (for an
   adapter-only checkpoint, over the adapter keys);
2. after `merge_and_unload()`, **zero residual PEFT keys**;
3. the merged key set and shapes **equal the full-parameter checkpoint's** (with no full
   finetune, the unwrapped training model's);
4. the `lora_B` tensors are non-zero and the merged weights differ from base, so the base
   model's score can never be reported as the finetune's.

The server refuses any checkpoint directory still containing `adapter_config.json`.
