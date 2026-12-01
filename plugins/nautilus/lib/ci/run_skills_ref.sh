#!/usr/bin/env bash
# Validate every skill against the Agent Skills reference spec.
# An empty glob fails: a gate that checks nothing must not report success.
# The validator is pinned to a commit; bump SKILLS_REF_SHA deliberately, in its own commit.
set -euo pipefail

SKILLS_REF_SHA=${SKILLS_REF_SHA:-27a9f0c075e876ad632fc2e88b8866c5dc8ca15c}
ROOT=${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)}
SKILLS_DIR="$ROOT/plugins/nautilus/skills"

if ! command -v skills-ref >/dev/null 2>&1; then
    echo "installing skills-ref @ ${SKILLS_REF_SHA:0:12}"
    python -m pip install --quiet \
        "git+https://github.com/agentskills/agentskills.git@${SKILLS_REF_SHA}#subdirectory=skills-ref"
fi

shopt -s nullglob
skills=("$SKILLS_DIR"/*/)
if [ ${#skills[@]} -eq 0 ]; then
    echo "skills-ref: FAIL no skills found under $SKILLS_DIR" >&2
    echo "      A gate that checks nothing must not report success." >&2
    exit 1
fi

status=0
for skill in "${skills[@]}"; do
    echo "== $skill"
    skills-ref validate "$skill" || status=1
done

echo "skills-ref: ${#skills[@]} skill(s) validated"
exit "$status"
