# The gates. CI runs these targets and nothing else, so every CI failure
# reproduces from a checkout. A gate that finds nothing to check fails.

UV ?= uv
PY ?= $(UV) run --locked python
CI := plugins/nautilus/lib/ci

.PHONY: check gates test frontmatter skill-size links names registry \
        symlinks mcp manifests descriptions inventory skills-ref env

# Everything. Run this before calling work done.
check: gates test

# The static gates, cheapest first so a typo fails in a second rather than a minute.
gates: frontmatter skill-size descriptions names inventory links registry symlinks mcp manifests

env:
	$(UV) sync --locked

frontmatter:
	$(PY) $(CI)/check_frontmatter.py .

skill-size:
	$(PY) $(CI)/check_skill_size.py plugins/nautilus/skills

descriptions:
	$(PY) $(CI)/check_description_budget.py

names:
	$(PY) $(CI)/check_name_collisions.py plugins/nautilus

# The router's skill table is generated; this fails when it drifts from skills/.
inventory:
	$(PY) plugins/nautilus/skills/nautilus-router/scripts/skill_inventory.py --check plugins/nautilus/skills/nautilus-router/SKILL.md --strict

links:
	$(PY) $(CI)/check_dead_links.py . --repo-root .

registry:
	$(PY) $(CI)/validate_registry.py

symlinks:
	$(PY) $(CI)/check_symlinks.py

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
	$(UV) run --locked python -m pytest plugins/nautilus/tests -q
