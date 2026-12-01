"""package-benchmark/scripts/check_source_pin.py: match, absent, differ, and hands off the tree."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from cli_helpers import FakeBin, run_cli

SCRIPT = "skills/package-benchmark/scripts/check_source_pin.py"
REMOTE = "https://github.com/Org/Repo"
OTHER_SHA = "0" * 40


@pytest.fixture
def fake(tmp_path):
    """The real git, with every call recorded."""
    fake = FakeBin(tmp_path)
    fake.add("git", f"exec '{shutil.which('git')}' \"$@\"")
    return fake


@pytest.fixture
def make_repo(tmp_path, fake):
    def _make(name: str = "bench", remote: str | None = REMOTE) -> tuple[Path, str]:
        repo = tmp_path / name
        repo.mkdir()
        (repo / "task.bddl").write_text("(define)\n")

        def git(*args):
            return subprocess.run(
                [shutil.which("git"), "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                check=True, capture_output=True, text=True, env=fake.env()).stdout.strip()
        git("init", "-q")
        git("add", ".")
        git("commit", "-q", "-m", "init")
        if remote:
            git("remote", "add", "origin", remote)
        return repo, git("rev-parse", "HEAD")
    return _make


@pytest.fixture
def check(fake):
    """Run the check; return (exit code, outcome word on stdout, which is what a caller saves).
    Fails if the tree or a remote was touched."""
    def _check(repo: Path, *flags, env=None) -> tuple[int, str]:
        before = snapshot(repo)
        proc = run_cli(SCRIPT, "--repo", repo, *flags, env=env or fake.env())
        assert snapshot(repo) == before
        for call in fake.calls():
            assert not {"clone", "fetch", "pull", "checkout", "reset", "clean"} & set(call.split())
        outcome = proc.stdout.partition("pin: ")[2].partition(" ")[0]
        if outcome != "match":
            assert "match" not in proc.stdout
        return proc.returncode, outcome
    return _check


def snapshot(root: Path) -> dict[str, bytes | None]:
    return {str(p.relative_to(root)): p.read_bytes() if p.is_file() else None
            for p in sorted(root.rglob("*"))}


# ------------------------------------------------------------------- match

@pytest.mark.parametrize("registered", [
    "https://github.com/Org/Repo",
    "https://github.com/org/repo/",
    "https://github.com/Org/Repo.git",
    "git@github.com:Org/Repo.git",
    "ssh://git@github.com/org/repo",
])
@pytest.mark.parametrize("width", [7, 40])
def test_match_ignores_remote_spelling_and_sha_length(make_repo, check, registered, width):
    repo, sha = make_repo()
    assert check(repo, "--expect-remote", registered, "--expect-commit", sha[:width]) == (0, "match")


def test_match_works_in_a_worktree_whose_git_is_a_file(make_repo, check, tmp_path, fake):
    repo, sha = make_repo()
    tree = tmp_path / "worktree"
    subprocess.run([shutil.which("git"), "-C", str(repo), "worktree", "add", "-q", "--detach", str(tree)],
                   check=True, capture_output=True, env=fake.env())
    assert (tree / ".git").is_file()
    assert check(tree, "--expect-remote", REMOTE, "--expect-commit", sha) == (0, "match")


@pytest.mark.parametrize("local", [
    pytest.param("https://user:token@github.com/Org/Repo.git", id="userinfo"),
    pytest.param("ssh://git@github.com:22/Org/Repo.git", id="ssh-port"),
    pytest.param("deploy@github.com:Org/Repo.git", id="scp-user"),
])
def test_match_compares_only_host_and_path(make_repo, check, local):
    repo, sha = make_repo(remote=local)
    assert check(repo, "--expect-remote", REMOTE, "--expect-commit", sha) == (0, "match")


# ------------------------------------------------------------------ absent

def test_absent_when_the_tree_has_no_git_dir(make_repo, check):
    repo, _ = make_repo()
    shutil.rmtree(repo / ".git")
    assert check(repo, "--expect-remote", REMOTE, "--expect-commit", OTHER_SHA) == (0, "absent")


def test_absent_even_inside_another_checkout(make_repo, check):
    """The enclosing repo's remote and HEAD say nothing about this tree."""
    outer, sha = make_repo()
    inner = outer / "third_party" / "bench"
    inner.mkdir(parents=True)
    assert check(inner, "--expect-remote", REMOTE, "--expect-commit", OTHER_SHA) == (0, "absent")
    assert check(inner, "--expect-remote", REMOTE, "--expect-commit", sha) == (0, "absent")


