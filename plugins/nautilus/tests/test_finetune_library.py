"""train-policy/assets/finetune/: real training steps on a toy model, on CPU.

A framework's tests skip where it is not installed. To run them:

    uv run --no-project --index https://download.pytorch.org/whl/cpu --with torch \
        --with safetensors --with numpy --with pytest python -m pytest <this file>
    uv run --no-project --with 'jax[cpu]' --with flax --with optax \
        --with orbax-checkpoint --with pytest python -m pytest <this file>
"""

from __future__ import annotations

import dataclasses
import importlib
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest

FINETUNE = Path(__file__).resolve().parents[1] / "skills/train-policy/assets/finetune"


def _install(root: Path, framework: str, package: str) -> Path:
    """Copy the library as step B2 does, under the package name it is imported by."""
    shutil.copytree(FINETUNE / framework, root / package,
                    ignore=shutil.ignore_patterns("__pycache__"))
    return root


def _step_dirs(path: Path) -> list[str]:
    return sorted(p.name for p in path.iterdir())


def _run(argv: list[str], root: Path, **env: str) -> str:
    out = subprocess.run(
        argv, cwd=root, capture_output=True, text=True, timeout=180,
        env={**os.environ, "PYTHONPATH": str(root), "OMP_NUM_THREADS": "1", **env})
    assert out.returncode == 0, out.stdout + out.stderr
    return out.stdout


# ---------------------------------------------------------------- PyTorch


@pytest.fixture(scope="module")
def pt_root(tmp_path_factory):
    pytest.importorskip("torch", minversion="2.4")
    pytest.importorskip("safetensors")
    root = _install(tmp_path_factory.mktemp("pt"), "pytorch", "train_lib")
    sys.path.insert(0, str(root))
    yield root
    sys.path.remove(str(root))


@pytest.fixture
def pt(pt_root, tmp_path):
    """The library's modules, plus a toy model, its data and a config."""
    import torch

    class Net(torch.nn.Module):
        def __init__(self, seed=0):
            torch.manual_seed(seed)
            super().__init__()
            self.backbone = torch.nn.Linear(4, 8)
            self.q_proj = torch.nn.Linear(8, 8)
            self.head = torch.nn.Linear(8, 2)

        def forward(self, x):
            return self.head(torch.relu(self.q_proj(torch.relu(self.backbone(x)))))

    lib = {n: importlib.import_module(f"train_lib.{n}")
           for n in ("checkpoint", "config", "distributed", "lora", "optim", "train")}
    gen = torch.Generator().manual_seed(0)
    data = [(torch.randn(8, 4, generator=gen), torch.randn(8, 2, generator=gen))
            for _ in range(2)]
    cfg = lib["config"].TrainCfg(
        exp_name="run", out_dir=tmp_path, num_train_steps=4, save_interval=2,
        log_interval=1, precision="fp32", wandb_enabled=False,
        lr_schedule=lib["config"].LRCfg(warmup_steps=2, peak_lr=1e-2, decay_steps=10))
    return types.SimpleNamespace(
        **lib, Net=Net, data=data, cfg=cfg,
        loss_fn=lambda model, batch: ((model(batch[0]) - batch[1]) ** 2).mean())


