"""serve-policy: the Dockerfile snippet and the listing that step 1 saves."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[1] / "skills"
SERVE = SKILLS / "serve-policy"
CHECK_RENDERED = SKILLS / "dockerize-repo/scripts/check_rendered.py"
ANCHOR = "# <<<EXTENSION_INSERT_ABOVE>>>"


@pytest.mark.parametrize("install", ["wheel", "commit"])
def test_check_rendered_has_no_finding_on_the_snippet(tmp_path, install):
    snippet = (SERVE / "assets/Dockerfile.serve.snippet").read_text()
    if install == "commit":
        snippet = re.sub(r"^#     ", "", snippet, flags=re.MULTILINE)
    assert snippet.count("\nRUN uv pip install ") == {"wheel": 1, "commit": 2}[install]
    dockerfile = (SKILLS / "dockerize-repo/assets/Dockerfile.template").read_text()
    assert dockerfile.count(ANCHOR) == 1
    (tmp_path / "docker").mkdir()
    (tmp_path / "docker/Dockerfile").write_text(dockerfile.replace(ANCHOR, snippet + ANCHOR))
    out = subprocess.run([sys.executable, CHECK_RENDERED, tmp_path],
                         capture_output=True, text=True).stdout
    found = re.findall(r"^\[(\w+) *\] +docker/Dockerfile: .*", out, re.MULTILINE)
    assert found and set(found) == {"ok"}, out


def _listing(repo: Path) -> list[str]:
    """What step 1's command, as the skill spells it, saves for `repo`."""
    block = re.search(r"```bash\n(find <repo>.*?)```", (SERVE / "SKILL.md").read_text(), re.DOTALL)
    command = block.group(1).replace("<repo>", shlex.quote(str(repo)))
    subprocess.run(["bash", "-c", command], check=True)
    return (repo / ".nautilus/serve-base.txt").read_text().splitlines()


def test_the_step_1_listing_shows_every_change_and_nothing_else(tmp_path):
    real = tmp_path / "real"
    for name in ("model.py", "kept.py", "gone.py", "a/deep.py", ".git/HEAD", ".nautilus/probe.json"):
        (real / name).parent.mkdir(parents=True, exist_ok=True)
        (real / name).write_text("one")
    (real / "link").symlink_to("model.py")
    repo = tmp_path / "repo"
    repo.symlink_to(real)  # a checkout reached through a symlink is listed too

    def changed(before: list[str], after: list[str]) -> set[str]:
        names = {line.split(" ")[0] for line in set(before) ^ set(after)}
        return names - {".nautilus/serve-base.txt"}

    before = _listing(repo)
    assert {line.split(" ")[0] for line in before} >= {"model.py", "a/deep.py", "link"}
    (real / "__pycache__").mkdir()
    (real / "__pycache__/model.pyc").write_text("x")
    (real / ".git/HEAD").write_text("two")
    assert changed(before, _listing(repo)) == set()

    stat = (real / "model.py").stat()
    (real / "model.py").write_text("two")  # same size, and its old times put back
    os.utime(real / "model.py", ns=(stat.st_atime_ns, stat.st_mtime_ns))
    (real / "gone.py").unlink()
    (real / "a/new.py").write_text("one")
    (real / "link").unlink()
    (real / "link").symlink_to("kept.py")
    assert changed(before, _listing(repo)) == {"model.py", "gone.py", "a/new.py", "link"}
