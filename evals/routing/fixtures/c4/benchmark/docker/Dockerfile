FROM nvidia/cuda:11.8.0-devel-ubuntu22.04
RUN apt-get update && apt-get install -y python3 python3-pip python3-dev git libgl1 libglib2.0-0 libsm6 libxrender1 libxext6
RUN pip3 install --upgrade pip setuptools
RUN pip3 install mujoco robosuite torch opencv-python

# <<<EXTENSION_INSERT_ABOVE>>>