@pytest.mark.parametrize("mode, trainable", [
    ("full", {"backbone.weight", "backbone.bias", "q_proj.weight", "q_proj.bias",
              "head.weight", "head.bias"}),
    ("freeze_backbone", {"q_proj.weight", "q_proj.bias", "head.weight", "head.bias"}),
    ("lora", {"q_proj.lora_A", "q_proj.lora_B"}),
])
def test_pytorch_trains_exactly_its_parameters_saves_and_resumes(
        pt, tmp_path, monkeypatch, mode, trainable):
    import safetensors.torch
    import torch

    pretrained = pt.Net(seed=7)
    safetensors.torch.save_model(pretrained, tmp_path / "model.safetensors")
    optimizers = []
    build = pt.train.build_optimizer
    monkeypatch.setattr(pt.train, "build_optimizer",
                        lambda *a: optimizers.append(build(*a)) or optimizers[-1])
    cfg = dataclasses.replace(pt.cfg, finetune_mode=mode, freeze_patterns=("backbone",),
                              pretrained_path=str(tmp_path))

    def run(**kw):
        model = pt.Net()
        pt.train.train(lambda: model, pt.data, dataclasses.replace(cfg, **kw), pt.loss_fn)
        return model

    model = run()
    assert _step_dirs(tmp_path / "run") == ["2", "4"]
    resumed = run(resume=True, num_train_steps=6)
    straight = run(exp_name="straight", num_train_steps=6)

    names = {id(p): n for n, p in model.named_parameters()}
    held = {names[id(p)] for group in optimizers[0].param_groups for p in group["params"]}
    assert held == trainable == {names[id(p)] for p in optimizers[0].state}

    start = {n.replace("q_proj.", "q_proj.base.") if mode == "lora" else n: p
             for n, p in pretrained.named_parameters()}
    for name, value in model.named_parameters():
        if name in start:
            assert torch.equal(value, start[name]) == (name not in trainable), name
    for name, value in straight.state_dict().items():
        assert torch.equal(value, resumed.state_dict()[name]), name


def test_pytorch_logs_the_learning_rate_it_used(pt, capsys):
    schedule = pt.config.LRCfg()
    pt.train.train(pt.Net, pt.data, dataclasses.replace(pt.cfg, lr_schedule=schedule),
                   pt.loss_fn)
    step0 = next(line for line in capsys.readouterr().out.splitlines()
                 if line.startswith("step=0 "))
    logged = float(dict(f.split("=") for f in step0.split())["lr"])
    assert logged == pytest.approx(schedule.peak_lr / (schedule.warmup_steps + 1), rel=1e-3)


def test_the_seed_fixes_the_initial_weights(pt):
    """Two runs with one seed start from the same weights, whatever the caller drew before."""
    import torch

    starts = []

    def build():
        net = torch.nn.Linear(4, 2)
        starts.append({k: v.clone() for k, v in net.state_dict().items()})
        return net

    for drawn in (1, 2):
        torch.manual_seed(drawn)
        pt.train.train(build, pt.data, dataclasses.replace(pt.cfg, exp_name=f"run{drawn}"),
                       pt.loss_fn)
    assert len(starts) == 2
    assert all(torch.equal(starts[0][k], starts[1][k]) for k in starts[0])


def test_lora_parameters_are_created_on_the_base_layers_device(pt):
    import torch

    layer = pt.lora.LoRALinear(torch.nn.Linear(4, 4, device="meta"))
    assert layer.lora_A.device.type == layer.lora_B.device.type == "meta"


def test_one_process_fsdp2_keeps_the_configured_precision(pt, monkeypatch):
    """Nothing is wrapped there, so autocast is all that can apply `precision`."""
    asked = []
    make = pt.train.make_amp_context
    monkeypatch.setattr(pt.train, "make_amp_context", lambda p: asked.append(p) or make("fp32"))
    pt.train.train(pt.Net, pt.data,
                   dataclasses.replace(pt.cfg, distributed="fsdp2", precision="bf16"),
                   pt.loss_fn)
    assert asked == ["bf16"]


