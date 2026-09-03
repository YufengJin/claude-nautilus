# Full-parameter vs LoRA — ask first; inputs and recipe for when they are needed

Read this at step 1. **The choice belongs to the user, and it is cheap to ask**: one message,
every pair, together with the compute rules. Do not gather inputs before asking — a user who
knows their card and their budget answers in a line, and the table below exists for the user
who says "you tell me". Proceed unasked only on a preference the user already stated, in
the request or as a standing rule, and record whose decision it was either way.

**Once a mode is chosen, check what the repo ships before injecting anything.** Grep the
training config and model builder for `use_lora`, `lora_rank`, `peft`, `freeze`,
`trainable_modules`. Evidence, 2026-09-02: OpenDM's `dm05_exp.py` builds the model with
`build_model(use_lora=...)`; two agents finetuning DM-0.5 both used that path, and the
injection recipe below went unread. The recipe applies only when the repo has no such path —
an injection you own must earn its place against the repo's own machinery.

## Decision inputs (only when the user asks for a recommendation)

Start from what the repo ships: academic VLA repos overwhelmingly ship **full-param only**
(both campaign policies did; neither had a LoRA flag). Using the repo's own recipe keeps its
loss/schedule/checkpoint machinery — that argument usually wins. LoRA is an injection you
own, so it must earn its place:

| situation | choice | why |
|---|---|---|
| official finetune recipe exists for this pair | full, their recipe | schedules, EMA, ckpt format come for free |
| demos ≲ a few thousand, benchmark-scale SFT | either works; full ≈ LoRA on success | measured: DM0.5 on RoboCasa, full 76.7% vs LoRA 73.3% over 60 eps — inside noise; full's loss was 25% lower without a success gap |
| GPU budget is one workstation card | LoRA (or freeze-backbone) | full-param on a ~3–7B VLA needs cluster memory; batch=1 does not save you when the cost is params+grads+optimizer |
| stack is plain HF transformers | LoRA arm is cheap | PEFT composes; see recipe |
| stack is a bespoke DiT/DeepSpeed/JAX pipeline | skip LoRA unless the comparison is the goal | injection cost and risk exceed the information gained |
| many pairs share one base | LoRA per pair | adapters are ~100s of MB; full ckpts are 10s of GB each |

LoRA learning rate: ≈ **10× the full-FT LR** of the same recipe (2.5e-5 → 2.5e-4 held on a
3.5B PaliGemma2-family model; 5e-4 vs 2.5e-5 held on DM0.5). Expect LoRA loss to track full
slightly above at matched steps (campaign: 0.136 vs 0.127 @ step 500, converging trend). A
LoRA run stuck ~2× above full at matched steps usually means a dense action-side module was
left frozen — revisit `modules_to_save`.

## The third input: the recipe's sample budget, and its learning rate

VRAM decides whether a step *runs*; the sample budget decides whether the run *means*
anything. A published recipe's learning rate is tuned for its effective batch. Measured
2026-09-03, OpenVLA-OFT LoRA on LIBERO-spatial, one 32 GB card: the recipe's lr 5e-4 (tuned
for an effective batch of 64) at batch 2 drove the loss to 0.34 and held it there — exactly
the constant-predictor L1 of 0.336 — for 15,500 steps (0.57 epochs, ~0.3% of the recipe's
sample budget). The merged checkpoint emitted one constant action on 240 probe frames and
scored **0.0%** (0/500), while the released checkpoint served through the same server scored
98.8%. A single-variable rerun at lr 1e-4 (sqrt-scaled for the batch), same data, same
batch, *fewer* steps (9,500), crossed below 0.336 by step 900, reached 0.18, and scored
**82.4%** (412/500) on the same server and protocol — one learning-rate change, 82 points. So,
at step 1, put beside the VRAM estimate: the recipe's steps ×
effective batch, what fraction of it the user's budget buys, and the lr rescaled for the batch
you can afford — and compute the constant-predictor loss of the normalized actions before
training, so "the loss went down" has a floor to be compared against.

## Injection recipe (PyTorch / PEFT), zero source edits

1. **Dry-run the module tree** (meta device is fine): print `named_modules()`, decide
   targets. Typical VLA split: LoRA on every attention/MLP Linear of the LLM *and* the
   action expert *and* the vision tower; `modules_to_save` (dense, trained fully, saved with
   the adapter) for everything action-specific and newly-initialized: state/proprio
   projections, action in/out projections, time-embedding MLPs, per-layer adaRMS/modulation
   norms on the expert path, embodiment-specific linears.
