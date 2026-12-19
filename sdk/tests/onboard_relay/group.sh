#!/usr/bin/env bash
# io.yaml runtime.ipc_group: two relays with disjoint routes share one Native domain.
set -euo pipefail
cd "$(dirname "$0")"
root=$(cd ../../.. && pwd)
dev=${ROBOT_HOST_WORKSPACE:-$root/dev-env}
# LWRCL_SOURCE_DIR: another LWRCL source tree (its lwrcl/ folder), e.g. an export of the pinned
# submodule commit, to check that this test still builds against it.
lwrcl_src=${LWRCL_SOURCE_DIR:-$dev/vendor/lwrcl/lwrcl}
work=$(mktemp -d "$root/dev-env/artifacts/relay-group-XXXXXXXX")
trap 'rm -rf "$work"' EXIT
ports=$(sed '/^relay:/,$d' io.yaml)
build() {
  printf '%s\nrelay: {%s}\nruntime: {ipc_group: pair}\n' "$ports" "$2" >"$work/$1.yaml"
  ../../robot/relay/build "$work/$1.yaml" --target sil --robot s1 --contract "$(printf %064d 1)"
  cp "$root/dev-env/artifacts/bin/yocto/x86_64/bin/onboard_relay" "$work/$1"
}
build first 'native_to_zenoh: [raw]'
build second 'zenoh_to_native: [imu]'
# The relay of an app outside the group. It must not join the shared domain.
../../robot/relay/build io.yaml --target sil --robot s1 --contract "$(printf %064d 1)"
cp "$root/dev-env/artifacts/bin/yocto/x86_64/bin/onboard_relay" "$work/plain"
docker run --rm -i --pull never --network none -v "$lwrcl_src:/src:ro" \
  -v "$dev/../sdk/robot/relay:/source:ro" \
  -v "$dev/../sdk/tests/onboard_relay:/test:ro" \
  -v "$dev/../sdk/tools/lwrcl-runtime:/lwrcl-runtime:ro" \
  -v "$dev/artifacts/${work##*/}:/relays:ro" \
  robot-dev-lwrcl-native:local bash -se <<'TEST'
# LWRCL's feature profile header and the runtime sources it adds.
lwp=($(bash /lwrcl-runtime /src /tmp/lwrcl-profile))
libs=(-L/opt/zenoh-libs/lib -L/opt/zenoh/lib -lsensor_msgs -lgeometry_msgs -lstd_msgs -lrosgraph_msgs
      -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp -llwrcl_cdr)
g++ -std=c++17 -pthread -I/source -DLWRCL_NATIVE_IPC=1 -DPEER_NATIVE_SIDE=1 -I/src/native/include "${lwp[@]}" -I/src/common/include \
  -I/opt/zenoh-libs/include -I/opt/zenoh/include /src/native/src/lwrcl.cpp /src/common/src/common_runtime.cpp /tmp/lwrcl-profile/lwrcl_extra.cpp \
  /test/peer.cpp "${libs[@]}" -o /tmp/native &
compiler=$!
g++ -std=c++17 -pthread -DZENOHCXX_ZENOHC -I/source -I/opt/zenoh-libs/include -I/opt/zenoh/include /test/peer.cpp \
  "${libs[@]}" -llwrcl -lzenohc -o /tmp/zenoh
wait "$compiler"
export LD_LIBRARY_PATH=/opt/zenoh/lib:/opt/zenoh-libs/lib LWRCL_IPC_DIR=/tmp/local ROS_DOMAIN_ID=13
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
base='mode="peer";scouting/multicast/enabled=false;scouting/gossip/enabled=false'
relay() { ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[\"tcp/127.0.0.1:$2\"]" exec timeout -k 2 "${3:-20}" "/relays/$1"; }
rejected() {
  if (relay "$1" 17690 2) >/tmp/rejected.log 2>&1 || ! grep -q "$2" /tmp/rejected.log; then
    cat /tmp/rejected.log
    exit 1
  fi
}
relay first 17678 &
first=$!
relay second 17679 &
second=$!
sleep .5
kill -0 "$first" "$second"
rejected first 'IPC group pair: another app already relays /sim/peer/first'
rejected second 'IPC group pair: another app already relays /sim/imu'
rejected plain 'relay lock already held'
timeout 10 /tmp/native &
local_pid=$!
ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[];connect/endpoints=[\"tcp/127.0.0.1:17678\",\"tcp/127.0.0.1:17679\"]" \
  timeout 10 /tmp/zenoh
wait "$local_pid"
kill -INT "$first" "$second"
wait "$first" "$second"
# A route is free again once its relay has exited. A plain relay excludes group relays.
relay plain 17678 5 &
plain=$!
sleep .5
rejected first 'relay lock already held'
kill -INT "$plain"
wait "$plain"
echo 'ipc-group OK'
TEST