def test_a_killed_dcp_save_is_not_resumed_from(pt, tmp_path, monkeypatch):
    import torch
    import torch.distributed.checkpoint as dcp

    cfg = dataclasses.replace(pt.cfg, distributed="fsdp2", num_train_steps=2)
    pt.train.train(pt.Net, pt.data, cfg, pt.loss_fn)

    def killed(state, *, checkpoint_id):
        Path(checkpoint_id).mkdir()
        (Path(checkpoint_id) / "__0_0.distcp").write_bytes(b"partial")
        raise KeyboardInterrupt

    model = pt.Net(seed=1)
    optim = torch.optim.AdamW(model.parameters())
    with monkeypatch.context() as patch:
        patch.setattr(dcp, "save", killed)
        with pytest.raises(KeyboardInterrupt):
            pt.checkpoint.save_ckpt_dcp(tmp_path / "run", 4, model, optim)
    assert pt.checkpoint.load_ckpt_dcp(tmp_path / "run", model, optim) == 2

    pt.checkpoint.save_ckpt_dcp(tmp_path / "run", 4, model, optim)
    assert _step_dirs(tmp_path / "run") == ["2", "4"]
    assert pt.checkpoint.load_ckpt_dcp(tmp_path / "run", model, optim) == 4


def test_fsdp2_finds_fully_shard_where_torch_2_4_keeps_it(pt, monkeypatch):
    import torch
    import torch.distributed.fsdp as public

    wrapped = []
    monkeypatch.delattr(public, "fully_shard", raising=False)
    monkeypatch.setitem(sys.modules, "torch.distributed._composable.fsdp",
                        types.SimpleNamespace(
                            fully_shard=lambda module, **kw: wrapped.append(module),
                            MixedPrecisionPolicy=dict))
    model = torch.nn.Linear(2, 2)
    pt.distributed.wrap_fsdp2(model)
    assert wrapped == [model]


DISTRIBUTED_SCRIPT = """
import dataclasses, pathlib, sys
import torch
from torch.distributed.tensor import DTensor
from train_lib import train as lib
from train_lib.config import LRCfg, TrainCfg

strategy, layout, out, resume = sys.argv[1:]

class Block(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.q_proj = torch.nn.Linear(8, 8)
    def forward(self, x):
        return x + torch.relu(self.q_proj(x))

class Stage(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.blocks = torch.nn.ModuleList([Block(), Block()])
    def forward(self, x):
        for block in self.blocks:
            x = block(x)
        return x

class Net(torch.nn.Module):
    def __init__(self):
        super().__init__()
        blocks = [Block(), Block()]
        self.stages = torch.nn.ModuleList(
            {"flat": blocks, "nested": [Stage()], "list": [torch.nn.ModuleList(blocks)]}[layout])
        self.head = torch.nn.Linear(8, 2)
    def forward(self, x):
        for stage in self.stages:
            for block in stage if layout == "list" else [stage]:
                x = block(x)
        return self.head(x)

def loss_fn(model, batch):
    if strategy == "fsdp2":
        for p in model.parameters():
            assert isinstance(p, DTensor) and p.to_local().numel() * 2 == p.numel()
    out = model(batch[0])
    assert out.dtype == torch.float32
    return ((out - batch[1]) ** 2).mean()

torch.manual_seed(0)
data = [(torch.randn(8, 8), torch.randn(8, 2)) for _ in range(2)]
cfg = TrainCfg(exp_name="run", out_dir=pathlib.Path(out), num_train_steps=4, save_interval=2,
               log_interval=1, precision="fp32", distributed=strategy, wandb_enabled=False,
               lr_schedule=LRCfg(warmup_steps=2, peak_lr=1e-2, decay_steps=10))
if resume == "resume":
    cfg = dataclasses.replace(cfg, resume=True, num_train_steps=6)
lib.train(Net, data, cfg, loss_fn)
"""


def _torchrun(root: Path, *argv: str) -> list[str]:
    out = _run([sys.executable, "-m", "torch.distributed.run", "--standalone",
                "--nproc_per_node=2", *argv], root, CUDA_VISIBLE_DEVICES="")
    return [line for line in out.splitlines() if line.startswith("step=")]


