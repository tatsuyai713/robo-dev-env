FROM isaac-base
WORKDIR /workspace/isaaclab
# Install the core explicitly. Upstream's batch installer can skip failed extensions.
# onnx and PyYAML are for `s1 train --engine isaac`: the user's model.py is a PyTorch model (torch comes with
# Isaac Sim), the result is stored as model.onnx, and io.yaml is read with PyYAML. They are named here so that
# they do not depend on what the base happens to pull in.
# pytest 9 requires packaging >=24. Isaac Lab RL requires <24 and Kit pip links into 23.0.
RUN --mount=type=cache,target=/root/.cache/pip \
    ./isaaclab.sh -p -m pip install --no-build-isolation -e source/isaaclab "pytest<9" "packaging==23.0" \
      "numpy<2" "pin<4" "cmeel-boost<1.90" "transformers<5" "onnx>=1.16,<2" "pyyaml>=6" && \
    ./isaaclab.sh -p -m pip --version && \
    ./isaaclab.sh -p -c 'from isaaclab.app import AppLauncher' && \
    ./isaaclab.sh -p -c 'import torch, onnx, yaml, numpy; assert int(numpy.__version__.split(".")[0]) < 2; print("torch", torch.__version__, "onnx", onnx.__version__, "numpy", numpy.__version__)'

# Isaac Sim 5.1 ships torch 2.7. Newer tensordict builds import pytree
# symbols unavailable in that version, which breaks PPO before the first step.
RUN --mount=type=cache,target=/root/.cache/pip \
    ./isaaclab.sh -p -m pip install "tensordict==0.8.3" "rsl-rl-lib==3.0.1" "numpy<2" "packaging==23.0" && \
    ./isaaclab.sh -p -c 'from rsl_rl.algorithms import PPO; from tensordict import TensorDict'
