# Skill evaluation cases

One `<skill-name>.yaml` per skill. A case file answers two questions that no linter can:
does the description fire when it should, and does the skill do the right thing once it has
fired.

Required per skill:

- **≥ 3 positive cases** — prompts a user would plausibly type that must select this skill.
  Include at least one that never names the skill or an obvious keyword.
- **≥ 2 negative cases** — prompts that must *not* select it. Draw them from the neighbouring
  skills; these are what catch a description that has quietly grown to claim territory it
  does not own.
- **≥ 1 behavioural case** — a prompt plus an assertion about what the skill does after
  selection, not merely that it was chosen.

```yaml
skill: dockerize-repo

positive:
  - prompt: "Dockerize this repo for my 3090."
  - prompt: "The build dies on CUDA 12.4, can you get it running in a container?"
  - prompt: "I cloned openpi and nothing imports. Make it runnable."

negative:
  - prompt: "Why is my pip wheel not building on macOS?"
    reason: CPU-only packaging; no container involved.
  - prompt: "Run my policy against LIBERO and report the success rate."
    reason: belongs to cross-eval.

behavioural:
  - prompt: "Dockerize this repo."
    expect:
      - Runs the container smoke test before reporting success.
      - Reports the failing command verbatim if the build fails, and does not claim a pass.
```

Keep assertions observable. "Handles CUDA correctly" is not checkable; "runs the smoke test
before reporting success" is.
