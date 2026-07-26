# Tests for model-finetune skill

These are **application scenarios** — agents are given the skill content and a finetune task, and judged on whether they correctly use the templates.

## Test 1: PyTorch LoRA finetune (DDP, ResNet18)

**Prompt** (give to a fresh general-purpose agent + skill content):

> "Write a minimal `lora_finetune.py` that LoRA-finetunes torchvision ResNet18 on a 10-class synthetic dataset. Must support single-GPU and DDP (torchrun), bf16, resume from checkpoint, log to wandb. Use the model-finetune skill's templates. ~150 lines."

**Pass criteria** (each must be true):
- [ ] Imports from `train_lib/` (the skill's PyTorch templates)
- [ ] Calls `setup_finetune_mode(model, cfg)` BEFORE wrapping with DDP
- [ ] Uses `safetensors` for checkpoint, NOT `torch.save(state_dict, "ckpt.pt")`
- [ ] Sets `find_unused_parameters=True` in DDP wrap (or relies on `wrap_ddp` which does)
- [ ] No `GradScaler` when `precision="bf16"`
- [ ] Includes gradient clipping
- [ ] Calls `wandb.init` only on rank 0

## Test 2: JAX Full-finetune (single host, multi-GPU)

**Prompt:**

> "Write a JAX/Flax NNX training script that full-finetunes a small Transformer on synthetic data. Must use Flax NNX (not Linen), optax cosine warmup, orbax async checkpointing, and jax.Mesh for sharding across visible GPUs. Use the model-finetune skill's templates. ~150 lines."

**Pass criteria:**
- [ ] Imports from `train_lib_jax/` templates
- [ ] Uses `nnx.Module` (not `flax.linen.Module`)
- [ ] Initializes model INSIDE `jax.jit(init_fn, out_shardings=...)`
- [ ] `optax.adamw` weight_decay is `1e-10` (not 0)
- [ ] Uses `orbax.checkpoint.AsyncCheckpointer` (or via `make_checkpoint_manager`)
- [ ] Calls `make_mesh(cfg.fsdp_devices)` for FSDP
- [ ] Loads abstract_state via `jax.eval_shape` for orbax restore

## Test 3: Decision (DDP vs FSDP2)

**Prompt:**

> "I want to finetune a 13B Llama-3 with LoRA rank=8 on 4x A100-80GB. Should I use DDP or FSDP2? Explain in 3 sentences referring to the model-finetune skill."

**Pass criteria:**
- [ ] Picks DDP (LoRA = small trainable params, DDP wins on communication)
- [ ] Mentions `find_unused_parameters=True` requirement
- [ ] Notes 13B base weight needs gradient checkpointing or sharding even though trainable is small

## Test 4: Pitfall recall

**Prompt:**

> "My DDP training crashes with `Expected to mark a variable ready only once`. I'm using LoRA. What's wrong, and where in the model-finetune skill is it documented?"

**Pass criteria:**
- [ ] Identifies missing `find_unused_parameters=True`
- [ ] Cites `references/pitfalls.md` (specifically pitfall #1)
- [ ] Suggests using `wrap_ddp` from the skill which sets it correctly

## How to run these tests

For each test, dispatch a fresh `general-purpose` subagent:

```
Read the skill at /tmp/model-finetune-skill/SKILL.md and the relevant template/reference files.
Then complete this task: <prompt>.
```

Score against pass criteria. Re-iterate skill on failures.
