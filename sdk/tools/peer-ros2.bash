# Source in a separate ROS 2 terminal to discover onboard Zenoh peers.
case ${1:-} in
  s1|duck) ;;
  *) echo 'Usage: source peer-ros2.bash s1|duck' >&2; return 2 ;;
esac
unset ROS_DOMAIN_ID ZENOH_CONNECT
source "/opt/ros/${ROS_DISTRO:-jazzy}/setup.bash" || return 1
export RMW_IMPLEMENTATION=rmw_zenoh_cpp ZENOH_ROUTER_CHECK_ATTEMPTS=-1
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
if [[ -z ${ROBOT_ZENOH_PEER:-} ]]; then
    ZENOH_CONFIG_OVERRIDE=$(python3 -B "$(dirname "${BASH_SOURCE[0]}")/../robot/s1/wifi/units.py" peers "--$1" "${S1_PEER_SNAPSHOT:---watch}") || return 1
    export ZENOH_CONFIG_OVERRIDE
    return 0
fi
# Docker and WSL NAT may not forward multicast. Connect from the PC in that case.
if [[ -n ${ROBOT_ZENOH_PEER:-} ]]; then
  [[ $ROBOT_ZENOH_PEER =~ ^[a-zA-Z0-9.-]+:[0-9]{1,5}$ ]] || { echo "Expected ROBOT_ZENOH_PEER=HOST:PORT" >&2; return 2; }
  export ZENOH_CONFIG_OVERRIDE="mode=\"peer\";scouting/multicast/enabled=false;listen/endpoints=[];connect/endpoints=[\"tcp/$ROBOT_ZENOH_PEER\"]"
fi
