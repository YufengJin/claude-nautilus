FROM nvidia/cuda:11.8.0-devel-ubuntu22.04
RUN pip install mujoco robosuite torch numpy
# --- nautilus serve-policy (BEGIN) ---
RUN pip install "policy-websocket @ git+https://github.com/YufengJin/policy_websocket.git@22f6a1b714b222962341fb802a7cdcb09175f657"
EXPOSE 8000
# --- nautilus serve-policy (END) ---
