"""cross-eval/assets/cross-eval-summary.md.template: what is left outside its comments is the summary."""
from __future__ import annotations

import re
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "skills/cross-eval/assets/cross-eval-summary.md.template"

# Output text the summary keeps that carries no slot.
FIXED = {"Last lines of the run log:"}


def test_guidance_for_the_filler_is_all_inside_comments():
    """A filled template keeps every line outside `<!-- -->`, so an instruction
    there ends up in the summary as if it were a finding."""
    text = re.sub(r"<!--.*?-->", "", TEMPLATE.read_text(), flags=re.DOTALL)
    fenced, prose = False, []
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
            continue
        if fenced or not line.strip() or line.startswith(("#", "|")) or "{{" in line:
            continue
        if line.strip() not in FIXED:
            prose.append(line)
    assert prose == []
