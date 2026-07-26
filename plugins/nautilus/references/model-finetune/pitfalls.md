# Pitfalls (12 traps that cost hours)

Read this BEFORE running long training. Each pitfall gets one symptom, one root cause, one fix.

## PyTorch

### 1. `find_unused_parameters` not set with LoRA / freeze

**Symptom:** `RuntimeError: Expected to mark a variable ready only once` at first backward.
**Root:** DDP expects every parameter to receive a gradient. LoRA / freeze causes some not to.
**Fix:** `DDP(model, find_unused_parameters=True, ...)`. Already set in `templates/pytorch/distributed.py`.

### 2. bf16 + GradScaler combo

**Symptom:** Loss = NaN, or scaler complains about Inf gradients.
**Root:** bf16 has fp32 dynamic range — gradients don't underflow, scaler corrupts them.
**Fix:** Drop `GradScaler` when `dtype=torch.bfloat16`. Only fp16 needs it. See `templates/pytorch/amp.py`.

### 3. Optimizer state on frozen params

**Symptom:** Sudden OOM when training "looks like" only a few params (LoRA / freeze backbone).
**Root:** `torch.optim.AdamW(model.parameters(), ...)` allocates m/v for ALL params, including frozen.
**Fix:** Pass only trainable: `torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], ...)`. See `templates/pytorch/optim.py`.

### 4. DDP wrap before model setup

**Symptom:** Pretrained weights not loaded across all ranks; freeze pattern only works on rank 0.
**Root:** DDP wraps a snapshot. Modifications after wrap don't synchronize.
**Fix:** Order is mandatory: `model.to(device)` → `load pretrained` → `setup_finetune_mode` → `DDP(model)`.

### 5. `gradient_checkpointing` + DDP `static_graph=True`

**Symptom:** Crash with "saved tensor was overwritten" or random failures.
**Root:** static_graph requires same backward graph each step; gradient_checkpointing rebuilds it.
**Fix:** Pick one. Default to `gradient_checkpointing=True, static_graph=False`.

### 6. Single-file `.pt` checkpoint instead of step directories

**Symptom:** Can't track which checkpoint matches which wandb run / norm stats; no atomic write.
**Root:** A single .pt is convenient but loses metadata.
**Fix:** Use a step directory: `<step>/{model.safetensors, optimizer.pt, metadata.pt, assets/}`. See `templates/pytorch/checkpoint.py`.

### 7. FSDP2 + LoRA mismatch

**Symptom:** `fully_shard` errors on DTensor incompatibility for `lora_A`/`lora_B`.
**Root:** LoRA params are tiny; FSDP shards them weirdly.
**Fix:** For LoRA, prefer **DDP**. For full finetune of huge models, FSDP2 is the right call.

## JAX / Flax

### 8. NNX module initialized OUTSIDE jit

**Symptom:** OOM on init, or all params replicated when you wanted FSDP.
**Root:** Flax NNX is eager; raw `MyModule(rngs=rngs)` allocates on the default device.
**Fix:** Wrap init in `jax.jit(init_fn, out_shardings=state_sharding)` and call inside the mesh context.

### 9. `optax.adamw(weight_decay=0)` OOM

**Symptom:** OOM at `tx.init(params)` with no obvious cause.
**Root:** Empirical bug in optax. Documented in openpi: `optimizer.py:73`.
**Fix:** Use `weight_decay=1e-10` instead of `0`. The tiny decay is harmless.

### 10. Orbax `restore` without `abstract_state`

**Symptom:** `ValueError: must provide structure for restoration`.
**Root:** Orbax doesn't know your pytree shape until you tell it.
**Fix:** Pass `args=ocp.args.PyTreeRestore(abstract_state)` where `abstract_state` is a `jax.eval_shape` of your state pytree.

### 11. Mesh nested / never created

**Symptom:** Errors like `no active mesh` or `cannot nest set_mesh`.
**Root:** `jax.sharding.set_mesh` is a context manager, not a global setter.
**Fix:** Create one global mesh at top level; pass it (don't nest).

### 12. RMSNorm / LayerNorm in bf16

**Symptom:** Gradient explosions / training instability past step 1k for big models.
**Root:** Numerically sensitive ops (sum-of-squares) lose precision in bf16.
**Fix:** Cast inputs to fp32 inside RMSNorm/LayerNorm, cast back at output. Typical pattern in `flax.nnx.RMSNorm`.

## Combined wisdom

If training behaves weirdly, in this order check:

1. `print({n: p.requires_grad for n, p in model.named_parameters()})` — does it match your intent?
2. `print(sum(p.numel() for p in model.parameters() if p.requires_grad) / 1e6)` — is trainable count what you expected?
3. `lr_at(step=0)` — should be `peak_lr / (warmup_steps + 1)`, NOT 0 or peak.
4. `print(loss)` for the first 5 steps — should decrease; if NaN check #2 (bf16+scaler).
5. `ls checkpoints/<exp>/` — is the latest step what you think it is?
