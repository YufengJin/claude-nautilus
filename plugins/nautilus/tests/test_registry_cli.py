"""The registry's writers, reader and gate on a temp copy of it, then the other lib/ci gates.

`docker` is always a fake, so nothing is pulled, pushed or inspected for real.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess

import pytest
import yaml

from cli_helpers import PLUGIN_ROOT, FakeBin, run_cli

SUBMIT = "lib/registry/registry_submit.py"
VERIFY = "lib/registry/registry_verify.py"
READ = "mcp/nautilus/registry.py"
GATE = "lib/ci/validate_registry.py"

DIGEST = "sha256:" + "ab" * 32
IMAGE_SHA = "0123456789abcdef" * 4
REASON = "It's an RL suite: every task has its own observation width, so no single spec fits # all."

# Follows `demo` in the file, and has its own nested verified_at.
NEIGHBOUR = """
# A comment between entries.
- name: zz-neighbour
  status: unverified
  category: rl
  build:
    verified_at: '2020-01-01'
  github: https://github.com/example/zz
  branch: main
  commit: abc1234
  user_id: example
  spec: null
  spec_absent_reason: 'A neighbouring entry that exists only so a test can see it stay untouched.'
"""


class Registry:
    def __init__(self, tmp_path):
        self.root = tmp_path / "plugin"
        for part in ("mcp", "skills/package-benchmark"):
            shutil.copytree(PLUGIN_ROOT / part, self.root / part, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__"))
        self.yaml = self.root / "mcp/nautilus/data/benchmarks.yaml"
        self.fake = FakeBin(tmp_path)
        self.docker(14_842_341_888)

    def docker(self, size: int, repo_digests: str = f"octohub/demo@{DIGEST} ") -> None:
        """An image with this size and these RepoDigests; any docker command but
        `image inspect` fails."""
        self.fake.add("docker", f"""
