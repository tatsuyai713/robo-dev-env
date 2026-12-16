FROM robot-dev:jazzy
# Isolated from Microduck's MuJoCo version and the PC's ROS workspace.
RUN /opt/sim/bin/pip install --no-cache-dir xacro==2.1.1 av==19.1.0 mujoco==3.3.7
# s1 train: the user's model.py is a PyTorch model, and the result is stored as model.onnx.
RUN /opt/sim/bin/pip install --no-cache-dir torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu \
    && /opt/sim/bin/pip install --no-cache-dir onnx==1.19.1 numpy==1.26.4
ENV MUJOCO_GL=egl S1_ROS_WS=/robo-dev-env/dev-env/artifacts/s1-container-jazzy
