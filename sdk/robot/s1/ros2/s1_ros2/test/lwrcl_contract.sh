#!/usr/bin/env bash
# Run the packet and command part of test_contract.py on the robot's unmodified LWRCL
# program, built for this PC. No hardware, no network. The sources are copied, so this
# also works where Docker cannot bind-mount.
set -euo pipefail
sdk=$(cd "$(dirname "$0")/../../../../.." && pwd)
name=s1-contract-$$
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
docker run -d --name "$name" --network none --pull never --entrypoint sleep \
  robot-dev-lwrcl-native:local 1800 >/dev/null
tar -C "$sdk" --exclude=meshes --exclude=__pycache__ -cf - robot | docker exec -i "$name" sh -c 'mkdir /sdk && tar -C /sdk -xf -'
docker exec -i "$name" bash -se "$@" <<'TEST'
cd /tmp
# RPATH has priority over LD_LIBRARY_PATH, where ROS 2 puts another libzenohc.
compile() {
g++ -std=c++17 -O1 -Wall -Wextra -pthread -DZENOHCXX_ZENOHC -I/sdk/robot/s1 -I/sdk/robot \
  -isystem /opt/zenoh-libs/include -isystem /opt/zenoh/include "$1" \
  -L/opt/zenoh-libs/lib -L/opt/zenoh/lib -Wl,--disable-new-dtags,-rpath,/opt/zenoh-libs/lib:/opt/zenoh/lib \
  -llwrcl -lsensor_msgs -lnav_msgs -ltf2_msgs -lgeometry_msgs -lstd_msgs -lrcl_interfaces -lbuiltin_interfaces -lfixedsized_msgs \
  -lyaml-cpp -lzenohc -llwrcl_cdr -ldl -o "$2"
}
compile /sdk/robot/s1/ros2/s1_ros2/test/telemetry_cdr.cpp test_cdr
./test_cdr
compile /sdk/robot/s1/onboard/main.cpp s1_telemetry
compile /sdk/robot/s1/ros2/s1_ros2/test/resident_motion.cpp resident_motion
set +u
source /opt/ros/jazzy/setup.bash
colcon build --base-paths /sdk/robot/s1/ros2/robomaster_msgs /sdk/robot/s1/ros2/foxglove_msgs \
  /sdk/robot/s1/ros2/fixedsized_msgs >build.log 2>&1 || { cat build.log; exit 1; }
source install/local_setup.bash
# camera/image_yuy2: an LWRCL app and the SIM's rclcpp s1_camera must meet on one Zenoh key.
compile /sdk/robot/s1/ros2/s1_ros2/test/fixedsized_hash.cpp fixedsized_hash
read -r lwrcl_name lwrcl_hash < <(./fixedsized_hash)
ros_hash=$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); print(d["type_hashes"][0]["hash_string"])' \
  install/fixedsized_msgs/share/fixedsized_msgs/msg/FixedImage360pYuy2.json)
echo "LWRCL $lwrcl_name $lwrcl_hash, SIM fixedsized_msgs/msg/FixedImage360pYuy2 $ros_hash"
[[ $lwrcl_name == fixedsized_msgs::msg::dds_::FixedImage360pYuy2_ && $lwrcl_hash == "$ros_hash" ]]
export PYTHONPATH=/sdk/robot/s1/ros2/s1_ros2:$PYTHONPATH PYTHONDONTWRITEBYTECODE=1 S1_ROS_PORT=17699
export S1_ONBOARD_BINARY=/tmp/s1_telemetry S1_RESIDENT_BINARY=/tmp/resident_motion ZENOH_ROUTER_CHECK_ATTEMPTS=-1
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
source /sdk/robot/s1/ros2/zenoh.bash
cd /sdk/robot/s1/ros2/s1_ros2/test
timeout 300 python3 -m unittest -v test_contract
TEST
