# Source after ROS setup in every ROS 2 shell. The Wi-Fi gateway has its own port (7447).
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
export S1_ROS_PORT=${S1_ROS_PORT:-7448}
export ZENOH_CONFIG_OVERRIDE="mode=\"client\";connect/timeout_ms=4000;connect/exit_on_failure=true;connect/endpoints=[\"tcp/127.0.0.1:$S1_ROS_PORT\"]"