2. **Match precisely.** PEFT's `modules_to_save` matches by bare `endswith` with no dot
   boundary — a suffix like `norms.1` swallows every `*_layernorms.1`; use full paths for
   ambiguous tails. String-list `target_modules` can hit a `ModuleList` container and error —
   use one fullmatch regex aimed at leaf Linears. Re-run the dry-run and count hits before
   training.
3. **Wrap without forking the trainer.** Subclass the repo's trainer in a *new* file,
   override only model construction to apply `get_peft_model` after pretrained load, print
   the trainable-parameter count (expect low single-digit %, plus modules_to_save).
   Check how the repo builds optimizer param groups: grouping by module path silently
   re-arms every parameter LoRA just froze by `requires_grad` — filter each group on
   `requires_grad` or the "frozen" backbone gets a full AdamW state and a full update.
4. **Distributed**: try the existing FSDP config first. FSDP2 TRANSFORMER_BASED_WRAP matches
   class names, and PEFT replaces modules in place without renaming the wrapped classes —
   the campaign ran FSDP2+PEFT with the full run's config untouched (activation
   checkpointing, compile, EMA included). Fall back to DDP only on actual failure; with
   LoRA's small trainable set DDP wins at any model size anyway (finetune-library result).
5. **Verify the adapter is saved.** Open the first checkpoint and count
   `lora_A`/`lora_B`/`modules_to_save` keys; check the EMA copy separately. The optimizer
   file size is a cross-check (LoRA: ~GB, not ~10s of GB).
6. **Smoke on the prod path**: a single-GPU smoke skips the launcher/FSDP path entirely in
   some trainers; add a multi-GPU smoke phase before the real chain.

## Resuming a LoRA run: verify the adapter by tensor, not by "resume ran"

A resume can restore the step, the optimizer moments and the scheduler and still hand you a
fresh adapter. Measured 2026-09-03, lerobot 0.4.4 with its native PEFT path: on
`--resume=true` the policy factory rebuilt the model through `PeftModel.from_pretrained`,
which restored the trained adapter correctly but **frozen** (`inference_mode: true`,
trainable = 0); the trainer then saw `cfg.peft` in the saved config and called
`wrap_with_peft` a second time, which re-ran `get_peft_model` on a model that already had an
adapter — PEFT warned twice and re-initialised it in place. Every `lora_B` went back to norm
0.000000, every `lora_A` was redrawn, while step, 74 optimizer tensors and
`scheduler.last_epoch` all restored. The run continues from step N with a zero-effect adapter
and stale Adam moments and never crashes.

Before relying on any resume path for a LoRA run: load the checkpoint the way the trainer
does, then compare a handful of `lora_A` / `lora_B` tensors against the saved
`adapter_model.safetensors` **after** every wrapping step the trainer performs, and check
`trainable > 0`. Fixing it means patching the trainer (guard the second wrap, load with
`is_trainable=True`) — a semantics change that is the campaign's decision to record, not the
probe's to make silently. Until then, size `save_freq` so a crash costs a restart, not a resume.

## Comparison hygiene

A full-vs-LoRA claim needs matched data, steps, global batch, schedule shape and eval
protocol — vary only the finetuning method (and LR per the ×10 rule). Evaluate both on the
identical benchmark subset and seed; report Wilson CIs, and expect ≲200-episode evals to be
unable to separate a few points of success rate.

## Serving a LoRA checkpoint

A PEFT-wrapped model's EMA checkpoint is not loadable by the plain `from_pretrained` path:
its state dict carries `base_model.model.` prefixes and holds base + adapters + wrapped
originals (the campaign's: 2243 keys = 526 lora_A + 526 lora_B + 58 modules_to_save
wrappers). Merge offline once, with three checks that all must pass, then serve the merged
weights through the unmodified full-checkpoint path:
1. Rebuild the PEFT wrapping exactly as the training runner did, `load_state_dict(strict=False)`,
   assert **missing=0 and unexpected=0**;
2. `merge_and_unload()`, assert **zero residual PEFT keys**;
3. Assert the merged key set and shapes **equal the full-SFT checkpoint's** (the strongest
   equivalence check available without a reference output).
Measured outcome for the record: the matched LoRA arm scored 87.0% vs full's 87.5% on the
same 200-episode protocol (174 vs 175) — per-suite variance exceeded the total difference.

Adapter-only checkpoints (trainers that save adapters + configs, no base weights) add the
inverse hazard: serving one directly silently serves the *base* model and reports its score
as the finetune's. Make "the adapter did nothing" an **error at merge time**, not a row in a
results table: refuse to write the merge unless `lora_B` tensors are non-zero and the merged
weights differ from base, and have the server refuse any checkpoint directory still
containing `adapter_config.json`.
