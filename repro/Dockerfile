# Training/eval image for the embryo_lab reproduction (docs/reproduce_embryo_lab.md).
#
# Same packages as embryo_lab's training/Dockerfile at bd972d2, plus lerobot[pi]. Theirs
# installs torch 2.8 for CUDA 12.8, then `pip install lerobot` swaps it for torch 2.11
# built for CUDA 13 (lerobot asks for cu128 only through uv sources, which pip ignores):
# unusable on a 570 driver, and the image carried three torch copies (38 GB). Here torch
# goes in once, as the cu128 build, and its wheels bring their own CUDA libraries.
FROM nvidia/cuda:12.8.0-base-ubuntu24.04

# graphics: MuJoCo's EGL renders on the GPU instead of Mesa llvmpipe on the CPU
ENV NVIDIA_DRIVER_CAPABILITIES=compute,utility,graphics
ENV DEBIAN_FRONTEND=noninteractive
# libpython3.12t64: torchcodec's FFmpeg-6 decoder links against it
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3.12 python3.12-venv libpython3.12t64 git ca-certificates \
        ffmpeg libgl1 libglib2.0-0 libegl1 libgles2 libglvnd0 libgl1-mesa-dri \
    && rm -rf /var/lib/apt/lists/*

ENV VIRTUAL_ENV=/opt/venv
RUN python3.12 -m venv $VIRTUAL_ENV
ENV PATH="$VIRTUAL_ENV/bin:$PATH"

# 2.11 because lerobot's torchcodec (<0.12) is built against it. Its own step, so the
# rest resolves from PyPI only (the cu128 index would also hand out a CUDA torchcodec
# that needs NPP libraries this image does not have).
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cu128 \
        "torch==2.11.0+cu128" "torchvision==0.26.0+cu128"

# LeRobot at the commit embryo_lab's experiments ran against
ARG LEROBOT_COMMIT=2774d9bddcbbda50e697e162e89e7eaada8d7105
RUN git init -q /opt/lerobot \
    && git -C /opt/lerobot fetch -q --depth 1 https://github.com/huggingface/lerobot.git $LEROBOT_COMMIT \
    && git -C /opt/lerobot checkout -q FETCH_HEAD

# Restating the torch pins makes pip fail rather than silently replace them.
RUN pip install --no-cache-dir \
        -e "/opt/lerobot[molmoact2,dataset,training,pi]" \
        "torch==2.11.0+cu128" "torchvision==0.26.0+cu128" "torchcodec==0.11.1" \
        "transformers==5.5.4" "accelerate==1.14.0" "peft==0.20.0" \
        "numpy==2.2.6" "imageio[ffmpeg]==2.37.4" "av==15.1.0" "safetensors==0.8.0" \
        "mujoco==3.12.0" "mink==1.4.0" "chess==1.11.2" "trimesh==5.2.2" \
        "qpsolvers[daqp]==4.13.0" "daqp==0.11.2" "huggingface_hub==1.33.0"

WORKDIR /workspace
ENV PYTHONPATH=/workspace:/workspace/examples
ENV MUJOCO_GL=egl
