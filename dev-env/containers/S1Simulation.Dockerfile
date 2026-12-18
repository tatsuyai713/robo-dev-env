FROM robot-dev:jazzy
# Isolated from Microduck's MuJoCo version and the PC's ROS workspace.
RUN /opt/sim/bin/pip install --no-cache-dir xacro==2.1.1 av==19.1.0 mujoco==3.3.7
# s1 train: the user's model.py is a PyTorch model, and the result is stored as model.onnx.
# S1_TORCH selects the PyTorch build: cpu, or a CUDA build such as cu128 for NVIDIA GPUs (about 10 GB larger).
# The default is cpu. Opt in with S1_SIM_TORCH=cu128 before building.
# A CUDA build still runs on a PC without a GPU: s1 train then computes on the CPU.
ARG S1_TORCH=cpu
RUN /opt/sim/bin/pip install --no-cache-dir torch==2.9.1 --index-url "https://download.pytorch.org/whl/${S1_TORCH}" \
    && /opt/sim/bin/pip install --no-cache-dir onnx==1.19.1 numpy==1.26.4
LABEL org.robot-dev.s1-torch="${S1_TORCH}"
ENV MUJOCO_GL=egl S1_ROS_WS=/robo-dev-env/dev-env/artifacts/s1-container-jazzy
# The MuJoCo PPO runner uses the same RSL-RL API as Isaac Lab; TensorDict follows the PyTorch version.
RUN /opt/sim/bin/pip install --no-cache-dir rsl-rl-lib==3.0.1 tensordict==0.10.0 numpy==1.26.4 torch==2.9.1 \
    && /opt/sim/bin/python -c 'from rsl_rl.algorithms import PPO; from tensordict import TensorDict'
