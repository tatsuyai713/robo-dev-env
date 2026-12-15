# Private loopback for isolated simulation tests only.
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
export S1_ROS_PORT=${S1_ROS_PORT:-7448}
export ZENOH_CONFIG_OVERRIDE="mode=\"client\";connect/timeout_ms=4000;connect/exit_on_failure=true;connect/endpoints=[\"tcp/127.0.0.1:$S1_ROS_PORT\"]"
