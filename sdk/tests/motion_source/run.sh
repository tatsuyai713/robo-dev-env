#!/usr/bin/env bash
# s1/motion_source.hpp with LWRCL Zenoh: motion from a publisher with the resident Zenoh id of the S1 Launcher
# (sdk/tools/robot_units.py resident_id) carries the marker in its gid, one with an ordinary id does not.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
dev=${ROBOT_HOST_WORKSPACE:-$(cd "$here/../../../dev-env" && pwd)}  # paths as the Docker daemon sees them
resident=$(python3 -c "import sys; sys.path.insert(0, '$here/../../tools'); import robot_units; print(robot_units.resident_id())")
docker run --rm -i --network none --pull never -e RESIDENT="$resident" -v "$dev/../sdk/tests/motion_source:/test:ro" \
  -v "$dev/../sdk/robot/s1:/inc/s1:ro" "${MOTION_SOURCE_IMAGE:-robot-dev-lwrcl-native:local}" bash -se <<'TEST'
g++ -std=c++17 -pthread -DZENOHCXX_ZENOHC -I/inc -I/opt/zenoh-libs/include -I/opt/zenoh/include /test/node.cpp \
  -L/opt/zenoh-libs/lib -L/opt/zenoh/lib -llwrcl -lgeometry_msgs -lstd_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp -lzenohc \
  -llwrcl_cdr -o /tmp/node
export LD_LIBRARY_PATH=/opt/zenoh/lib:/opt/zenoh-libs/lib
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
base='mode="peer";scouting/multicast/enabled=false;scouting/gossip/enabled=false'
check() {  # check ID_OVERRIDE EXPECTED
  ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[\"tcp/127.0.0.1:17678\"]" timeout 15 /tmp/node sub >/tmp/sub.log &
  local sub=$!
  sleep .5
  ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[];connect/endpoints=[\"tcp/127.0.0.1:17678\"]$1" timeout 15 /tmp/node pub
  wait "$sub"
  cat /tmp/sub.log
  grep -Eq "$2" /tmp/sub.log || { echo "NG: expected $2" >&2; exit 1; }
}
check ";id=\"$RESIDENT\"" '^resident=[1-9][0-9]* other=0$'
check '' '^resident=0 other=[1-9][0-9]*$'
TEST
