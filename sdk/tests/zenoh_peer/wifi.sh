#!/usr/bin/env bash
# Two hosts on a Docker bridge. No preconfigured peers or router.
set -euo pipefail
cd "$(dirname "$0")/../.."
net=s1-scout-$$
dir=$(mktemp -d)
trap 'docker network rm "$net" >/dev/null; rm -rf "$dir"' EXIT
docker network create "$net" >/dev/null
image=robot-dev-lwrcl-native:local
run=(docker run --rm --pull never --network "$net" -v "$PWD:/sdk:ro" -v "$dir:/test")
"${run[@]}" "$image" g++ -std=c++17 -pthread -DZENOHCXX_ZENOHC -I/opt/zenoh-libs/include -I/opt/zenoh/include /sdk/tests/zenoh_peer/peer.cpp \
  -L/opt/zenoh-libs/lib -L/opt/zenoh/lib -llwrcl -lstd_msgs -lbuiltin_interfaces -lyaml-cpp -lzenohc -llwrcl_cdr -o /test/node
peer(){
  "${run[@]}" --network-alias "$1" "$image" bash -ec '
    export ROS_DOMAIN_ID=78 LD_LIBRARY_PATH=/opt/zenoh/lib:/opt/zenoh-libs/lib
    unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
    ZENOH_CONFIG_OVERRIDE=$(PYTHONPATH=/sdk/tools python3 -B -c "from s1_project_device import config; import socket; print(config(17678, [], socket.gethostbyname(socket.gethostname())))")
    export ZENOH_CONFIG_OVERRIDE
    timeout 20 /test/node "$1"
  ' bash "$1"
}
docker run --rm --network "$net" --pull never -v "$PWD:/sdk:ro" --entrypoint timeout robot-dev-desktop:kde -k 3 15 bash -ec 'source /sdk/tools/peer-ros2.bash s1; ros2 topic echo /peer/first std_msgs/msg/String --once' >"$dir/echo" &
ros=$!
docker run --rm --network "$net" --pull never -v "$PWD:/sdk:ro" --entrypoint timeout robot-dev-desktop:kde -k 3 15 /sdk/s1 topic list -t >"$dir/topics" &
topics=$!
docker run --rm --network "$net" --pull never -v "$PWD:/sdk:ro" --entrypoint timeout robot-dev-desktop:kde -k 3 15 bash -ec 'source /sdk/tools/peer-ros2.bash s1; ros2 node list --no-daemon --spin-time 2' >"$dir/nodes" &
nodes=$!
sleep 1
peer first &
pid=$!
rc=0
peer second &
other=$!
sleep 1
docker run --rm --network "$net" --pull never -e ROBOT_ZENOH_PEER=first:17678 -v "$PWD:/sdk:ro" --entrypoint timeout robot-dev-desktop:kde -k 3 12 /sdk/s1 topic echo /peer/first std_msgs/msg/String --once >"$dir/direct" || rc=1
wait "$other" || rc=1
wait "$pid" || rc=1
wait "$ros" || rc=1
wait "$topics" || rc=1
wait "$nodes" || rc=1
cat "$dir/echo" "$dir/topics" "$dir/nodes" "$dir/direct"
grep -q '/first' "$dir/nodes"
grep -q 'data: first' "$dir/direct"
grep -q 'data: first' "$dir/echo"
grep -q '/peer/first' "$dir/topics"
exit "$rc"
