#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
../../robot/relay/build io.yaml --target sil --robot s1
dev=${ROBOT_HOST_WORKSPACE:-$(cd ../../../dev-env && pwd)}
# LWRCL_SOURCE_DIR: another LWRCL source tree (its lwrcl/ folder), e.g. an export of the pinned
# submodule commit, to check that this test still builds against it.
lwrcl_src=${LWRCL_SOURCE_DIR:-$dev/vendor/lwrcl/lwrcl}
docker run --rm -i --network none --pull never --ulimit memlock=-1 --shm-size 512m \
  -v "$lwrcl_src:/src:ro" -v "$dev/../sdk:/sdk:ro" \
  -v "$dev/artifacts/bin/yocto/x86_64/bin/onboard_relay:/relay:ro" \
  robot-dev-lwrcl-native:local bash -se <<'TEST'
cd /tmp
# LWRCL's feature profile header and the runtime sources it adds.
lwp=($(bash /sdk/tools/lwrcl-runtime /src /tmp/lwrcl-profile))
common=(-std=c++17 -pthread -I/sdk/robot -I/opt/zenoh-libs/include -I/opt/zenoh/include /sdk/tests/raw_vision/peer.cpp
        -L/opt/zenoh-libs/lib -L/opt/zenoh/lib -lsensor_msgs -lstd_msgs -lrosgraph_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp -llwrcl_cdr)
g++ -DLWRCL_NATIVE_IPC=1 -DPEER_NATIVE_SIDE=1 -I/src/native/include "${lwp[@]}" -I/src/common/include /src/native/src/lwrcl.cpp \
    /src/common/src/common_runtime.cpp /tmp/lwrcl-profile/lwrcl_extra.cpp /sdk/robot/fixedsized_msgs/msg/FixedImage360pYuy2.cpp -lfixedsized_msgs /sdk/robot/s1/vision/model.cpp "${common[@]}" -o detector &
compiler=$!
g++ -DZENOHCXX_ZENOHC "${common[@]}" -llwrcl -lzenohc -o camera
wait "$compiler"
export LD_LIBRARY_PATH=/opt/zenoh/lib:/opt/zenoh-libs/lib LWRCL_IPC_DIR=/tmp/local ROS_DOMAIN_ID=13
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
base='mode="peer";scouting/multicast/enabled=false;scouting/gossip/enabled=false;transport/shared_memory/enabled=true;transport/shared_memory/mode="init";transport/shared_memory/transport_optimization/enabled=true;transport/shared_memory/transport_optimization/pool_size=6291456;transport/shared_memory/transport_optimization/message_size_threshold=1'
ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[\"tcp/127.0.0.1:17678\"]" timeout -k 2 15 /relay &
relay=$!
sleep 1
timeout 10 ./detector &
consumer=$!
ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[];connect/endpoints=[\"tcp/127.0.0.1:17678\"]" timeout 10 ./camera
wait "$consumer"
kill -INT "$relay"
wait "$relay"
TEST