@pytest.mark.parametrize("layout", ["flat", "nested", "list"])
def test_fsdp2_shards_every_layer_list_and_matches_ddp_in_fp32(pt_root, tmp_path, layout):
    pytest.importorskip("torch", minversion="2.9", reason="FSDP2 over gloo")
    script = tmp_path / "distributed_run.py"
    script.write_text(DISTRIBUTED_SCRIPT)
    logs = {}
    for strategy in ("ddp", "fsdp2"):
        out = tmp_path / strategy
        logs[strategy] = [
            line for resume in ("fresh", "resume")
            for line in _torchrun(pt_root, str(script), strategy, layout, str(out), resume)]
        assert _step_dirs(out / "run") == ["2", "4", "6"]
    assert len(logs["ddp"]) == 6
    assert logs["fsdp2"] == logs["ddp"]


def test_the_pytorch_demo_gives_each_rank_its_own_samples(pt_root, tmp_path):
    (tmp_path / "torchvision.py").write_text("models = None\n")
    script = tmp_path / "demo_run.py"
    script.write_text(
        "import runpy, sys, torch\n"
        f"sys.path.insert(0, {str(tmp_path)!r})\n"
        "import torchvision, train_lib.train as lib\n"
        "class models:\n"
        "    class ResNet18_Weights: DEFAULT = None\n"
        "    def resnet18(weights):\n"
        "        net = torch.nn.Module(); net.fc = torch.nn.Linear(2, 2); return net\n"
        "torchvision.models = models\n"
        "lib.train = lambda model, loader, cfg, loss_fn: print(\n"
        "    f'step={loader.sampler.rank}/{loader.sampler.num_replicas}\\n', end='')\n"
        "runpy.run_module('train_lib.demo_resnet18', run_name='__main__')\n")
    assert sorted(_torchrun(pt_root, str(script))) == ["step=0/2", "step=1/2"]


# ------------------------------------------------------------ JAX/Flax NNX


@pytest.fixture(scope="module")
def jx_root(tmp_path_factory):
    for module in ("jax", "flax.nnx", "optax", "orbax.checkpoint"):
        pytest.importorskip(module)
    root = _install(tmp_path_factory.mktemp("jx"), "jax", "train_lib_jax")
    sys.path.insert(0, str(root))
    yield root
    sys.path.remove(str(root))


@pytest.fixture
def jx(jx_root, tmp_path, monkeypatch):
    """The library's modules, plus a toy model factory, its data and a config.
    `out_dir` stays at its relative default, so runs land in `tmp_path`."""
    import jax
    import jax.numpy as jnp
    import numpy as np
    from flax import nnx

    monkeypatch.chdir(tmp_path)
    lib = {n: importlib.import_module(f"train_lib_jax.{n}_jax")
           for n in ("checkpoint", "config", "lora", "sharding", "train")}
    pretrained = np.random.default_rng(1).normal(size=(4, 8)).astype("f4")

    def factory(lora=None):
        class Net(nnx.Module):
            def __init__(self, *, rngs):
                self.backbone = lib["lora"].LoRAEinsum((4, 8), lora=lora, rngs=rngs)
                self.backbone.w = nnx.Param(jnp.asarray(pretrained))
                self.head = lib["lora"].LoRAEinsum((8, 2), lora=lora, rngs=rngs)
                self.dropout = nnx.Dropout(0.1, rngs=rngs)

            def __call__(self, x):
                x = nnx.relu(self.backbone("BD,DH->BH", x))
                return self.head("BH,HC->BC", self.dropout(x))

        return lambda rngs: Net(rngs=rngs)

    def batches(skip=0):
        rng = np.random.default_rng(0)
        for i in range(100):
            batch = {"x": rng.normal(size=(8, 4)).astype("f4"),
                     "y": rng.normal(size=(8, 2)).astype("f4")}
            if i >= skip:
                yield batch

    def loss_fn(model, rng, batch):
        noise = jax.random.normal(rng, batch["x"].shape)
        return jnp.mean((model(batch["x"] + noise) - batch["y"]) ** 2)

    cfg = lib["config"].JaxTrainCfg(
        exp_name="run", num_train_steps=5, save_interval=2, log_interval=1,
        wandb_enabled=False,
        lr_schedule=lib["config"].JaxLRCfg(warmup_steps=2, peak_lr=1e-2, decay_steps=10))
    return types.SimpleNamespace(
        **lib, factory=factory, batches=batches, cfg=cfg, pretrained=pretrained,
        loss_fn=loss_fn)


