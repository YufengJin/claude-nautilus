# Training pitfalls, by symptom

Read this when the smoke fails on the backward pass, OOMs, produces NaN, or when a
long run is about to start. Each entry is one symptom, one cause, one fix. Match
the symptom before changing anything: most of these look like several other things.

## Check these first

Four one-liners answer most questions faster than reading a traceback:

1. `{n: p.requires_grad for n, p in model.named_parameters()}` — does the frozen
   set match what you intended?
2. `sum(p.numel() for p in model.parameters() if p.requires_grad) / 1e6` — is the
   trainable count the number you sized the strategy against?
3. The learning rate at step 0. It should be `peak_lr / (warmup_steps + 1)`,
   neither 0 nor peak. Both wrong values produce a flat loss that looks like a
   data problem.
4. The first five losses. Decreasing is not required; NaN or a constant is a
   finding.

## PyTorch

**`RuntimeError: Expected to mark a variable ready only once`, at the first
backward.** DDP expects every parameter to receive a gradient, and LoRA or a
frozen backbone means some do not. Set `find_unused_parameters=True` —
`wrap_ddp` in the library already does.

**Loss is NaN from step 1, or the scaler complains about Inf gradients.** bf16 and
`GradScaler` used together. bf16 has fp32's exponent range, so gradients do not
underflow and the scaler corrupts them. Drop the scaler; only fp16 needs one.

**OOM while training what looks like a handful of parameters.**
`AdamW(model.parameters(), ...)` allocates first and second moments for every
parameter, frozen ones included. Pass
`[p for p in model.parameters() if p.requires_grad]`.

**Pretrained weights land on rank 0 only, or a freeze pattern applies on rank 0
only.** The model was wrapped in DDP before being set up. The order is
`to(device)` → load → `setup_finetune_mode` → wrap. DDP holds a snapshot.

**"saved tensor was overwritten", or intermittent backward crashes.** Gradient
checkpointing with DDP `static_graph=True`. Static graph requires the same
backward graph each step; checkpointing rebuilds it. Keep checkpointing, drop
static graph.

**`fully_shard` errors on DTensor incompatibility for `lora_A` / `lora_B`.** FSDP2
sharding tiny adapter tensors. Use DDP for LoRA; keep FSDP2 for full finetunes of
large models.

**Resume crashes with a state-dict mismatch.** DCP and safetensors were mixed. DDP
and single-GPU runs save safetensors; FSDP2 saves DCP. A checkpoint written by one
does not load into the other.

**A single `.pt` file that nobody can match to a run.** Save a step directory —
`<step>/{model.safetensors, optimizer.pt, metadata.pt}` written to a temporary
name and renamed — so an interrupted save leaves no half-written checkpoint.

## JAX / Flax NNX

**OOM at init, or every parameter replicated when FSDP was intended.** NNX is
eager: `MyModule(rngs=rngs)` allocates on the default device immediately. Wrap
init in `jax.jit(init_fn, out_shardings=state_sharding)` and call it inside the
mesh context.

**OOM at `tx.init(params)` with no other explanation.** `optax.adamw` with
`weight_decay=0`. Use `1e-10`; the difference is numerically irrelevant and the
allocation behaviour is not.

**`ValueError: must provide structure for restoration` from Orbax.** Restore needs
the pytree shape up front. Pass an abstract state built with `jax.eval_shape` over
the state pytree.

**"no active mesh", or "cannot nest set_mesh".** `jax.sharding.set_mesh` is a
context manager, not a global setter. Create one mesh at the top level and pass it
around.

**Training destabilises somewhere past a thousand steps on a large model.**
RMSNorm or LayerNorm computed in bf16 — sums of squares lose precision. Cast to
fp32 inside the norm and back at its output.

## After the smoke

The smoke proves the pipeline, not the run. Before a long training job: confirm
the output directory is a mounted volume, confirm the checkpoint interval is
something you can afford to lose, and confirm that whatever the trainer reports as
validation is not the training set — the Hydra adapter, for one, deliberately
returns the training dataset for validation.
