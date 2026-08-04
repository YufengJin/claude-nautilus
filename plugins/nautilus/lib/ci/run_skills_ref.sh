#!/usr/bin/env bash
# Validate every skill against the Agent Skills reference spec.
#
# Two changes from the version that lived inline in the workflow.
#
# 1. An empty glob is now a FAILURE. The old loop printed
#    "no skills authored yet - nothing to validate" and exited 0 — so if the
#    skills ever moved (they did once already: `skills/` became
#    `plugins/nautilus/skills/`, which is what broke check_skill_size.py the
#    same way), this job would have gone on reporting success while checking
#    nothing. Every Python gate in this directory was rewritten to treat an
#    empty result set as failure; this one was left behind because it was YAML.
#
# 2. The validator is installed from a PINNED COMMIT. It was a bare
#    `git+https://...` tracking whatever `main` held that morning, so a
#    validator release could turn an untouched repo red — the same class of
#    problem as the unpinned `mcp[cli]>=1.2.0` that took CI down when FastMCP
#    left the SDK. Bump the SHA deliberately, as a commit with a diff.
set -euo pipefail

# agentskills/agentskills @ main, resolved 2026-08-04.
SKILLS_REF_SHA=${SKILLS_REF_SHA:-27a9f0c075e876ad632fc2e88b8866c5dc8ca15c}
ROOT=${1:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}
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