def _leaves(tree) -> dict[str, object]:
    import jax
    import numpy as np

    raw = lambda x: jax.random.key_data(x) if jax.numpy.issubdtype(
        x.dtype, jax.dtypes.prng_key) else x
    return {jax.tree_util.keystr(path): np.asarray(raw(leaf))
            for path, leaf in jax.tree_util.tree_flatten_with_path(tree)[0]}


@pytest.mark.parametrize("mode, trainable", [
    ("full", {"backbone.w", "head.w"}),
    ("freeze", {"head.w"}),
    ("lora", {"backbone.lora_a", "backbone.lora_b", "head.lora_a", "head.lora_b"}),
])
def test_jax_trains_exactly_its_parameters_saves_and_resumes(
        jx, tmp_path, monkeypatch, mode, trainable):
    import numpy as np

    saved = {}
    save = jx.train.save_state
    monkeypatch.setattr(jx.train, "save_state", lambda mgr, step, params, opt: (
        saved.update({step: (_leaves(params), _leaves(opt))}), save(mgr, step, params, opt)))
    cfg = dataclasses.replace(jx.cfg, finetune_mode="lora" if mode == "lora" else "full",
                              freeze_regex="backbone" if mode == "freeze" else "")
    model = jx.factory(jx.lora.LoRAConfig(rank=2) if mode == "lora" else None)

    def run(skip=0, **kw):
        saved.clear()
        jx.train.train(model, jx.batches(skip), dataclasses.replace(cfg, **kw), jx.loss_fn)
        return dict(saved)

    first = run()
    assert list(first) == [2, 4, 5]
    assert _step_dirs(tmp_path / "checkpoints" / "run") == ["2", "4", "5"]
    resumed = run(skip=5, resume=True, num_train_steps=7)
    straight = run(exp_name="straight", num_train_steps=7)

    def holds(key: str, name: str) -> bool:
        return all(f"['{part}']" in key for part in name.split("."))

    params, opt_state = first[2]
    for name in ("backbone.w", "head.w", "backbone.lora_a", "backbone.lora_b",
                 "head.lora_a", "head.lora_b"):
        present = [k for k in params if holds(k, name)]
        assert bool(present) == (mode == "lora" or name.endswith(".w"))
        moments = [k for k in opt_state if holds(k, name)]
        assert len(moments) == (2 if name in trainable else 0), name
        if present:
            changed = not np.array_equal(params[present[0]], first[5][0][present[0]])
            assert changed == (name in trainable), name
    if "backbone.w" not in trainable:
        key = next(k for k in params if holds(k, "backbone.w"))
        np.testing.assert_array_equal(params[key], jx.pretrained)

    for after, reference in zip(resumed[7], straight[7]):
        assert after.keys() == reference.keys()
        for key, value in reference.items():
            np.testing.assert_array_equal(after[key], value, err_msg=key)


def test_jax_default_config_leaves_a_checkpoint_after_a_short_run(jx, tmp_path):
    cfg = jx.config.JaxTrainCfg(exp_name="smoke", num_train_steps=3, wandb_enabled=False)
    jx.train.train(jx.factory(), jx.batches(), cfg, jx.loss_fn)
    assert _step_dirs(tmp_path / "checkpoints" / "smoke") == ["3"]


def test_jax_mesh_needs_nothing_newer_than_the_documented_floor(jx, monkeypatch):
    import jax

    monkeypatch.delattr(jax, "make_mesh", raising=False)   # absent before jax 0.4.35
    assert jx.sharding.make_mesh(1).shape == {"batch": jax.device_count(), "fsdp": 1}


