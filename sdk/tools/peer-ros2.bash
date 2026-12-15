# Source in a separate ROS 2 terminal to discover onboard Zenoh peers.
case ${1:-} in
  s1) export ROS_DOMAIN_ID=78 ;;
  duck) export ROS_DOMAIN_ID=0 ;;
  *) echo 'Usage: source peer-ros2.bash s1|duck' >&2; return 2 ;;
esac
source "/opt/ros/${ROS_DISTRO:-jazzy}/setup.bash" || return 1
export RMW_IMPLEMENTATION=rmw_zenoh_cpp ZENOH_ROUTER_CHECK_ATTEMPTS=-1
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
export ZENOH_CONFIG_OVERRIDE='mode="peer";scouting/multicast/enabled=true;scouting/multicast/interface="auto";listen/endpoints=["tcp/0.0.0.0:0"];connect/endpoints=[]'
# Docker and WSL NAT may not forward multicast. Connect from the PC in that case.
if [[ -n ${ROBOT_ZENOH_PEER:-} ]]; then
  [[ $ROBOT_ZENOH_PEER =~ ^[a-zA-Z0-9.-]+:[0-9]{1,5}$ ]] || { echo "Expected ROBOT_ZENOH_PEER=HOST:PORT" >&2; return 2; }
  export ZENOH_CONFIG_OVERRIDE="mode=\"peer\";scouting/multicast/enabled=false;listen/endpoints=[];connect/endpoints=[\"tcp/$ROBOT_ZENOH_PEER\"]"
fi
