#!/usr/bin/env bash
# Compare normal and zero-copy image publishing without hardware or network.
# The sources are copied, so this also works where Docker cannot bind-mount.
set -euo pipefail
sdk=$(cd "$(dirname "$0")/../.." && pwd)
name=zero-copy-test-$$
trap 'docker rm -f "$name" >/dev/null 2>&1 || true' EXIT
docker run -d --name "$name" --network none --pull never --ulimit memlock=-1 --shm-size 512m \
  robot-dev-lwrcl-native:local sleep 1800 >/dev/null
tar -C "$sdk" -cf - robot/zero_copy.hpp tests/zero_copy | docker exec -i "$name" sh -c 'mkdir /sdk && tar -C /sdk -xf -'
docker exec -i "$name" bash -se <<'TEST'
cd /tmp
g++ -std=c++17 -O2 -Wall -Wextra -pthread -DZENOHCXX_ZENOHC -I/sdk/robot -isystem /opt/zenoh-libs/include \
  -isystem /opt/zenoh/include /sdk/tests/zero_copy/probe.cpp -L/opt/zenoh-libs/lib -L/opt/zenoh/lib \
  -llwrcl -lsensor_msgs -lstd_msgs -lbuiltin_interfaces -lyaml-cpp -lzenohc -llwrcl_cdr -o probe
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
export LD_LIBRARY_PATH=/opt/zenoh/lib:/opt/zenoh-libs/lib
probe() { ZENOH_CONFIG_OVERRIDE=$config timeout 60 ./probe "$@"; }
peers='mode="peer";scouting/multicast/enabled=false;scouting/gossip/enabled=false'
listen="$peers;listen/endpoints=[\"tcp/127.0.0.1:17690\"]"
connect="$peers;listen/endpoints=[];connect/endpoints=[\"tcp/127.0.0.1:17690\"]"
shm() { # MODE POOL THRESHOLD, the S1 camera uses init 6291456 1
  echo "transport/shared_memory/enabled=true;transport/shared_memory/mode=\"$1\";transport/shared_memory/transport_optimization/enabled=true;transport/shared_memory/transport_optimization/pool_size=$2;transport/shared_memory/transport_optimization/message_size_threshold=$3"
}
off='transport/shared_memory/enabled=false'
fail=0
want() { grep -Eq "$1" "$2" || { echo "FAIL: expected $1"; fail=1; }; }
config=$off
probe cdr
probe pattern base

# case LABEL PUBLISHER SUBSCRIBER PUB_SHM SUB_SHM [HOLD]
case_() {
  echo "== $1"
  config="$listen;$4"
  probe pub "$2" image 8 base >pub.log 2>&1 & pub=$!
  sleep 1
  if [[ $3 == rclpy ]]; then
    (unset LD_LIBRARY_PATH; set +eu; source /opt/ros/jazzy/setup.bash
     RMW_IMPLEMENTATION=rmw_zenoh_cpp ZENOH_ROUTER_CHECK_ATTEMPTS=-1 ZENOH_CONFIG_OVERRIDE="$connect;$5" \
       timeout 60 python3 /sdk/tests/zero_copy/probe.py /zc/image 12 base) >sub.log 2>&1 || true
  else
    config="$connect;$5"
    probe "$3" image 12 base ${6:-} >sub.log 2>&1 || true
  fi
  wait "$pub" || fail=1
  cat pub.log sub.log
  want 'matched=1 sent=240' pub.log
  want 'got=240 bad=0 lost=0' sub.log
}
# The first frame may use the heap: the provider starts on first use.
s1=$(shm init 6291456 1)
app=$(shm init 1048576 1)
for kind in before after; do
  case_ "LWRCL to LWRCL, $kind" $kind sub "$s1" "$app"
  case_ "LWRCL to view, $kind" $kind view "$s1" "$app"
  want ' shm=(239|240) ' sub.log
  case_ "LWRCL to rclpy, $kind" $kind rclpy "$s1" "$app"
  want 'mapped_segments=[1-9]' sub.log
  # One node in the graph: the publisher belongs to the LWRCL node.
  want "graph=\[\('/zc', 'probe_pub', 'sensor_msgs/msg/Image', 5\)\] nodes=\[\('probe_pub', '/zc'\)\]" sub.log
  if [[ $kind == after ]]; then want 'direct_shm=(239|240) ' pub.log; fi
done
case_ 'receiver holds 2 frames' after view "$s1" "$app" 2
want 'direct_shm=(239|240) ' pub.log
case_ 'pool exhausted, receiver holds 10 frames' after view "$s1" "$app" 10
want 'direct_shm=([0-9]|[0-9][0-9]|1[0-9][0-9]|2[0-2][0-9]) ' pub.log
case_ 'pool smaller than a frame' after sub "$(shm init 1048576 1)" "$app"
want 'direct_shm=0 ' pub.log
case_ 'pool created on first use' after view "$(shm lazy 6291456 1)" "$app"
want 'direct_shm=2[0-9][0-9] ' pub.log
case_ 'sender SHM off' after sub "$off" "$app"
want 'direct_shm=0 ' pub.log
case_ 'receiver SHM off' after view "$s1" "$off"
want ' shm=0 ' sub.log
exit "$fail"
TEST