[ "$1 $2" = "image inspect" ] || exit 97
case "$4" in *RepoDigests*) echo "{repo_digests}" ;; *) echo "sha256:{IMAGE_SHA} {size}" ;; esac""")

    def run(self, script, *args, **env_kw):
        return run_cli(script, *args, env=self.fake.env(CLAUDE_PLUGIN_ROOT=str(self.root), **env_kw))

    def submit(self, *extra, **override):
        fields = {"name": "demo", "user-id": "octo", "github": "https://github.com/octo/demo",
                  "branch": "main", "commit": "abc1234", "category": "rl", "docker-user": "octohub",
                  "image-digest": DIGEST, "spec-absent-reason": REASON, "notes": "it's: a # note"}
        fields.update({k.replace("_", "-"): v for k, v in override.items()})
        args = [a for k, v in fields.items() if v is not None for a in (f"--{k}", v)]
        return self.run(SUBMIT, *args, *extra)

    def verify(self, *extra, name="demo", **env_kw):
        return self.run(VERIFY, "--name", name, *extra, **env_kw)

    def entry(self, name="demo") -> dict:
        found = [e for e in yaml.safe_load(self.yaml.read_text())["benchmarks"] if e["name"] == name]
        assert len(found) == 1
        return found[0]

    def gate(self):
        return self.run(GATE, "--plugin-root", self.root, "--quiet")


@pytest.fixture
def registry(tmp_path):
    real = PLUGIN_ROOT / "mcp/nautilus/data/benchmarks.yaml"
    before = real.read_bytes()
    reg = Registry(tmp_path)
    yield reg
    assert real.read_bytes() == before, "a test wrote to the real registry"
    for call in reg.fake.calls():
        assert call.startswith("docker image inspect "), f"unexpected docker call: {call}"


# ------------------------------------------------------------------- submit

def test_submit_appends_one_unverified_entry_and_changes_nothing_else(registry):
    before = registry.yaml.read_text()
    proc = registry.submit("--submitted-at", "2026-01-02")
    assert proc.returncode == 0, proc.stderr
    after = registry.yaml.read_text()
    assert after.startswith(before)
    assert yaml.safe_load(after)["benchmarks"][:-1] == yaml.safe_load(before)["benchmarks"]
    assert registry.entry() == {
        "name": "demo", "status": "unverified", "category": "rl", "image": "octohub/demo:latest",
        "image_digest": DIGEST, "github": "https://github.com/octo/demo", "branch": "main",
        "commit": "abc1234", "user_id": "octo", "submitted_at": "2026-01-02",
        "spec": None, "spec_absent_reason": REASON, "notes": "it's: a # note",
    }
    gate = registry.gate()
    assert gate.returncode == 0, gate.stderr
    assert registry.fake.calls() == []


def test_submit_names_an_existing_spec_and_prefers_an_explicit_image(registry):
    spec_dir = registry.root / "mcp/nautilus/specs/benchmarks"
    source = next(p for p in sorted(spec_dir.glob("*.json")) if p.name != "_schema.json")
    (spec_dir / "demo.json").write_text(
        json.dumps({**json.loads(source.read_text()), "benchmark_name": "demo"}))
    proc = registry.submit(spec="demo", spec_absent_reason=None, image="ghcr.io/octo/demo:v1")
    assert proc.returncode == 0, proc.stderr
    entry = registry.entry()
    assert (entry["spec"], entry["image"]) == ("demo", "ghcr.io/octo/demo:v1")
    assert "spec_absent_reason" not in entry
    gate = registry.gate()
    assert gate.returncode == 0, gate.stderr


def test_submit_dry_run_prints_the_entry_and_writes_nothing(registry):
    before = registry.yaml.read_bytes()
    proc = registry.submit("--dry-run")
    assert proc.returncode == 0
    assert yaml.safe_load(proc.stdout)[0]["name"] == "demo"
    assert registry.yaml.read_bytes() == before


def test_submit_refuses_a_name_already_registered(registry):
    taken = yaml.safe_load(registry.yaml.read_text())["benchmarks"][0]["name"]
    before = registry.yaml.read_bytes()
    assert registry.submit(name=taken).returncode == 2
    assert registry.submit("--dry-run", name=taken).returncode == 2
    assert registry.yaml.read_bytes() == before


BAD_SUBMISSIONS = {
    "name": {"name": "Demo Bench"},
    "commit": {"commit": "main"},
    "short-commit": {"commit": "abc123"},
    "digest": {"image_digest": "sha256:abcd"},
    "category": {"category": "other"},
    "no-image": {"docker_user": None},
    "no-spec-no-reason": {"spec_absent_reason": None},
    "empty-reason": {"spec_absent_reason": "n/a"},
    "padded-reason": {"spec_absent_reason": "n/a" + " " * 80},
    "missing-spec-file": {"spec": "no-such-spec", "spec_absent_reason": None},
    "spec-and-reason": {"spec": "_schema"},
    "submitted-at": {"submitted_at": "yesterday"},
    "image": {"image": "octohub/demo: latest"},
    "image-with-another-entry": {"image": "octohub/demo\n- name: other"},
    "image-cut-by-a-comment": {"image": "octohub/demo #latest"},
}


@pytest.mark.parametrize("override", BAD_SUBMISSIONS.values(), ids=BAD_SUBMISSIONS)
def test_submit_refuses_a_claim_it_cannot_back(registry, override):
    before = registry.yaml.read_bytes()
    proc = registry.submit(**override)
    assert proc.returncode != 0 and proc.stderr.strip()
    assert registry.yaml.read_bytes() == before


@pytest.mark.parametrize("field, value", [("commit", "0123456"), ("branch", "1.10"), ("user_id", "12345")])
def test_submit_keeps_a_string_yaml_would_read_as_a_number(registry, field, value):
    assert registry.submit(**{field: value}).returncode == 0
    assert registry.entry()[field] == value


def test_submit_keeps_a_multi_line_reason_verbatim(registry):
    reason = f"{REASON}\nTrain in the image instead."
    assert registry.submit(spec_absent_reason=reason).returncode == 0
    assert registry.entry()["spec_absent_reason"] == reason


def test_submit_keeps_yaml_syntax_in_a_value_out_of_the_file(registry):
    github = "https://example.com/a: b #c"
    assert registry.submit(github=github).returncode == 0
    assert registry.entry()["github"] == github


@pytest.mark.parametrize("notes", [
    "a\x7fb", "a\x85b", "a\u2028- name: other", "caf\xe9 \U0001f600", os.fsdecode(b"a\xffb"),
], ids=ascii)
def test_submit_keeps_characters_yaml_cannot_hold_as_they_are(registry, notes):
    assert registry.submit(notes=notes).returncode == 0
    assert registry.entry()["notes"] == notes
    assert registry.submit(name="other").returncode == 0
    assert registry.verify(name="other").returncode == 0


def test_a_reason_cannot_look_like_another_entry(registry):
    assert registry.submit(spec_absent_reason=f"{REASON}\n- name: other\nend").returncode == 0
    assert registry.submit(name="other").returncode == 0


# ------------------------------------------------------------------- verify

def test_verify_fills_the_entry_from_the_image_and_changes_nothing_else(registry):
    assert registry.submit().returncode == 0
    # `demo` has none of these fields yet, so the neighbour's are the first to be found.
    registry.yaml.write_text(registry.yaml.read_text() + NEIGHBOUR +
                             "  image_id: 'fedcba987654'\n  size: 1GB\n")
    before, entry = registry.yaml.read_text(), registry.entry()
    proc = registry.verify("--verified-at", "2026-03-04")
    assert proc.returncode == 0, proc.stderr
    after = registry.yaml.read_text()
    assert registry.entry() == {
        **entry, "status": "verified", "image_id": IMAGE_SHA[:12], "size": "14.8GB",
        "verified_at": "2026-03-04"}
    for cut in (lambda t: t.split("- name: demo\n")[0], lambda t: t.split("- name: demo\n")[1].split("\n\n", 1)[1]):
        assert cut(after) == cut(before)
    assert registry.fake.calls()[-1].endswith(" octohub/demo:latest")
    gate = registry.gate()
    assert gate.returncode == 0, gate.stderr


def test_verify_again_refreshes_in_place(registry):
    assert registry.submit().returncode == 0
    assert registry.verify("--verified-at", "2026-03-04").returncode == 0
    lines = registry.yaml.read_text().count("\n")
    registry.docker(8_362_000_000)
    assert registry.verify("--verified-at", "2026-05-06").returncode == 0
    entry = registry.entry()
    assert (entry["size"], entry["verified_at"]) == ("8.36GB", "2026-05-06")
    assert registry.yaml.read_text().count("\n") == lines


def test_verify_never_reads_a_nested_verified_at_as_its_own(registry):
    registry.yaml.write_text(registry.yaml.read_text() + NEIGHBOUR.replace(
        "  category: rl\n", f"  category: rl\n  image: octohub/zz:latest\n  image_digest: {DIGEST}\n"))
    assert registry.verify("--verified-at", "2026-03-04", name="zz-neighbour").returncode == 0
    entry = registry.entry("zz-neighbour")
    assert (entry["status"], entry["verified_at"]) == ("verified", "2026-03-04")
    assert entry["build"] == {"verified_at": "2020-01-01"}


IMAGE = f"  image: octohub/zz:latest\n  image_digest: {DIGEST}\n"


def test_verify_leaves_the_comment_above_the_next_entry_alone(registry):
    entry = NEIGHBOUR.rstrip("\n") + f"\n{IMAGE}"
    after = "\n# About the next entry.\n- name: zz-next\n"
    registry.yaml.write_text(registry.yaml.read_text() + entry + after)
    assert registry.verify(name="zz-neighbour").returncode == 0
    text = registry.yaml.read_text()
    assert text.endswith(after)
    assert registry.entry("zz-neighbour")["image_id"] == IMAGE_SHA[:12]


def test_verify_writes_valid_yaml_when_the_file_has_no_final_newline(registry):
    registry.yaml.write_text(registry.yaml.read_text() + NEIGHBOUR + IMAGE.rstrip("\n"))
    assert registry.verify(name="zz-neighbour").returncode == 0
    entry = registry.entry("zz-neighbour")
    assert (entry["image_digest"], entry["image_id"]) == (DIGEST, IMAGE_SHA[:12])


@pytest.mark.parametrize("image_id", ["123456789012", "012345670123"])
def test_verify_keeps_an_all_digit_image_id(registry, image_id):
    assert registry.submit().returncode == 0
    registry.fake.add("docker", f"""
