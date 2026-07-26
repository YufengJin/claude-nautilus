FROM nvidia/cuda:11.8.0-devel-ubuntu22.04
RUN apt-get update && apt-get install -y python3 python3-pip git && rm -rf /var/lib/apt/lists/*
RUN ln -sf /usr/bin/python3 /usr/bin/python
RUN pip install mujoco robosuite torch numpy

# --- nautilus serve-policy (BEGIN) ---
# The wire library, server side. Use whichever installer the rest of this
# Dockerfile already uses; `uv pip install` is what dockerize-repo emits.
#
# Pin a 40-character commit. A git URL tracking a branch is not a pin: it is a
# promise that some later image build silently changes protocol in the middle of
# an experiment. Get the SHA from a checkout you have actually run:
#     git -C <policy_websocket checkout> rev-parse HEAD
#
# Not `pip install policy-websocket`. PyPI serves a different, incompatible
# protocol under that name and reports the same version string, so installing
# the wrong one fails as a mediocre score rather than as an error.
RUN pip install \
      "policy-websocket @ git+https://github.com/YufengJin/policy_websocket.git@22f6a1b714b222962341fb802a7cdcb09175f657"

# Add the `codecs` extra ("policy-websocket[codecs] @ git+...") only if a camera
# is large enough to negotiate jpeg or png. Without it `raw` is negotiated and
# nothing fails; at 224 x 224 raw is faster than jpeg anyway.

# Documentation for a reader; the serve compose uses host networking, so this
# publishes nothing by itself.
EXPOSE 8000
# --- nautilus serve-policy (END) ---