def test_absent_when_git_cannot_read_the_tree(make_repo, check, tmp_path):
    hollow = tmp_path / "hollow"
    (hollow / ".git").mkdir(parents=True)
    assert check(hollow, "--expect-remote", REMOTE, "--expect-commit", OTHER_SHA) == (0, "absent")

    repo, _ = make_repo()
    (tmp_path / "no-git").mkdir()
    without_git = FakeBin(tmp_path / "no-git").env(only=True)
    assert check(repo, "--expect-commit", OTHER_SHA, env=without_git) == (0, "absent")


def test_absent_when_git_is_unreadable_inside_another_checkout(make_repo, check):
    outer, sha = make_repo()
    inner = outer / "bench"
    (inner / ".git").mkdir(parents=True)
    assert check(inner, "--expect-remote", REMOTE, "--expect-commit", sha) == (0, "absent")


def test_the_pin_is_this_trees_even_when_git_dir_names_another(make_repo, check, fake):
    """Git hooks export GIT_DIR."""
    repo, _ = make_repo()
    other, other_sha = make_repo("other", remote="https://github.com/Org/Other")
    env = fake.env(GIT_DIR=str(other / ".git"))
    assert check(repo, "--expect-remote", "https://github.com/Org/Other",
                 "--expect-commit", other_sha, env=env) == (1, "differ")


# ------------------------------------------------------------------ differ

@pytest.mark.parametrize("flags", [
    ("--expect-remote", "https://github.com/Fork/Repo", "--expect-commit", "{sha}"),
    ("--expect-remote", "https://gitlab.com/Org/Repo", "--expect-commit", "{sha}"),
    ("--expect-remote", REMOTE, "--expect-commit", OTHER_SHA),
    ("--expect-remote", "https://github.com/Org/Other"),
    ("--expect-commit", OTHER_SHA[:7]),
    ("--expect-commit", "{sha6}"),
], ids=["fork", "host", "commit", "remote-only", "commit-only", "sha-too-short-to-identify"])
def test_differ_when_either_half_of_the_pin_disagrees(make_repo, check, flags):
    repo, sha = make_repo()
    flags = [f.format(sha=sha, sha6=sha[:6]) for f in flags]
    assert check(repo, *flags) == (1, "differ")


def test_differ_reports_both_values(make_repo, fake):
    repo, sha = make_repo()
    proc = run_cli(SCRIPT, "--repo", repo, "--expect-remote", "https://github.com/Fork/Repo",
                   "--expect-commit", OTHER_SHA, env=fake.env())
    for value in (REMOTE, "https://github.com/Fork/Repo", sha[:7], OTHER_SHA):
        assert value in proc.stdout


def test_differ_when_there_is_no_remote_to_compare(make_repo, check):
    repo, sha = make_repo(remote=None)
    assert check(repo, "--expect-remote", REMOTE, "--expect-commit", sha) == (1, "differ")


def test_differ_keeps_an_all_digit_owner_apart_from_a_port(make_repo, check):
    repo, sha = make_repo(remote="git@github.com:2222/Repo.git")
    assert check(repo, "--expect-remote", "https://github.com/Repo", "--expect-commit", sha) == (1, "differ")
    assert check(repo, "--expect-remote", "https://github.com/2222/Repo", "--expect-commit", sha) == (0, "match")


@pytest.mark.parametrize("flags", [
    ("--expect-remote", REMOTE), ("--expect-remote", "https://github.com/Fork/Repo"), (),
], ids=["match", "differ", "unchecked"])
def test_no_outcome_prints_the_remotes_credentials(make_repo, fake, flags):
    repo, _ = make_repo(remote="https://user:s3cret@github.com/Org/Repo.git")
    proc = run_cli(SCRIPT, "--repo", repo, *flags, env=fake.env())
    assert "github.com/Org/Repo" in proc.stdout + proc.stderr
    assert "s3cret" not in proc.stdout + proc.stderr


# ----------------------------------------------------------- nothing to compare

def test_without_expectations_it_prints_the_pin_and_claims_no_match(make_repo, fake):
    repo, sha = make_repo()
    proc = run_cli(SCRIPT, "--repo", repo, env=fake.env())
    assert proc.returncode == 0
    assert REMOTE in proc.stdout and sha in proc.stdout
    assert "match" not in proc.stdout


def test_a_repo_path_that_does_not_exist_is_an_error(tmp_path, fake):
    proc = run_cli(SCRIPT, "--repo", tmp_path / "nope", "--expect-remote", REMOTE, env=fake.env())
    assert proc.returncode == 1 and "pin: error" in proc.stdout
    assert not (tmp_path / "nope").exists()
