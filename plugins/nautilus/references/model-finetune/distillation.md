# 训练知识蒸馏：LoRA & Full-Finetune 通用代码模板

> 来源：openpi (`scripts/train.py`, `scripts/train_pytorch.py`, `src/openpi/models/lora.py`, `src/openpi/training/optimizer.py`, `pi0_config.py:get_freeze_filter`)
> 目标：抽离与 π₀ 模型无关的训练范式，未来对任何 PyTorch / JAX 网络做 LoRA 或 Full-Finetune 都能直接套用。

---

## 目录

- [0. 一图看懂训练流水线（与具体网络无关）](#0)
- [1. 共享层：配置 / 优化器 / LR 调度（最重要）](#1)
- [2. Full-Finetune 通用 PyTorch 模板](#2)
- [3. LoRA：原理 + 三种实现方式](#3)
- [4. Freeze Filter：用最少代码冻结一半模型](#4)
- [5. Checkpoint / Resume 通用模板](#5)
- [6. 显存优化清单（4090 24GB 实战）](#6)
- [7. 把这套搬到任何新网络的 Checklist](#7)

---

<a id="0"></a>
## 0. 一图看懂训练流水线（任何网络通用）

```
TrainConfig (dataclass)
    ├─ model_config         ──► build model ──► load pretrained weights ──► [optional] freeze backbone
    ├─ data_config          ──► DataLoader (transform pipeline + norm stats)
    ├─ optimizer_config     ──► AdamW(only requires_grad=True) ──► clip_by_global_norm
    ├─ lr_schedule_config   ──► warmup + cosine_decay
    └─ checkpoint_config    ──► save: {model.safetensors, optimizer.pt, metadata.pt, assets/}
                                load: 同上 → resume

while step < num_train_steps:
    batch = next(iter)
    lr   = lr_schedule(step)              # 手动设到 param_groups
    loss = model(obs, actions).mean()
    loss.backward()
    clip_grad_norm_(params, max_norm=1.0)
    optim.step(); optim.zero_grad(set_to_none=True)
    if step % log_interval  == 0: log(loss, lr, grad_norm)
    if step % save_interval == 0: save_checkpoint(...)
```

**核心抽象**：所有跟"具体网络"相关的东西只在 `model = build_model(config.model_config)` 一行；其余都通用。

---

<a id="1"></a>
## 1. 共享层：配置 / 优化器 / LR 调度（最重要）

### 1.1 TrainConfig dataclass —— 把所有超参收进一个对象

抽自 `src/openpi/training/config.py:466+` 的精华版：

```python
import dataclasses
from typing import Protocol, Any
from pathlib import Path

@dataclasses.dataclass(frozen=True)
class TrainConfig:
    # 实验标识
    name: str                             # 配置注册名（pi0_libero, ...）
    exp_name: str                         # 本次 run 的目录名
    project_name: str = "my_project"      # wandb project

    # 模型 / 数据 / 优化器（都是 dataclass，互相解耦）
    model: Any                            # ModelConfig：决定网络结构
    data: Any                             # DataConfig：决定数据集
    optimizer: "AdamWConfig"              # 优化器超参
    lr_schedule: "CosineDecayConfig"      # 学习率调度

    # 训练超参
    batch_size: int = 32
    num_train_steps: int = 30_000
    seed: int = 42
    log_interval: int = 100
    save_interval: int = 5_000
    keep_period: int = 10_000

    # Finetune 关键开关（决定是 full / lora / freeze backbone）
    weight_loader: Any = None             # 怎么加载预训练权重
    freeze_filter: Any = None             # 哪些参数冻结（默认 None=全训）
    ema_decay: float | None = None        # LoRA 时通常关掉

    # 显存 / 分布式
    fsdp_devices: int = 1
    pytorch_training_precision: str = "bfloat16"
    overwrite: bool = False
    resume: bool = False
    wandb_enabled: bool = True

    @property
    def checkpoint_dir(self) -> Path:
        return Path("checkpoints") / self.name / self.exp_name
```

**关键设计**：
1. **frozen=True**：超参不可变，避免训练中被改
2. **互相解耦的子 config**：换 optimizer / lr_schedule 不用改训练循环
3. **freeze_filter 与 weight_loader 配合**：LoRA / 全冻 / 全训的差别只在这两个字段

### 1.2 LR Schedule —— 余弦 + warmup 通用模板

抽自 `src/openpi/training/optimizer.py:15-31`：

```python
@dataclasses.dataclass(frozen=True)
class CosineDecayConfig:
    warmup_steps: int = 1_000
    peak_lr: float    = 2.5e-5
    decay_steps: int  = 30_000
    decay_lr: float   = 2.5e-6   # 最终残留 lr，不用 0

# JAX/optax 版
def make_jax_schedule(c):
    import optax
    return optax.warmup_cosine_decay_schedule(
        init_value=c.peak_lr / (c.warmup_steps + 1),  # 起点小但非 0
        peak_value=c.peak_lr,
        warmup_steps=c.warmup_steps,
        decay_steps=c.decay_steps,
        end_value=c.decay_lr,
    )

# PyTorch 手写版（与 JAX 数值完全对齐）
import numpy as np
def make_pt_schedule(c):
    def lr_at(step: int) -> float:
        if step < c.warmup_steps:
            init_lr = c.peak_lr / (c.warmup_steps + 1)
            return init_lr + (c.peak_lr - init_lr) * step / c.warmup_steps
        progress = min(1.0, (step - c.warmup_steps) / max(1, c.decay_steps - c.warmup_steps))
        cos = 0.5 * (1 + np.cos(np.pi * progress))
        return c.decay_lr + (c.peak_lr - c.decay_lr) * cos
    return lr_at
```

### 1.3 AdamW + Gradient Clipping 通用模板

抽自 `optimizer.py:65-85` 与 `train_pytorch.py:494-500, 582`：

```python
@dataclasses.dataclass(frozen=True)
class AdamWConfig:
    b1: float = 0.9
    b2: float = 0.95
    eps: float = 1e-8
    weight_decay: float = 1e-10           # 注意：设 0 在 optax 会 OOM，写极小数
    clip_gradient_norm: float = 1.0

# PyTorch
optim = torch.optim.AdamW(
    [p for p in model.parameters() if p.requires_grad],   # 只对 trainable
    lr=cfg.peak_lr, betas=(cfg.b1, cfg.b2), eps=cfg.eps,
    weight_decay=cfg.weight_decay,
)

# 训练循环里：
loss.backward()
grad_norm = torch.nn.utils.clip_grad_norm_(model.parameters(), cfg.clip_gradient_norm)
optim.step(); optim.zero_grad(set_to_none=True)
```

> **Why clip + AdamW + cosine？** Pretrained 大模型 finetune 几乎都是这套；避免训练前期 spike，又能在后期收敛到稳定 minima。LoRA / full 都用一样的这套，唯一变的是 trainable 参数集合。

---

<a id="2"></a>
## 2. Full-Finetune 通用 PyTorch 模板

把 `scripts/train_pytorch.py` 里所有跟 π₀ 无关的代码抽出来，得到这份能直接套到任何 `nn.Module` 上的 trainer：

```python
"""generic_finetune.py — 任何 nn.Module 都能用的 Full-Finetune trainer"""
import os, time, gc, dataclasses, shutil
from pathlib import Path
import numpy as np
import torch
import torch.distributed as dist
import safetensors.torch
import wandb

# ======== 1. DDP 初始化（任何模型通用） ========
def setup_ddp():
    world_size = int(os.environ.get("WORLD_SIZE", "1"))
    use_ddp = world_size > 1
    if use_ddp and not dist.is_initialized():
        backend = "nccl" if torch.cuda.is_available() else "gloo"
        dist.init_process_group(backend=backend, init_method="env://")
    local_rank = int(os.environ.get("LOCAL_RANK", "0"))
    device = torch.device(f"cuda:{local_rank}" if torch.cuda.is_available() else "cpu")
    if torch.cuda.is_available():
        torch.cuda.set_device(device)
    return use_ddp, local_rank, device

def is_main_process():
    return (not dist.is_initialized()) or dist.get_rank() == 0

def unwrap(model):
    return model.module if isinstance(model, torch.nn.parallel.DistributedDataParallel) else model

# ======== 2. Checkpoint 通用读写 ========
def save_checkpoint(ckpt_root: Path, step: int, model, optim, extra: dict | None = None):
    if not is_main_process(): return
    final = ckpt_root / f"{step}"
    tmp   = ckpt_root / f"tmp_{step}"
    if tmp.exists(): shutil.rmtree(tmp)
    tmp.mkdir(parents=True, exist_ok=True)
    safetensors.torch.save_model(unwrap(model), tmp / "model.safetensors")
    torch.save(optim.state_dict(), tmp / "optimizer.pt")
    torch.save({"step": step, **(extra or {})}, tmp / "metadata.pt")
    if final.exists(): shutil.rmtree(final)
    tmp.rename(final)

def load_checkpoint(ckpt_root: Path, model, optim, device) -> int:
    steps = [int(d.name) for d in ckpt_root.iterdir()
             if d.is_dir() and d.name.isdigit() and not d.name.startswith("tmp_")]
    if not steps: raise FileNotFoundError(ckpt_root)
    latest = max(steps); ckpt = ckpt_root / f"{latest}"
    safetensors.torch.load_model(unwrap(model), ckpt / "model.safetensors", device=str(device))
    optim.load_state_dict(torch.load(ckpt / "optimizer.pt", map_location=device, weights_only=False))
    return torch.load(ckpt / "metadata.pt", map_location=device, weights_only=False)["step"]

# ======== 3. Trainer 主体 ========
def train_loop(
    model: torch.nn.Module,                   # 任意 nn.Module，必须实现 forward(batch) -> loss(标量)
    train_loader,                             # iterable，每次 yield 一个 batch（你自己定义结构）
    cfg,                                      # 我们在 §1 定义的 TrainConfig
    pretrained_path: str | None = None,       # 想 finetune 就传，None 就 random init
    loss_fn=lambda model, batch: model(batch),# 自定义 forward→loss 的桥
    resume: bool = False,
):
    use_ddp, local_rank, device = setup_ddp()
    ckpt_root = cfg.checkpoint_dir
    ckpt_root.mkdir(parents=True, exist_ok=True)

    model = model.to(device)
    if pretrained_path is not None:
        safetensors.torch.load_model(model, f"{pretrained_path}/model.safetensors")

    if hasattr(model, "gradient_checkpointing_enable"):
        model.gradient_checkpointing_enable()

    if use_ddp:
        model = torch.nn.parallel.DistributedDataParallel(
            model, device_ids=[local_rank] if torch.cuda.is_available() else None,
            find_unused_parameters=True, gradient_as_bucket_view=True,
        )

    # —— Full-Finetune：所有参数都 trainable（与 LoRA 唯一差别在这） ——
    for p in model.parameters(): p.requires_grad = True

    optim = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=cfg.lr_schedule.peak_lr,
        betas=(cfg.optimizer.b1, cfg.optimizer.b2),
        eps=cfg.optimizer.eps,
        weight_decay=cfg.optimizer.weight_decay,
    )
    lr_at = make_pt_schedule(cfg.lr_schedule)

    global_step = load_checkpoint(ckpt_root, model, optim, device) if resume else 0

    if is_main_process() and cfg.wandb_enabled:
        wandb.init(project=cfg.project_name, name=cfg.exp_name,
                   config=dataclasses.asdict(cfg), resume="must" if resume else None)

    model.train(); start = time.time(); window = []
    while global_step < cfg.num_train_steps:
        for batch in train_loader:
            if global_step >= cfg.num_train_steps: break

            for pg in optim.param_groups:
                pg["lr"] = lr_at(global_step)

            loss = loss_fn(model, batch)
            loss.backward()
            grad_norm = torch.nn.utils.clip_grad_norm_(
                model.parameters(), cfg.optimizer.clip_gradient_norm
            )
            optim.step(); optim.zero_grad(set_to_none=True)

            if is_main_process():
                window.append({"loss": loss.item(),
                               "lr": optim.param_groups[0]["lr"],
                               "grad_norm": float(grad_norm)})
            if is_main_process() and global_step % cfg.log_interval == 0 and window:
                avg = {k: sum(w[k] for w in window)/len(window) for k in window[0]}
                if cfg.wandb_enabled: wandb.log(avg, step=global_step)
                window = []

            global_step += 1
            if global_step % cfg.save_interval == 0 or global_step == cfg.num_train_steps:
                save_checkpoint(ckpt_root, global_step, model, optim)

    if dist.is_initialized():
        dist.barrier(); dist.destroy_process_group()
```

**用法**：

```python
model = MyTransformer(...)                # 任何 nn.Module
train_loop(model, my_dataloader, cfg,
           pretrained_path="ckpts/base_model",   # 用预训练权重
           loss_fn=lambda m, b: m(**b).loss)     # 适配自己的 batch 格式
```

---

<a id="3"></a>
## 3. LoRA：原理 + 三种实现方式

### 3.1 数学（30 秒理解）

对原始线性层 `y = W x`（`W: out × in`），LoRA 加一个低秩残差：

```
y = W x  +  (α / r) * B A x         其中 A: r × in,  B: out × r,   r ≪ min(out, in)
```

- 训练时：**冻结 W**，只训 `A, B`（参数量从 `out·in` → `r·(out+in)`）
- 推理时：可以预合并 `W' = W + (α/r) B A`，零额外开销
- `rsLoRA`：把 `α/r` 换成 `α/√r`，rank 大时数值稳定（[arXiv:2312.03732](https://arxiv.org/pdf/2312.03732)）

### 3.2 实现方式 ① ：JAX Einsum 替换（openpi 的做法）

抽自 `src/openpi/models/lora.py:33-85`，最大优点是 **Drop-in 替换 Gemma 的 Einsum**：

```python
# Flax module —— 把任何 jnp.einsum(eqn, x, w) 升级为带 LoRA 残差的版本
class Einsum(nn.Module):
    shape: tuple[int, ...]
    init_fn: Initializer = nn.initializers.zeros
    lora_config: LoRAConfig | None = None

    def setup(self):
        self.w = self.param("w", self.init_fn, self.shape)
        if cfg := self.lora_config:
            shape_a, shape_b = list(self.shape), list(self.shape)
            shape_a[cfg.axes[1]] = cfg.rank   # 在 last axis 插入 rank
            shape_b[cfg.axes[0]] = cfg.rank   # 在 second-last axis 插入 rank
            self.w_a = self.param("lora_a", cfg.init_fn, shape_a)
            self.w_b = self.param("lora_b", cfg.init_fn, shape_b)

    def __call__(self, eqn: str, x):
        result = jnp.einsum(eqn, x, self.w.astype(x.dtype))
        if cfg := self.lora_config:
            eqn_a, eqn_b = self._make_lora_eqns(eqn)   # 自动改写 einsum 方程，把 rank 维插进去
            lora = jnp.einsum(eqn_a, x, self.w_a.astype(x.dtype))
            lora = jnp.einsum(eqn_b, lora, self.w_b.astype(x.dtype))
            result = result + lora * cfg.scaling_value  # α/r 或 α/√r
        return result

@struct.dataclass
class LoRAConfig:
    rank: int
    alpha: float = 1.0
    init_fn: Initializer = nn.initializers.normal(stddev=0.01)  # A 用小高斯，B 用 0
    rslora: bool = False
    axes: tuple[int, int] = (-2, -1)
    label: str = "L"   # 注入到 einsum 方程里的 rank 维标签
    @property
    def scaling_value(self):
        return self.alpha / math.sqrt(self.rank) if self.rslora else self.alpha / self.rank
```

**关键 trick**：`_make_lora_eqns` 解析原 einsum 方程 `"BTd,DH->BTH"` → 拆成两步 `"BTd,DL->BTL"` + `"BTL,LH->BTH"`，rank 维 `L` 自动注入。这样**不管原层是什么 shape，LoRA 都能套上去**。

### 3.3 实现方式 ② ：手写 PyTorch LoRA Linear（推荐通用做法）

```python
import torch.nn as nn
import math

class LoRALinear(nn.Module):
    """Drop-in replacement for nn.Linear with LoRA。"""
    def __init__(self, base: nn.Linear, rank: int = 8, alpha: float = 16.0,
                 rslora: bool = False, dropout: float = 0.0):
        super().__init__()
        self.base = base
        for p in self.base.parameters():
            p.requires_grad = False        # 冻结原权重
        self.rank, self.alpha = rank, alpha
        self.scaling = alpha / (math.sqrt(rank) if rslora else rank)
        self.lora_A = nn.Parameter(torch.zeros(rank, base.in_features))
        self.lora_B = nn.Parameter(torch.zeros(base.out_features, rank))
        nn.init.kaiming_uniform_(self.lora_A, a=math.sqrt(5))
        # B 初始化为 0 → 训练初始时 LoRA 输出 = 0，等价于原模型
        self.dropout = nn.Dropout(dropout) if dropout > 0 else nn.Identity()

    def forward(self, x):
        return self.base(x) + (self.dropout(x) @ self.lora_A.T @ self.lora_B.T) * self.scaling

    @torch.no_grad()
    def merge_into_base(self):
        """推理前把 LoRA 合并回原 weight，零额外开销。"""
        self.base.weight.add_(self.lora_B @ self.lora_A * self.scaling)
        self.lora_A.zero_(); self.lora_B.zero_()

# === 用法：在已有模型上批量替换 nn.Linear → LoRALinear ===
def inject_lora(model: nn.Module, target_modules=("q_proj", "v_proj"),
                rank=8, alpha=16.0):
    for name, mod in model.named_modules():
        for child_name, child in list(mod.named_children()):
            if child_name in target_modules and isinstance(child, nn.Linear):
                setattr(mod, child_name, LoRALinear(child, rank=rank, alpha=alpha))
    return model
```

**关键点**：
1. **B 初始化为 0**：保证 step 0 时 LoRA 残差为 0，从原模型行为出发
2. `target_modules`：只在 attention 的 q/v 投影上加 LoRA 是经典策略（Hu et al. 2021）；想更激进可加 k/o/mlp
3. `merge_into_base()`：推理前一行合并，部署时零开销

### 3.4 实现方式 ③ ：直接用 peft 库（生产推荐）

```python
from peft import LoraConfig, get_peft_model
peft_cfg = LoraConfig(
    r=8, lora_alpha=16, lora_dropout=0.05,
    target_modules=["q_proj", "v_proj"],
    task_type="CAUSAL_LM",
)
model = get_peft_model(model, peft_cfg)
model.print_trainable_parameters()
# trainable params: 4,194,304 || all params: 7,000,000,000 || trainable%: 0.06
```

只读懂 §3.2 / §3.3 的实现原理后，再用 peft 心里才有底（peft 内部就是这套）。

---

<a id="4"></a>
## 4. Freeze Filter：用最少代码冻结一半模型

### 4.1 PyTorch 通用做法（最简洁）

抽自 `train_pytorch.py:467-485`：

```python
# 一行匹配冻结：把名字含某 pattern 的参数 requires_grad=False
def apply_freeze(model: nn.Module, frozen_patterns: list[str]) -> tuple[int, int]:
    frozen, trainable = 0, 0
    for name, p in model.named_parameters():
        if any(pat in name for pat in frozen_patterns):
            p.requires_grad = False; frozen += p.numel()
        else:
            p.requires_grad = True;  trainable += p.numel()
    return frozen, trainable

# 用法：冻结 PaliGemma backbone，只训 action expert + projection
apply_freeze(model, frozen_patterns=["paligemma_with_expert.paligemma"])

# Optimizer 只看到 trainable
optim = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], ...)
```

### 4.2 JAX/Flax NNX 做法（基于 PathRegex 过滤）

抽自 `pi0_config.py:79-108`：

```python
import flax.nnx as nnx
import openpi.shared.nnx_utils as nnx_utils

def get_freeze_filter(paligemma_variant: str, action_expert_variant: str):
    filters = []
    has_lora = False

    if "lora" in paligemma_variant:
        filters.append(nnx_utils.PathRegex(".*llm.*"))         # 冻结整个 LLM
        if "lora" not in action_expert_variant:
            filters.append(nnx.Not(nnx_utils.PathRegex(".*llm.*_1.*")))  # 但放过 action expert
        has_lora = True
    elif "lora" in action_expert_variant:
        filters.append(nnx_utils.PathRegex(".*llm.*_1.*"))
        has_lora = True

    if has_lora:
        # 永远不冻结 lora 自己的参数（A/B 矩阵）
        filters.append(nnx.Not(nnx_utils.PathRegex(".*lora.*")))

    return nnx.Nothing if not filters else nnx.All(*filters)
```

**重点抽象**：用 **regex 路径匹配** 统一描述 freeze 规则，比硬编码 `if "self.attn" in name` 灵活得多。`nnx.All(*filters)` 表达"满足所有条件才冻"，`nnx.Not(...)` 表达"放过 LoRA 参数"。

### 4.3 三种 finetune 模式的 freeze 配方

| 模式 | trainable | frozen | freeze_pattern | 显存节省 |
|------|-----------|--------|----------------|----------|
| **Full-finetune** | 全部 | 无 | `[]` | 0 |
| **Freeze backbone** | task head + adapter | backbone | `["backbone.", "encoder.embed."]` | 视 backbone 占比 |
| **LoRA** | 仅 LoRA A/B | 全部原权重 | `[".weight", ".bias"]`（除 lora_A/B 之外都冻）| 90%+ optimizer state |

> openpi PyTorch 路径用的是 **Freeze backbone**（不带 LoRA），节省 ~23GB optimizer state；JAX 路径才是真 LoRA（第二种）。

---

<a id="5"></a>
## 5. Checkpoint / Resume 通用模板

### 5.1 PyTorch 三件套：safetensors + optimizer.pt + metadata.pt

抽自 `train_pytorch.py:151-273`，关键设计：

```
ckpt_dir/<step>/
    ├── model.safetensors      # 模型权重（safetensors 格式：跨框架、零拷贝、防 pickle 漏洞）
    ├── optimizer.pt           # AdamW 的 m/v 状态
    ├── metadata.pt            # {step, config, timestamp, ...}
    └── assets/<asset_id>/...  # 数据归一化 stats（可选）
```

**原子保存技巧**：

```python
# 先写 tmp_<step>/，写完再原子 rename → <step>/
# 这样断电/中断不会留下半截 checkpoint
tmp = ckpt_root / f"tmp_{step}"
final = ckpt_root / f"{step}"
write_all_files_to(tmp)
if final.exists(): shutil.rmtree(final)
tmp.rename(final)        # POSIX rename 是原子的
```

**Resume 选最新**：

```python
steps = [int(d.name) for d in ckpt_dir.iterdir()
         if d.is_dir() and d.name.isdigit() and not d.name.startswith("tmp_")]
latest = max(steps)
```

### 5.2 LoRA-only checkpoint（极小，几 MB）

```python
# 只保存 LoRA 参数 → 原 7B 模型只需保存 ~10MB adapter
def save_lora_only(model, path):
    lora_state = {k: v for k, v in model.state_dict().items()
                  if "lora_A" in k or "lora_B" in k}
    safetensors.torch.save_file(lora_state, path)

def load_lora_only(model, path):
    lora_state = safetensors.torch.load_file(path)
    missing, unexpected = model.load_state_dict(lora_state, strict=False)
    assert not unexpected, f"unexpected keys: {unexpected}"
```

---

<a id="6"></a>
## 6. 显存优化清单（4090 24GB 实战经验）

排在最前面的最划算：

| 措施 | 代码位置（一行） | 节省 | 副作用 |
|------|----------------|------|--------|
| **bfloat16 模型** | `model.to(torch.bfloat16)` | 模型权重显存 -50% | A100/H100/4090 OK，老 GPU 无 bf16 用 fp16+grad scaler |
| **冻结 backbone** | `for p in m.backbone.parameters(): p.requires_grad=False` | optimizer state -90% | 适合 backbone 已学得很好的场景 |
| **LoRA** | §3.3 inject_lora | optimizer state -99% | rank 太小可能拟合不足 |
| **Gradient checkpointing** | `model.gradient_checkpointing_enable()` | activation -70% | 训练慢 ~30% |
| **DDP gradient bucket view** | `DDP(..., gradient_as_bucket_view=True)` | 通信内存 -X | 仅 DDP |
| **set_to_none=True** | `optim.zero_grad(set_to_none=True)` | grad buffer -50% | 兼容性好 |
| **手动 del + empty_cache** | `del batch; torch.cuda.empty_cache()` | 碎片整理 | 慢 |
| **PYTORCH_CUDA_ALLOC_CONF** | `expandable_segments:True` | 减少碎片 OOM | 8+ GPU 强烈建议 |

**π₀ 在 4090 上的具体账（来自 train_pytorch.py:463-466 注释）：**
- 全量 finetune：optimizer state ~27 GB → 4090 装不下
- 冻 PaliGemma：optimizer state ~4.6 GB → 4090 可训
- 加 LoRA：optimizer state <1 GB → 显存最宽松

---

<a id="7"></a>
## 7. 把这套搬到任何新网络的 Checklist

把这文档当模板，对一个全新网络做 finetune 只需要 5 步：

### Step 1：定义 `model_config` + 实例化模型
```python
@dataclasses.dataclass(frozen=True)
class MyModelConfig:
    hidden_dim: int = 768
    num_layers: int = 12

def build_model(c): return MyTransformer(c)
```

### Step 2：写一个 `loss_fn`
```python
def loss_fn(model, batch):
    out = model(batch["input"])
    return torch.nn.functional.mse_loss(out, batch["target"])
```

### Step 3：决定 finetune 模式
- 想 full-finetune → `freeze_filter = []`
- 想冻 backbone  → `freeze_filter = ["backbone."]`
- 想 LoRA       → `inject_lora(model, target_modules=["q_proj","v_proj"], rank=8)` + `freeze_filter` 中含所有非 lora 名字（或者 `for p in named_parameters: if "lora" not in name: p.requires_grad=False`）

### Step 4：组装 `TrainConfig`
```python
cfg = TrainConfig(
    name="my_exp", exp_name="run_001",
    model=MyModelConfig(),
    data=MyDataConfig(...),
    optimizer=AdamWConfig(weight_decay=0.01),
    lr_schedule=CosineDecayConfig(peak_lr=1e-4, warmup_steps=500, decay_steps=10_000),
    batch_size=64, num_train_steps=10_000,
)
```

### Step 5：调用通用 trainer
```python
model = build_model(cfg.model)
if mode == "lora": inject_lora(model, ...)
elif mode == "freeze_backbone": apply_freeze(model, ["backbone."])

train_loop(model, my_dataloader, cfg,
           pretrained_path="my_pretrained/",
           loss_fn=loss_fn)
```

完。其余 DDP / checkpoint / wandb / lr-schedule / clip-grad 都已写在 §2 的 `train_loop` 里，**与具体网络完全解耦**。

---

## 附录 A：本文档对应的 openpi 源码索引

| 蒸馏出的概念 | 在 openpi 中的位置 |
|-------------|------------------|
| TrainConfig | `src/openpi/training/config.py:466+`（基类）, `:650-740`（LIBERO 实例）|
| AdamW + clip | `src/openpi/training/optimizer.py:65-85` |
| Cosine warmup | `src/openpi/training/optimizer.py:15-31` |
| LoRA Einsum | `src/openpi/models/lora.py:33-85` |
| LoRA FeedForward | `src/openpi/models/lora.py:88-148` |
| Freeze filter (JAX) | `src/openpi/models/pi0_config.py:79-108` |
| Freeze filter (PyTorch) | `scripts/train_pytorch.py:467-485` |
| 训练循环 (JAX) | `scripts/train.py:137-191` (`train_step`) |
| 训练循环 (PyTorch) | `scripts/train_pytorch.py:545-648` |
| Checkpoint save/load | `scripts/train_pytorch.py:151-273` |
| DDP setup | `scripts/train_pytorch.py:94-122` |
| FSDP sharding | `src/openpi/training/sharding.py:48-102` |
| Weight loader | `src/openpi/training/weight_loaders.py` |

需要回看任意条目时直接打开对应文件 + 行号即可。
