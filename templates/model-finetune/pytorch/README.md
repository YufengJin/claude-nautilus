# PyTorch Finetune Templates

Drop these 8 files into your project's `train_lib/` (or similar) directory. They form a complete trainer that supports single-GPU, DDP, and FSDP2.

## Files (in import order)

| File | What it provides |
|------|------------------|
| `config.py` | `TrainCfg` dataclass — all hyperparameters in one frozen object |
| `distributed.py` | `setup_distributed()`, `wrap_ddp()`, `wrap_fsdp2()`, `is_main()` |
| `amp.py` | `make_amp_context()` — bf16 autocast, no GradScaler |
| `optim.py` | `build_optimizer()`, `make_lr_fn()` — AdamW + cosine warmup |
| `lora.py` | `LoRALinear`, `inject_lora()` — drop-in replace any `nn.Linear` |
| `freeze.py` | `setup_finetune_mode()` — one-line switch between full / freeze / lora |
| `checkpoint.py` | `save_ckpt_safetensors`, `load_ckpt_safetensors`, DCP variants |
| `train.py` | The main `train(model, loader, cfg, loss_fn)` loop |

## Minimum dependencies

```
torch>=2.4
safetensors>=0.4
wandb           # optional
```

For FSDP2 you also need `torch>=2.4` (where `fully_shard` API stabilized).

## Launch examples

```bash
# Single GPU
python script.py

# DDP, 4 GPUs
torchrun --standalone --nnodes=1 --nproc_per_node=4 script.py

# FSDP2, 4 GPUs (set distributed="fsdp2" in TrainCfg)
torchrun --standalone --nnodes=1 --nproc_per_node=4 script.py

# Multi-node (2 nodes, 8 GPUs each)
torchrun --nnodes=2 --nproc_per_node=8 --node_rank=$NODE_RANK \
    --master_addr=$MASTER_IP --master_port=29500 script.py
```

## Wiring your code

Your project provides 3 things:

```python
from train_lib.config import TrainCfg
from train_lib.train import train

# 1. Model factory
model = MyModel(...)

# 2. DataLoader
loader = DataLoader(my_dataset, batch_size=32, ...)

# 3. Loss function: (model, batch) -> scalar tensor
def loss_fn(model, batch):
    x, y = batch
    return torch.nn.functional.cross_entropy(model(x), y)

# Run
cfg = TrainCfg(exp_name="run1", num_train_steps=10_000, ...)
train(model, loader, cfg, loss_fn)
```

That's it.