def test_jax_checkpoints_hand_orbax_no_typed_prng_keys(jx):
    """orbax releases within the documented floor cannot write them."""
    import jax

    handed = []
    manager = types.SimpleNamespace(save=lambda step, args: handed.append(args["state"].item))
    jx.checkpoint.save_state(manager, 1, {"dropout": jax.random.key(0)}, {})
    assert [leaf.dtype for leaf in jax.tree.leaves(handed)] == [jax.numpy.uint32]


@pytest.mark.parametrize("eqn, weight, x", [
    ("BD,DH->BH", (4, 6), (2, 4)),
    ("BTD,HDK->BTHK", (2, 4, 6), (3, 5, 4)),
    ("BTHK,HKD->BTD", (2, 4, 6), (3, 5, 2, 4)),    # a leading weight axis is summed over
    ("BD,HD->BH", (6, 4), (2, 4)),                 # (out, in) weight
    ("BD, DH -> BH", (4, 6), (2, 4)),
])
def test_lora_einsum_is_the_einsum_with_the_low_rank_update(jx, eqn, weight, x):
    import jax
    import jax.numpy as jnp
    import numpy as np
    from flax import nnx

    layer = jx.lora.LoRAEinsum(weight, jx.lora.LoRAConfig(rank=2, alpha=8.0), rngs=nnx.Rngs(0))
    layer.lora_b.value = jax.random.normal(jax.random.key(1), layer.lora_b.value.shape)
    x = jax.random.normal(jax.random.key(2), x)
    update = 4.0 * (layer.lora_a.value @ layer.lora_b.value)
    np.testing.assert_allclose(layer(eqn, x), jnp.einsum(eqn, x, layer.w.value + update),
                               rtol=1e-4, atol=1e-5)


SHARDING_SCRIPT = """
import sys
import jax, numpy as np
from flax import nnx
from train_lib_jax import train_jax as lib
from train_lib_jax.config_jax import JaxTrainCfg

fsdp, steps, resume = sys.argv[1:]

class Net(nnx.Module):
    def __init__(self, *, rngs):
        self.layer = nnx.Linear(1024, 1024, rngs=rngs)    # a 4 MB kernel
    def __call__(self, x):
        return self.layer(x)

def batches():
    while True:
        yield {"x": np.ones((4, 1024), "f4")}

save = lib.save_state
def spy(mgr, step, params, opt_state):
    shapes = [leaf.addressable_shards[0].data.shape
              for leaf in jax.tree.leaves((params, opt_state)) if leaf.shape == (1024, 1024)]
    print(step, sorted(map(sorted, shapes)))
    save(mgr, step, params, opt_state)
lib.save_state = spy

cfg = JaxTrainCfg(exp_name="run", num_train_steps=int(steps), fsdp_devices=int(fsdp),
                  wandb_enabled=False, resume=resume == "resume")
lib.train(lambda rngs: Net(rngs=rngs), batches(), cfg,
          lambda model, rng, batch: (model(batch["x"]) ** 2).mean())
"""


def test_jax_shards_parameters_and_moments_and_resumes_on_another_mesh(jx_root, tmp_path):
    script = tmp_path / "sharded_run.py"
    script.write_text(SHARDING_SCRIPT)
    half, full = [512, 1024], [1024, 1024]
    for devices, fsdp, steps, resume, shape in [
            (2, 2, 1, "fresh", half), (2, 2, 2, "resume", half),
            (1, 1, 3, "resume", full), (2, 2, 4, "resume", half)]:
        out = subprocess.run(
            [sys.executable, str(script), str(fsdp), str(steps), resume],
            cwd=tmp_path, capture_output=True, text=True, timeout=180,
            env={**os.environ, "PYTHONPATH": str(jx_root), "JAX_PLATFORMS": "cpu",
                 "XLA_FLAGS": f"--xla_force_host_platform_device_count={devices}"})
        assert out.returncode == 0, out.stderr
        assert out.stdout.splitlines()[-1] == f"{steps} {[shape] * 3}"