case "$4" in *RepoDigests*) echo "octohub/demo@{DIGEST}" ;; *) echo sha256:{image_id}{'0' * 52} 1000 ;; esac""")
    assert registry.verify().returncode == 0
    assert registry.entry()["image_id"] == image_id
    gate = registry.gate()
    assert gate.returncode == 0, gate.stderr


def test_verify_dry_run_prints_the_result_and_writes_nothing(registry):
    assert registry.submit().returncode == 0
    before = registry.yaml.read_bytes()
    proc = registry.verify("--dry-run")
    assert proc.returncode == 0
    demo = [e for e in yaml.safe_load(proc.stdout)["benchmarks"] if e["name"] == "demo"]
    assert demo[0]["status"] == "verified"
    assert registry.yaml.read_bytes() == before


def test_the_gate_checks_a_verify_dry_run_before_anything_is_written(registry, tmp_path):
    assert registry.submit().returncode == 0
    before = registry.yaml.read_bytes()
    out = tmp_path / "would-be.yaml"
    out.write_text(registry.verify("--dry-run").stdout)
    gate = registry.run(GATE, "--plugin-root", registry.root, "--benchmarks", out, "--quiet")
    assert gate.returncode == 0, gate.stderr
    head, _, tail = out.read_text().rpartition("  size: ")  # demo is the last entry
    out.write_text(head + "  size_typo: " + tail)
    gate = registry.run(GATE, "--plugin-root", registry.root, "--benchmarks", out, "--quiet")
    assert gate.returncode == 1
    assert "claims verified but has no size" in gate.stderr
    assert registry.yaml.read_bytes() == before


@pytest.mark.parametrize("repo_digests, ok", [
    (f"octohub/demo@{DIGEST} ", True),
    ("", False),  # a local build that was never pushed
    ("octohub/demo@sha256:" + "cd" * 32 + " ", False),  # another build's digest
])
def test_verify_refuses_an_image_the_entrys_digest_does_not_describe(registry, repo_digests, ok):
    assert registry.submit().returncode == 0
    before = registry.yaml.read_bytes()
    registry.docker(1000, repo_digests)
    proc = registry.verify()
    assert (proc.returncode == 0) == ok, proc.stderr
    if not ok:
        assert proc.returncode == 2 and "image_digest" in proc.stderr
        assert registry.yaml.read_bytes() == before


def test_verify_accepts_a_digest_that_is_the_image_id(registry):
    """Where the image store is content-addressed by manifest, the id is the digest."""
    assert registry.submit(image_digest=f"sha256:{IMAGE_SHA}").returncode == 0
    registry.docker(1000, "")
    assert registry.verify().returncode == 0


@pytest.mark.parametrize("docker", ["image-not-local", "missing"])
def test_verify_without_the_image_exits_2_and_promotes_nothing(registry, docker):
    assert registry.submit().returncode == 0
    before = registry.yaml.read_bytes()
    if docker == "missing":
        (registry.fake.dir / "docker").unlink()
        proc = registry.verify(only=True)
        assert "docker" in proc.stderr
    else:
        registry.fake.add("docker", "echo 'Error: No such image' >&2; exit 1")
        proc = registry.verify()
        assert "No such image" in proc.stderr
        assert "`docker pull octohub/demo:latest`" in proc.stderr
        assert "build and verify" not in proc.stderr, "a rebuild cannot verify this entry"
    assert proc.returncode == 2
    assert registry.yaml.read_bytes() == before


def test_verify_exits_2_for_an_entry_it_cannot_promote(registry):
    registry.yaml.write_text(registry.yaml.read_text() + NEIGHBOUR)
    before = registry.yaml.read_bytes()
    assert registry.verify(name="no-such-entry").returncode == 2
    assert registry.verify(name="zz-neighbour").returncode == 2, "an entry with no image"
    assert registry.yaml.read_bytes() == before
    assert registry.fake.calls() == []


@pytest.mark.parametrize("size, shown", [
    (14_842_341_888, "14.8GB"),
    (8_362_000_000, "8.36GB"),
    (512_000_000, "512MB"),
    (20_001_000_000, "20GB"),
])
def test_verify_writes_the_size_as_docker_images_shows_it(registry, size, shown):
    assert registry.submit().returncode == 0
    registry.docker(size)
    assert registry.verify().returncode == 0
    assert registry.entry()["size"] == shown


def test_verify_refuses_a_date_that_is_not_a_date(registry):
    assert registry.submit().returncode == 0
    before = registry.yaml.read_bytes()
    assert registry.verify("--verified-at", "yesterday").returncode != 0
    assert registry.yaml.read_bytes() == before


# --------------------------------------------------------------- exit codes

def test_a_missing_registry_file_exits_1(registry):
    registry.yaml.unlink()
    assert registry.submit().returncode == 1
    assert registry.verify().returncode == 1
    assert not registry.yaml.exists()


def test_submit_bad_arguments_exit_1(registry):
    assert registry.submit(commit="not-a-sha").returncode == 1


def test_verify_bad_arguments_exit_1(registry):
    assert registry.run(VERIFY).returncode == 1


# ------------------------------------------------------------------ reading

@pytest.mark.parametrize("query, name, match_type", [
    ("demo2", "demo2", "exact_name"),
    ("https://github.com/octo/demo", "demo2", "exact_url"),
    ("git@github.com:fork/demo2.git", "demo2", "fuzzy_basename"),
    ("demo-3", "demo", "fuzzy_normalized"),
])
def test_lookup_prefers_the_strongest_match_over_file_order(registry, query, name, match_type):
    assert registry.submit(github="https://github.com/octo/first").returncode == 0
    assert registry.submit(name="demo2").returncode == 0
    proc = registry.run(registry.root / READ, "--json", "lookup", query)
    found = json.loads(proc.stdout)
    assert (found["benchmark"]["name"], found["match_type"]) == (name, match_type)


def test_a_listing_is_short_and_each_full_entry_is_one_lookup_away(registry):
    entries = yaml.safe_load(registry.yaml.read_text())["benchmarks"]
    listing = json.loads(registry.run(registry.root / READ, "--json", "list", "--status", "any").stdout)
    assert listing["count"] == len(entries)
    columns = listing["formatted_table"].splitlines()[0].split()
    assert listing["benchmarks"] == [{k: e[k] for k in columns if k in e} for e in entries]
    for entry in entries:
        proc = registry.run(registry.root / READ, "--json", "lookup", entry["name"])
        assert json.loads(proc.stdout)["benchmark"] == entry


@pytest.mark.parametrize("entry", ["just text", "status: verified", "name: 1.10"])
def test_an_entry_that_is_not_one_is_a_broken_registry(registry, entry):
    registry.yaml.write_text(registry.yaml.read_text() + f"\n- {entry}\n")
    for query in (["list"], ["lookup", "nothing"], ["spec", "nothing"]):
        proc = registry.run(registry.root / READ, *query)
        assert proc.returncode == 2
        assert proc.stderr.startswith("registry error: ")
    gate = registry.gate()
    assert gate.returncode == 1
    assert gate.stderr.startswith("FAIL ")


def test_json_prints_a_missing_spec_where_it_prints_every_answer(registry):
    assert registry.submit().returncode == 0
    proc = registry.run(registry.root / READ, "--json", "spec", "demo")
    assert proc.returncode == 1
    assert json.loads(proc.stdout) == {"found": False, "registered": True, "reason": REASON}


# --------------------------------------------------------- the registry gate

@pytest.mark.parametrize("old, new, complaint", [
    ("branch: main", "branch: 1.10", "branch 1.1 is not a string"),
    ("commit: abc1234", "commit: 0777777777", "commit 134217727 is not a string"),
    ("  spec: null", "  submitted_at: 2026-01-02  # UTC\n  spec: null", "unquoted date"),
    ("  spec: null", "  image_pullable: false\n  image: x\n  spec: null", "no pullability_checked_at"),
])
def test_the_gate_refuses_a_hand_edit_that_breaks_the_entry_contract(registry, old, new, complaint):
    text = registry.yaml.read_text()
    registry.yaml.write_text(text + NEIGHBOUR)
    assert registry.gate().returncode == 0
    registry.yaml.write_text(text + NEIGHBOUR.replace(old, new))
    gate = registry.gate()
    assert gate.returncode == 1
    assert complaint in gate.stderr


def test_the_gate_refuses_an_empty_registry(registry):
    registry.yaml.write_text("benchmarks: []\n")
    for path in (registry.root / "mcp/nautilus/specs/benchmarks").glob("[!_]*.json"):
        path.unlink()
    assert registry.gate().returncode == 1


# ------------------------------------------------------------ the other gates

@pytest.fixture
def skill(tmp_path):
    path = tmp_path / "skills/demo/SKILL.md"
    path.parent.mkdir(parents=True)
    return path


def test_description_budget_counts_past_dashes_in_the_description(skill, tmp_path):
    skill.write_text(f"---\nname: demo\ndescription: a --- {'x' * 600}\n---\nBody.\n")
    assert run_cli("lib/ci/check_description_budget.py", tmp_path).returncode == 1


def test_skill_size_counts_only_the_body(skill):
    skill.write_text(f"---\nname: demo\ndescription: a --- {'x' * 600}\n---\nBody.\n")
    assert run_cli("lib/ci/check_skill_size.py", skill, "--max-bytes", 20).returncode == 0


def test_skill_size_reports_every_skill_from_any_directory(skill, tmp_path):
    other = tmp_path / "skills/other/SKILL.md"
    other.parent.mkdir()
    for path in (skill, other):
        path.write_text("---\nname: demo\n---\n" + "x" * 9000)
    (tmp_path / "elsewhere").mkdir()
    proc = run_cli("lib/ci/check_skill_size.py", tmp_path / "skills", cwd=tmp_path / "elsewhere")
    assert proc.returncode == 1
    assert "2 checked, 2 over budget" in proc.stdout


@pytest.mark.parametrize("script, tool", [
    ("run_skills_ref.sh", "skills-ref"), ("validate_manifests.sh", "claude")])
def test_shell_gates_check_this_repo_from_any_directory(tmp_path, script, tool):
    fake = FakeBin(tmp_path)
    fake.add(tool, "exit 0")
    proc = subprocess.run(["bash", str(PLUGIN_ROOT / "lib/ci" / script)], env=fake.env(),
                          cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert f"{PLUGIN_ROOT}" in "\n".join(fake.calls())


# ------------------------------------------------------------- what is shown

def test_a_listing_shows_each_entrys_source_pin(registry):
    """Which entries have a pin, and what it is, is answered by the listing alone."""
    entries = yaml.safe_load(registry.yaml.read_text())["benchmarks"]
    listing = json.loads(registry.run(registry.root / READ, "--json", "list", "--status", "any").stdout)
    rows = listing["formatted_table"].splitlines()[2:]
    assert len(rows) == len(entries)
    for entry, row, short in zip(entries, rows, listing["benchmarks"]):
        assert (short["github"], short["commit"]) == (entry["github"], entry["commit"])
        assert row.split()[0] == entry["name"] and str(entry["commit"]) in row.split()


def _scalar_lists(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _scalar_lists(v)
    elif isinstance(value, list):
        if value and not any(isinstance(v, (dict, list)) for v in value):
            yield value
        for v in value:
            yield from _scalar_lists(v)


def test_a_spec_comes_with_a_printable_form_that_is_exactly_the_spec(registry):
    named = [e["name"] for e in yaml.safe_load(registry.yaml.read_text())["benchmarks"] if e.get("spec")]
    assert named
    for name in named:
        result = json.loads(registry.run(registry.root / READ, "--json", "spec", name).stdout)
        text = result["formatted_spec"]
        assert json.loads(text) == result["spec"]
        for values in _scalar_lists(result["spec"]):
            assert json.dumps(values, ensure_ascii=False) in text, "a list of scalars is one line"
