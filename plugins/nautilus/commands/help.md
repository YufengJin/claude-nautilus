---
description: "Show what nautilus can do: its skills, its commands, and how full the image registry is."
disable-model-invocation: true
---

# /nautilus:help

Load the `nautilus-router` skill and answer from it. Its skill list is generated from the
installed skills, so it is the only description of this plugin's surface that cannot go
stale — do not write a second one here or from memory.

Present, in this order:

1. One line on what nautilus is for.
2. The skill list, with the "reach for one when" clause each skill states about itself.
3. The typed entry points: `/nautilus:dockerize`, `/nautilus:benchmark`, `/nautilus:serve`,
   `/nautilus:eval`, `/nautilus:train`, `/nautilus:registry`. Say that describing the job in
   plain words works as well — the skills are selected on intent, and the slash commands only
   save typing.
4. How full the registry is: call the `nautilus` server's `list_benchmarks` tool, once with
   the default status and once with `status=null`, and report both counts — verified images
   and known benchmarks. If the server is not connected, say that instead of guessing.

Then ask what the user wants to do.
