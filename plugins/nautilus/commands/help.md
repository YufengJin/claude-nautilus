---
description: "Show what nautilus can do: its skills, its commands, and how full the image registry is."
disable-model-invocation: true
---

# /nautilus:help

Answer from the installed files under `${CLAUDE_PLUGIN_ROOT}`: the `description` in
`.claude-plugin/plugin.json` and in the frontmatter of each `skills/*/SKILL.md`. Read no
further into them. They are the only description of this plugin's surface that cannot go
stale — do not write a second one here or from memory.

Present, in this order:

1. One line on what nautilus is for, from the plugin's description.
2. Every skill but the `nautilus-router` skill, each with the whole "Use when" clause it
   states about itself.
3. The typed entry points: `/nautilus:dockerize`, `/nautilus:benchmark`, `/nautilus:serve`,
   `/nautilus:eval`, `/nautilus:train`, `/nautilus:registry`. Say that describing the job in
   plain words works as well — the skills are selected on intent, and the slash commands only
   save typing.
4. How full the registry is: call the `nautilus` server's `list_benchmarks` tool once, with
   `status=null`, and report two counts — its entries whose `status` is `verified`, and all
   known benchmarks (`count`). If the server is not connected, say that instead of guessing.

Then ask what the user wants to do.
