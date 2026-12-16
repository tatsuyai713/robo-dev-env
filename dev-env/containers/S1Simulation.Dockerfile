FROM robot-dev:jazzy
# Isolated from Microduck's MuJoCo version and the PC's ROS workspace.
RUN /opt/sim/bin/pip install --no-cache-dir xacro==2.1.1 av==19.1.0 mujoco==3.3.7
ENV MUJOCO_GL=egl S1_ROS_WS=/robo-dev-env/dev-env/artifacts/s1-container-jazzy
