---
description: "Containerize a GPU Python repo and prove it works: build it, start it, smoke-test it inside the container."
argument-hint: "<repo path>"
disable-model-invocation: true
---
# /nautilus:dockerize

Containerize the repository named in `$ARGUMENTS`. Resolve `$ARGUMENTS` from disk as
`nautilus-router` says; an argument that is not in the expected shape is never a reason to
stop. With nothing named, the tree holding `pyproject.toml`, `setup.py` or
`requirements.txt` is the repo.

Then load the `dockerize-repo` skill and work it end to end against that path.

Delegate to the `nautilus-dockerize-repo` subagent instead when a second repo is being
prepared at the same time: the two builds then run concurrently and neither build log lands
in this conversation.
