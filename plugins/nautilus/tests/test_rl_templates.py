"""RL trainer templates from package-benchmark, rendered and run for real."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import zipfile
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
RL = PLUGIN_ROOT / "skills" / "package-benchmark" / "assets" / "rl"


def _render(src: Path, **slots: str) -> str:
    text = src.read_text()
    for k, v in slots.items():
        text = text.replace("{{" + k + "}}", v)
    assert "{{" not in text, [l for l in text.splitlines() if "{{" in l]
    return text


def _run(repo: Path, *args: str, cwd: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(repo / "_stubs")}
    return subprocess.run([sys.executable, str(repo / "scripts" / "train_rl_policy.py"), *args],
                          cwd=cwd, env=env, capture_output=True, text=True, timeout=120)


@pytest.fixture
def dispatcher_repo(tmp_path):
    repo = tmp_path / "somewhere" / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "examples" / "ppo").mkdir(parents=True)
    (repo / "examples" / "ppo" / "experiment.py").write_text(
        "import os, sys; print('ENTRY', os.getcwd(), sys.argv[1:])\n")
    (repo / "scripts" / "train_rl_policy.py").write_text(_render(
        RL / "train_rl_policy.py.dispatcher.template",
        PROJECT_NAME="demo", RL_ALGO_ENTRYPOINT_MAP_PYDICT='{"ppo": "examples/ppo/experiment.py"}'))
    return repo


# The dispatcher must find the repo's own entrypoint wherever the repo is mounted.
def test_dispatcher_resolves_entry_from_repo_root(dispatcher_repo, tmp_path):
    r = _run(dispatcher_repo, "--algo", "ppo", "experiment.total_timesteps=5", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert f"ENTRY {dispatcher_repo} ['experiment.total_timesteps=5']" in r.stdout


def test_dispatcher_lists_algos_without_choosing_one(dispatcher_repo, tmp_path):
    r = _run(dispatcher_repo, "--list-algos", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["ppo", "->", "examples/ppo/experiment.py"]


def test_dispatcher_still_needs_an_algo_to_train(dispatcher_repo, tmp_path):
    r = _run(dispatcher_repo, "experiment.total_timesteps=5", cwd=tmp_path)
    assert r.returncode == 2
    assert "--algo" in r.stderr and "ENTRY" not in r.stdout


# Follows the real library: one iteration ends its rollout, dumps the logger, which
# clears it, and then trains. Episode statistics exist only behind a monitor wrapper.
# NO_UPDATE leaves the weights and the counter alone; STILL and DRIFT each fake one of them.
# The target network, which no optimizer updates, always moves.
SB3_STUB = '''
import json, os, types, torch
from .common.logger import Logger
from .common.vec_env import VecMonitor
class _Algo:
    num_timesteps = _n_updates = 0
    def __init__(self, env=None, verbose=0, **kw):
        print("ALGO", type(self).__name__, sorted(kw))
        self.env, self.logger = env, Logger(None, [])
        self.weight, self.target = torch.Param(0), torch.Param(0)
        named = [("critic.weight", self.weight), ("critic_target.weight", self.target)]
        self.policy = types.SimpleNamespace(named_parameters=lambda: named,
                                            parameters=lambda: [p for _, p in named])
    def set_logger(self, logger):
        self.logger = logger
    def learn(self, total_timesteps, callback=None):
        for i in (1, 2):
            self.num_timesteps = i * 100
            if callback is not None:
                callback.model, callback.num_timesteps = self, self.num_timesteps
                callback._on_rollout_end()
            if isinstance(self.env, VecMonitor):
                self.logger.record("rollout/ep_rew_mean", i * 1.5)
            self.logger.record("time/fps", i * 10)
            self.logger.record("train/skipped", float("nan"))
            self.logger.dump(step=self.num_timesteps)
            self.logger.record("train/loss", i * 0.25)
            fault = os.environ.get("FAULT", "")
            self._n_updates += fault not in ("NO_UPDATE", "DRIFT")
            self.weight.value += fault not in ("NO_UPDATE", "STILL")
            self.target.value += 1
    def save(self, path):
        if os.environ.get("FAULT") == "SAVE":
            raise OSError("disk full")
        with open(path, "w") as f:
            json.dump(self.train_config, f)
PPO = type("PPO", (_Algo,), {}); SAC = type("SAC", (_Algo,), {}); TD3 = type("TD3", (_Algo,), {})
DDPG = type("DDPG", (_Algo,), {}); DQN = type("DQN", (_Algo,), {}); A2C = type("A2C", (_Algo,), {})
'''

TORCH_STUB = '''
class Param:
    def __init__(self, value): self.value = value
    def detach(self): return self
    def clone(self): return Param(self.value)
def equal(a, b): return a.value == b.value
'''

SB3_LOGGER_STUB = '''
class KVWriter: pass
class HumanOutputFormat(KVWriter):
    def __init__(self, stream): pass
    def write(self, key_values, key_excluded, step=0): pass
class Logger:
    def __init__(self, folder, output_formats):
        self.output_formats, self.name_to_value = output_formats, {}
    def record(self, key, value):
        self.name_to_value[key] = value
    def dump(self, step=0):
        for f in self.output_formats:
            f.write(self.name_to_value, {}, step)
        self.name_to_value.clear()
'''


def _render_sb3(repo: Path, env_build: str) -> None:
    (repo / "utils").mkdir(parents=True)
    (repo / "utils" / "data_logger.py").write_text(textwrap.dedent('''
        class DataLogger:
            def __init__(self, **kw): pass
            def record(self, k, v, step): print("LOG", k, v, step)
            def record_dict(self, d, step): print("LOG", *sorted(d.items()), step)
            def log_text(self, k, msg, step): pass
            def close(self): print("LOGGER CLOSED")
    '''))
    (repo / "scripts" / "conf").mkdir(parents=True)
    (repo / "scripts" / "train_rl_policy.py").write_text(_render(
        RL / "train_rl_policy_sb3.py.template",
        PROJECT_NAME="demo", SMOKE_ENV_BUILD=env_build))
    for algo in ("ppo", "sac", "td3"):
        (repo / "scripts" / "conf" / f"{algo}.yaml").write_text(
            _render(RL / "conf" / f"{algo}.yaml.template", SMOKE_ENV_ID="Demo-v0"))


@pytest.fixture
def sb3_repo(tmp_path):
    """sb3-mode trainer rendered into a repo, with sb3 and the env stubbed out."""
    pytest.importorskip("hydra")
    repo = tmp_path / "repo"
    stubs = repo / "_stubs" / "stable_baselines3"
    (stubs / "common").mkdir(parents=True)
    (stubs / "__init__.py").write_text(SB3_STUB)
    (stubs / "common" / "__init__.py").write_text("")
    (stubs / "common" / "base_class.py").write_text("BaseAlgorithm = object\n")
    (stubs / "common" / "callbacks.py").write_text(
        "class BaseCallback:\n    def __init__(self, verbose=0):\n        pass\n")
    (stubs / "common" / "logger.py").write_text(SB3_LOGGER_STUB)
    (stubs / "common" / "utils.py").write_text(
        "def set_random_seed(seed):\n    print('GLOBAL SEED', seed)\n")
    (stubs / "common" / "vec_env.py").write_text(
        "def DummyVecEnv(fns):\n    return [f() for f in fns]\nSubprocVecEnv = DummyVecEnv\n"
        "class VecMonitor:\n    def __init__(self, venv):\n        self.venv = venv\n"
        "    def seed(self, seed):\n        print('VEC SEED', seed)\n")
    (repo / "_stubs" / "torch.py").write_text(TORCH_STUB)
    _render_sb3(repo, 'print("ENV", env_id, seed); env = object()')
    return repo


# `--algo` is the documented CLI (README, L3_RL smoke); Hydra alone rejects it.
@pytest.mark.parametrize("algo,cls", [("sac", "SAC"), ("td3", "TD3"), ("ppo", "PPO")])
@pytest.mark.parametrize("form", ["split", "equals"])
def test_sb3_algo_flag_selects_config(sb3_repo, tmp_path, algo, cls, form):
    flag = ["--algo", algo] if form == "split" else [f"--algo={algo}"]
    r = _run(sb3_repo, *flag, "total_timesteps=5", "n_envs=1",
             f"checkpoint_dir={tmp_path / 'ckpt'}", cwd=tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    assert f"ALGO {cls} " in r.stdout
    assert f"algo={algo} " in r.stdout
    assert f"[train] saved checkpoint to {tmp_path / 'ckpt' / f'{algo}_Demo-v0_5.zip'}" in r.stdout
    assert (tmp_path / "ckpt" / f"{algo}_Demo-v0_5.zip").is_file()


def test_sb3_trainer_logs_every_key_sb3_reports(sb3_repo, tmp_path):
    r = _run(sb3_repo, "--algo", "ppo", "total_timesteps=200", "n_envs=1",
             f"checkpoint_dir={tmp_path / 'ckpt'}", cwd=tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    logged = [l for l in r.stdout.splitlines() if l.startswith("LOG ")]
    for line in ("rollout/ep_rew_mean 1.5 100", "rollout/ep_rew_mean 3.0 200",
                 "time/fps 10.0 100", "train/loss 0.25 200", "train/loss 0.5 200"):
        assert f"LOG {line}" in logged
    assert logged[-1] == ("LOG ('final/rollout/ep_rew_mean', 3.0) ('final/time/fps', 20.0) "
                          "('final/train/loss', 0.5) 200")
    assert "train/skipped" not in "".join(logged)


def test_sb3_trainer_fails_when_the_checkpoint_was_not_saved(sb3_repo, tmp_path, monkeypatch):
    monkeypatch.setenv("FAULT", "SAVE")
    r = _run(sb3_repo, "--algo", "ppo", "total_timesteps=5", "n_envs=1",
             f"checkpoint_dir={tmp_path / 'ckpt'}", cwd=tmp_path)
    assert r.returncode != 0
    assert "disk full" in r.stderr
    assert "LOGGER CLOSED" in r.stdout


# A counter without moved weights, or the reverse, does not show an optimizer update either.
@pytest.mark.parametrize("fault", ["NO_UPDATE", "STILL", "DRIFT"])
@pytest.mark.parametrize("algo", ["ppo", "sac", "td3"])
def test_sb3_trainer_fails_when_nothing_was_learned(sb3_repo, tmp_path, monkeypatch, algo, fault):
    monkeypatch.setenv("FAULT", fault)
    r = _run(sb3_repo, "--algo", algo, "total_timesteps=5", "n_envs=1",
             f"checkpoint_dir={tmp_path / 'ckpt'}", cwd=tmp_path)
    assert r.returncode == 1, r.stdout + r.stderr[-2000:]
    assert "no optimizer update" in r.stderr


# The repo is the container's bind mount, so only a checkpoint inside it outlives the container.
@pytest.mark.parametrize("algo", ["ppo", "sac", "td3"])
def test_sb3_default_checkpoint_dir_is_inside_the_repo(sb3_repo, tmp_path, algo):
    r = _run(sb3_repo, "--algo", algo, "total_timesteps=5", "n_envs=1", cwd=tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    saved = sb3_repo / "checkpoints" / algo / f"{algo}_Demo-v0_5.zip"
    assert f"[train] saved checkpoint to {saved}" in r.stdout
    assert saved.is_file()


def test_sb3_trainer_builds_and_records_the_requested_task(sb3_repo, tmp_path):
    r = _run(sb3_repo, "--algo", "sac", "env_id=suite/Other-v1", "seed=7", "n_envs=3",
             "total_timesteps=5", f"checkpoint_dir={tmp_path / 'ckpt'}", cwd=tmp_path)
    assert r.returncode == 0, r.stderr[-2000:]
    out = r.stdout.splitlines()
    assert [l for l in out if l.startswith("ENV ")] == [
        f"ENV suite/Other-v1 {seed}" for seed in (7, 8, 9)]
    assert [l for l in out if l.startswith("GLOBAL SEED")] == [
        f"GLOBAL SEED {seed}" for seed in (7, 8, 9)]
    assert "VEC SEED 7" in out
    assert "'seed'" in next(l for l in out if l.startswith("ALGO "))
    saved = json.loads((tmp_path / "ckpt" / "sac_suite_Other-v1_5.zip").read_text())
    assert (saved["algo"], saved["env_id"], saved["seed"], saved["n_envs"]) == (
        "sac", "suite/Other-v1", 7, 3)


# The goal comes from numpy's process-wide stream, and the observation shows goal and task.
TOY_ENV = '''
import gymnasium as gym, numpy as np
TASKS = {"Demo-v0": 1.0, "Other-v1": 2.0}
class Toy(gym.Env):
    def __init__(self, task):
        self.task, self.gain = task, TASKS[task]
        self.observation_space = gym.spaces.Box(-9, 9, (3,), np.float32)
        self.action_space = gym.spaces.Box(-1, 1, (2,), np.float32)
    def _obs(self):
        return np.array([*self.goal, self.gain], np.float32)
    def reset(self, seed=None, options=None):
        self.t, self.goal = 0, np.random.uniform(-1, 1, 2)
        return self._obs(), {}
    def step(self, action):
        self.t += 1
        return self._obs(), -float(np.abs(action - self.goal).sum()), False, self.t >= 20, {}
'''

STREAMS = '''
import sys
sys.path.insert(0, "scripts")
import train_rl_policy as trainer
if __name__ == "__main__":
    env = trainer.build_vec_env("Other-v1", 0, 3)
    print(env.get_attr("task"), [len({tuple(o) for o in env.reset()}) for _ in range(3)])
    env.close()
'''


@pytest.fixture
def real_sb3_repo(tmp_path, monkeypatch):
    """The same trainer on the real library, on the CPU. Run it with, for example,
    `uv run --with stable-baselines3 python -m pytest plugins/nautilus/tests/test_rl_templates.py`."""
    pytest.importorskip("stable_baselines3")
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "")
    repo = tmp_path / "repo"
    _render_sb3(repo, "from toybench import Toy; env = Toy(env_id)")
    (repo / "toybench.py").write_text(TOY_ENV)
    return repo


@pytest.mark.parametrize("algo,args,updates", [
    ("sac", ["total_timesteps=300"], 0),
    ("td3", ["total_timesteps=300"], 0),
    ("sac", ["total_timesteps=300", "learning_starts=200"], 100),
    ("td3", ["total_timesteps=300", "learning_starts=200"], 100),
    ("ppo", ["total_timesteps=64", "n_envs=2", "n_steps=32", "n_epochs=2"], 2),
    ("ppo", ["total_timesteps=64", "n_envs=2", "n_steps=32", "learning_rate=0"], 10),
    ("sac", ["total_timesteps=300", "learning_starts=200", "learning_rate=0"], 100),
    ("td3", ["total_timesteps=300", "learning_starts=200", "learning_rate=0"], 100),
])
def test_real_sb3_trainer_passes_only_after_an_update(real_sb3_repo, tmp_path, algo, args, updates):
    r = _run(real_sb3_repo, "--algo", algo, "env_id=Other-v1", "seed=3", *args,
             f"checkpoint_dir={tmp_path / 'ckpt'}", cwd=tmp_path)
    learned = updates > 0 and "learning_rate=0" not in args
    assert r.returncode == (0 if learned else 1), r.stderr[-2000:]
    ckpt, = (tmp_path / "ckpt").glob(f"{algo}_Other-v1_*.zip")
    data = json.loads(zipfile.ZipFile(ckpt).read("data"))
    assert data["_n_updates"] == updates
    assert (data["train_config"]["algo"], data["train_config"]["env_id"], data["seed"]) == (
        algo, "Other-v1", 3)
    # It survives a load, so a loaded and re-saved model still says what it was trained on.
    import stable_baselines3
    model = getattr(stable_baselines3, algo.upper()).load(ckpt, device="cpu")
    assert model.train_config["env_id"] == "Other-v1"


def test_real_sb3_workers_build_the_task_and_draw_different_goals(real_sb3_repo):
    (real_sb3_repo / "streams.py").write_text(STREAMS)
    r = subprocess.run([sys.executable, "streams.py"], cwd=real_sb3_repo,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-2000:]
    assert r.stdout.split("\n")[0] == "['Other-v1', 'Other-v1', 'Other-v1'] [3, 3, 3]"


@pytest.fixture
def rl_eval(tmp_path):
    """Run a rendered run_eval.py whose checkpoint says it was trained on task `a`."""
    pytest.importorskip("numpy")
    (tmp_path / "scripts").mkdir()
    (tmp_path / ".nautilus").mkdir()
    (tmp_path / ".nautilus" / "benchmark-spec.json").write_text(
        '{"benchmark_name": "demo", "tasks": ["a", "b"]}')
    src = _render(RL / "run_eval.py.rl.template", SMOKE_ENV_ID="a", RL_DEFAULT_ALGO="ppo",
                  BENCHMARK_IMPORTS="", MAKE_ENV="", LOAD_POLICY="", TRAINED_TASKS="")
    for body in ('print("BUILT", task_id); return Env()',
                 "return lambda obs, deterministic: 0", 'return ["a"]'):
        assert 'raise NotImplementedError("")' in src
        src = src.replace('raise NotImplementedError("")', body, 1)
    src = src.replace("# REQUIRED 2/", textwrap.dedent('''
        class Env:
            resets = 0
            def reset(self, seed=None):
                self.resets += 1
                return 0, {}
            def step(self, action):
                return 0, 1.0, True, False, {"success": True} if self.resets == 1 else {}
        # REQUIRED 2/'''))
    script = tmp_path / "scripts" / "run_eval.py"
    script.write_text(src)
    return lambda *args: subprocess.run(
        [sys.executable, str(script), "--checkpoint", "ckpt.zip", "--episodes", "3",
         "--log-dir", str(tmp_path / "logs"), *args],
        capture_output=True, text=True, timeout=60)


def test_rl_eval_prints_the_episodes_the_rate_is_over(rl_eval):
    """An episode without a verdict is in neither the rate nor its count."""
    r = rl_eval("--task", "a")
    assert r.returncode == 0, r.stderr
    assert "task a: success_rate 1.000 over 1 episode(s)" in r.stdout
    assert "Total episodes: 3" in r.stdout


def test_rl_eval_records_what_the_checkpoint_was_trained_on(rl_eval, tmp_path):
    r = rl_eval("--task", "a")
    assert r.returncode == 0, r.stderr
    results, = (tmp_path / "logs").rglob("results.json")
    assert json.loads(results.read_text())["trained_tasks"] == ["a"]


# Every selector, and a run that mixes a trained task with an untrained one.
@pytest.mark.parametrize("select", [["--task", "b"], ["--task", "c"], ["--max-tasks", "2"],
                                    ["--task-suite", "b"]])
def test_rl_eval_refuses_a_task_the_checkpoint_was_not_trained_on(rl_eval, tmp_path, select):
    r = rl_eval(*select)
    assert r.returncode == 1, r.stdout
    assert "ckpt.zip was trained on ['a'], not on" in r.stderr
    assert "BUILT" not in r.stdout
    assert not (tmp_path / "logs").exists()
