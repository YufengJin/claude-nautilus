"""RL trainer templates from package-benchmark, rendered and run for real."""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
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


# The dispatcher must find the repo's own entrypoint wherever the repo is mounted.
def test_dispatcher_resolves_entry_from_repo_root(tmp_path):
    repo = tmp_path / "somewhere" / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "examples" / "ppo").mkdir(parents=True)
    (repo / "examples" / "ppo" / "experiment.py").write_text(
        "import os, sys; print('ENTRY', os.getcwd(), sys.argv[1:])\n")
    (repo / "scripts" / "train_rl_policy.py").write_text(_render(
        RL / "train_rl_policy.py.dispatcher.template",
        PROJECT_NAME="demo", RL_ALGO_ENTRYPOINT_MAP_PYDICT='{"ppo": "examples/ppo/experiment.py"}'))
    r = _run(repo, "--algo", "ppo", "experiment.total_timesteps=5", cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    assert f"ENTRY {repo} ['experiment.total_timesteps=5']" in r.stdout


SB3_STUB = '''
class _Algo:
    def __init__(self, env=None, verbose=0, **kw):
        print("ALGO", type(self).__name__, sorted(kw))
        self.logger = None
    def learn(self, total_timesteps, callback=None):
        pass
    def save(self, path):
        open(path, "w").close()
PPO = type("PPO", (_Algo,), {}); SAC = type("SAC", (_Algo,), {}); TD3 = type("TD3", (_Algo,), {})
DDPG = type("DDPG", (_Algo,), {}); DQN = type("DQN", (_Algo,), {}); A2C = type("A2C", (_Algo,), {})
'''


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
    (stubs / "common" / "vec_env.py").write_text(
        "def DummyVecEnv(fns):\n    return [f() for f in fns]\nSubprocVecEnv = DummyVecEnv\n")
    (repo / "utils").mkdir()
    (repo / "utils" / "data_logger.py").write_text(textwrap.dedent('''
        class DataLogger:
            def __init__(self, **kw): pass
            def __getattr__(self, name): return lambda *a, **k: None
    '''))
    (repo / "scripts" / "conf").mkdir(parents=True)
    (repo / "scripts" / "train_rl_policy.py").write_text(_render(
        RL / "train_rl_policy_sb3.py.template",
        PROJECT_NAME="demo", SMOKE_ENV_BUILD="env = object()"))
    for algo in ("ppo", "sac", "td3"):
        (repo / "scripts" / "conf" / f"{algo}.yaml").write_text(
            _render(RL / "conf" / f"{algo}.yaml.template", SMOKE_ENV_ID="Demo-v0"))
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
    assert (tmp_path / "ckpt" / f"{algo}_5.zip").is_file()
