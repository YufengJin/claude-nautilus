"""Every heading or listed check a skill's text points to exists where it points."""
from __future__ import annotations

import re
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "skills"

# A reference is a capitalised *Title* or a *`name`*, or a `Title` right after "`<file>.md`, ".
# It names its file right beside it ("`<file>.md`, *Title*", "*Title* in `<file>`"), or else
# one the paragraph names, the file it is in, or its skill's SKILL.md.
REFERENCE = re.compile(
    r"(?<![*\w])\*([A-Z][^*\n]*|`[^`\n]+`)\*(?![*\w])|`[^`\s]+\.md`,\s+`([^`]+)`")
NAMED = re.compile(r"`([^`\s]+\.md|[a-z]+(?:-[a-z]+)+)`")
FENCE = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)


def plain(text: str) -> str:
    return re.sub(r"[`*]", "", text).strip().rstrip(".:")


def targets_of(path: Path) -> set[str]:
    """Its headings, and the bold labels that open a list item (`- [ ] **Label:**`)."""
    text = path.read_text()
    headings = {plain(line.lstrip("#")) for line in text.splitlines() if line.startswith("#")}
    labels = re.findall(r"(?m)^\s*- (?:\[ \] )?\*\*([^*\n]+)\*\*", text)
    return headings | {plain(label) for label in labels}


def resolve(name: str, here: Path, skill: Path) -> Path | None:
    candidates = (here.parent / name, skill / name, SKILLS / name / "SKILL.md")
    return next((path for path in candidates if path.is_file()), None)


def test_every_reference_resolves():
    dangling = []
    for md in sorted(SKILLS.rglob("*.md")):
        skill = SKILLS / md.relative_to(SKILLS).parts[0]
        for paragraph in re.split(r"\n\s*\n", FENCE.sub("", md.read_text())):
            for match in REFERENCE.finditer(paragraph):
                title = plain(match.group(1) or match.group(2))
                beside = (re.match(r"\s+in\s+`([^`]+)`", paragraph[match.end():])
                          or re.search(r"`([^`]+\.md)`,\s+$", paragraph[:match.start()]))
                names = [beside.group(1)] if beside else NAMED.findall(paragraph)
                targets = [t for t in (resolve(name, md, skill) for name in names) if t]
                targets += [] if beside else [md, skill / "SKILL.md"]
                if not any(title in targets_of(target) for target in targets):
                    dangling.append(f"{md.relative_to(SKILLS)}: *{title}* in {names or 'itself'}")
    assert not dangling
