# Private loopback for isolated simulation tests only.
# Do not inherit the desktop multicast graph while testing odometry loss.
unset ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
export S1_ROS_PORT=${S1_ROS_PORT:-7448}
# The router only introduces the local nodes. Images and other large messages use shared memory.
ZENOH_CONFIG_OVERRIDE="mode=\"peer\";connect/timeout_ms=4000;connect/exit_on_failure=true;connect/endpoints=[\"tcp/127.0.0.1:$S1_ROS_PORT\"];listen/endpoints=[\"tcp/127.0.0.1:0\"];scouting/multicast/enabled=false;scouting/gossip/enabled=true"
# Leave room for parallel camera encodings and fragmented key frames in a SIM tick.
ZENOH_CONFIG_OVERRIDE+=';transport/link/tx/queue/size/data=16'
# Zenoh locks every mapped pool. A receiver that cannot lock one silently loses messages.
if [[ $(ulimit -l) == unlimited ]]; then
  ZENOH_CONFIG_OVERRIDE+=';transport/shared_memory/enabled=true;transport/shared_memory/mode="lazy";transport/shared_memory/transport_optimization/enabled=true;transport/shared_memory/transport_optimization/pool_size=16777216;transport/shared_memory/transport_optimization/message_size_threshold=512'
else
  ZENOH_CONFIG_OVERRIDE+=';transport/shared_memory/enabled=false'
fi
export ZENOH_CONFIG_OVERRIDE
