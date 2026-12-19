#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
spec=io.yaml
options=()
if [[ ${S1_SIGNED_SIL:-0} == 1 ]]; then
  spec=$(mktemp)
  trap 'rm -f "$spec"' EXIT
  cat io.yaml >"$spec"
  echo 'relay_auth: hmac-sha256' >>"$spec"
  dev=${ROBOT_HOST_WORKSPACE:-$(cd ../../../dev-env && pwd)}
  options=(-e SIGNED_TEST=1 -v "$dev/../sdk/robot/s1:/s1:ro" -v "$dev/artifacts/mbedtls-s1/include:/mbed:ro"
           -v "$dev/artifacts/ci/s1-safety/library:/crypto:ro")
fi
../../robot/relay/build "$spec" --target sil --robot s1 --contract "$(printf %064d 1)"
root=$(cd ../../.. && pwd)
dev=${ROBOT_HOST_WORKSPACE:-$root/dev-env}
# LWRCL_SOURCE_DIR: another LWRCL source tree (its lwrcl/ folder), e.g. an export of the pinned
# submodule commit, to check that this test still builds against it.
lwrcl_src=${LWRCL_SOURCE_DIR:-$dev/vendor/lwrcl/lwrcl}
docker run "${options[@]}" --rm -i --pull never --network none -v "$lwrcl_src:/src:ro" \
  -v "$dev/../sdk/robot/relay:/source:ro" \
  -v "$dev/../sdk/tests/onboard_relay:/test:ro" \
  -v "$dev/../sdk/tools/lwrcl-runtime:/lwrcl-runtime:ro" \
  -v "$dev/artifacts/bin/yocto/x86_64/bin/onboard_relay:/relay:ro" \
  robot-dev-lwrcl-native:local bash -se <<'TEST'
# LWRCL's feature profile header and the runtime sources it adds.
lwp=($(bash /lwrcl-runtime /src /tmp/lwrcl-profile))
common=(-std=c++17 -pthread -I/source -I/opt/zenoh-libs/include -I/opt/zenoh/include /test/peer.cpp
        -L/opt/zenoh-libs/lib -L/opt/zenoh/lib -lsensor_msgs -lgeometry_msgs -lstd_msgs -lrosgraph_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp -llwrcl_cdr)
if [[ ${SIGNED_TEST:-0} == 1 ]]; then
  mkdir -p /data/s1-launcher
  head -c 32 /dev/urandom >/data/s1-launcher/telemetry.key
  common+=(-DSIGNED_TEST -I/mbed -I/s1 /crypto/libmbedcrypto.a -lnav_msgs -ltf2_msgs)
fi
mkdir -p /tmp/bin /tmp/lib
cp /relay /tmp/lib/onboard_relay
g++ -std=c++17 -pthread -DRELAY_TEST_SECCOMP -DROBOT_RELAY_CONTRACT=\"$(printf %064d 1)\" -c /source/supervise.cpp -o /tmp/supervise.o
(
  cd /tmp
  g++ -std=c++17 -pthread -I/source -DLWRCL_NATIVE_IPC=1 -DPEER_NATIVE_SIDE=1 -I/src/native/include "${lwp[@]}" -I/src/common/include \
    -I/opt/zenoh-libs/include -I/opt/zenoh/include -c /src/native/src/lwrcl.cpp \
    /src/common/src/common_runtime.cpp /tmp/lwrcl-profile/lwrcl_extra.cpp /test/peer.cpp
  link=(-pthread lwrcl.o common_runtime.o lwrcl_extra.o peer.o -L/opt/zenoh-libs/lib -L/opt/zenoh/lib
        -lsensor_msgs -lgeometry_msgs -lstd_msgs -lrosgraph_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp -llwrcl_cdr)
  g++ "${link[@]}" -o /tmp/native
  g++ "${link[@]}" /tmp/supervise.o -Wl,--wrap=main -o /tmp/bin/native
) &
compiler=$!
g++ -DZENOHCXX_ZENOHC "${common[@]}" -llwrcl -lzenohc -o /tmp/zenoh
wait "$compiler"
export LD_LIBRARY_PATH=/opt/zenoh/lib:/opt/zenoh-libs/lib LWRCL_IPC_DIR=/tmp/local ROS_DOMAIN_ID=13
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
base='mode="peer";scouting/multicast/enabled=false;scouting/gossip/enabled=false'
ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[\"tcp/127.0.0.1:17678\"]" timeout -k 2 15 /relay &
relay=$!
sleep .5
if timeout 2 /relay >/tmp/duplicate.log 2>&1 || ! grep -q 'relay lock already held' /tmp/duplicate.log; then
    cat /tmp/duplicate.log
    exit 1
fi
timeout 10 /tmp/native &
local_pid=$!
ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[];connect/endpoints=[\"tcp/127.0.0.1:17678\"]" timeout 10 /tmp/zenoh
wait "$local_pid"
kill -INT "$relay"
wait "$relay"
# The packaged Native process starts its own relay. The Zenoh peer uses TCP loopback.
ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[\"tcp/127.0.0.1:17679\"]" timeout -k 2 15 /tmp/bin/native &
wrapped=$!
sleep .5
ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[];connect/endpoints=[\"tcp/127.0.0.1:17679\"]" timeout 10 /tmp/zenoh
wait "$wrapped"
g++ -std=c++17 -pthread /source/supervise.cpp /test/supervised.cpp -Wl,--wrap=main -o /tmp/bin/mismatch
if timeout 10 /tmp/bin/mismatch; then exit 1; else test "$?" = 70; fi
g++ -std=c++17 -pthread /tmp/supervise.o /test/supervised.cpp -Wl,--wrap=main -o /tmp/bin/app
ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[]" timeout -k 2 35 python3 /test/supervised.py
TEST
