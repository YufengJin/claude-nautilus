# The gates. CI runs these targets and nothing else.
#
# Before this, three of the nine CI assertions existed ONLY inside
# .github/workflows/validate.yml — the MCP tool-drift heredoc, the symlink
# check, and the skills-ref loop — so `CONTRIBUTING.md`'s "run them locally
# exactly as CI does" block was missing a third of what CI ran, and nobody
# could reproduce a failure without pushing. Each of those now lives in
# `plugins/nautilus/lib/ci/` beside the five that were already there.
#
# Every gate here obeys the same rule: finding nothing to check is a FAILURE,
# not a pass. That rule exists because check_skill_size.py once defaulted to a
# relative path, silently found no skills after they moved under
# plugins/nautilus/, and reported success for who knows how long.

UV ?= uv
PY ?= $(UV) run --locked python
CI := plugins/nautilus/lib/ci

.PHONY: check gates test frontmatter skill-size links names registry \
        symlinks mcp manifests descriptions skills-ref env

# Everything. Run this before calling work done.
check: gates test

# The static gates, cheapest first so a typo fails in a second rather than a minute.
gates: frontmatter skill-size descriptions names links registry symlinks mcp manifests

env:
	$(UV) sync --locked

frontmatter:
	$(PY) $(CI)/check_frontmatter.py .

# 8 KB is where Codex truncates a skill body without telling anyone.
skill-size:
	$(PY) $(CI)/check_skill_size.py plugins/nautilus/skills --max-bytes 8192 --max-lines 500

# The house budget (500), not the spec's 1024 — see the script's docstring.
descriptions:
	$(PY) $(CI)/check_description_budget.py

names:
	$(PY) $(CI)/check_name_collisions.py plugins/nautilus --fail-on-duplicates

links:
	$(PY) $(CI)/check_dead_links.py . --repo-root .

registry:
	$(PY) $(CI)/validate_registry.py

# All of them, not the two the inline bash used to cover.
symlinks:
	$(PY) $(CI)/check_symlinks.py

# Needs mcp[cli], pinned <2 in pyproject and uv.lock. It was declared in three
# places with three constraints and locked in none, so this gate could not run
# from a fresh clone at all.
mcp:
	$(PY) $(CI)/check_mcp_tools.py

# `claude plugin validate --strict` on both manifests, then the parity check it
# cannot do: it opens neither Codex manifest, so it cannot see them disagree.
manifests:
	bash $(CI)/validate_manifests.sh .
	$(PY) $(CI)/check_manifest_parity.py

# Not in `gates`: it installs a pinned build of an external validator from git,
# so it needs the network. CI runs it as its own job.
skills-ref:
	bash $(CI)/run_skills_ref.sh .

test:
	$(UV) run --locked python -m pytest plugins/nautilus/tests -q -m "not container and not e2e"
