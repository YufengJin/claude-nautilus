---
description: "Containerize a GPU Python repo and prove it works: build it, start it, smoke-test it inside the container."
argument-hint: "<repo path>"
disable-model-invocation: true
---

# /nautilus:dockerize

Containerize the repository named in `$ARGUMENTS`.

Resolve the path first. `$ARGUMENTS` may be a bare path, a repo name, or a whole sentence
with the path buried in it — take the path out of whatever arrived. If it is empty or names
nothing on disk, look through the working directory for a tree holding `pyproject.toml`,
`setup.py` or `requirements.txt` and use that; if several match, list them and ask which.
An argument that is not in the expected shape is never a reason to stop.

Then load the `dockerize-repo` skill and work it end to end against that path.

Delegate to the `nautilus-dockerize-repo` subagent instead when a second repo is being
prepared at the same time: the two builds then run concurrently and neither build log lands
in this conversation.
