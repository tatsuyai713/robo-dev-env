#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
docker run --rm -i --network none --pull never -v "$PWD:/test:ro" robot-dev-lwrcl-native:local bash -se <<'TEST'
g++ -std=c++17 -pthread -DZENOHCXX_ZENOHC -I/opt/zenoh-libs/include -I/opt/zenoh/include /test/peer.cpp \
  -L/opt/zenoh-libs/lib -L/opt/zenoh/lib -llwrcl -lstd_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp -lzenohc -llwrcl_cdr -o /tmp/node
export LD_LIBRARY_PATH=/opt/zenoh/lib:/opt/zenoh-libs/lib
unset ZENOH_ROUTER ZENOH_SESSION_CONFIG_URI
base='mode="peer";scouting/multicast/enabled=false;scouting/gossip/enabled=false'
ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[\"tcp/127.0.0.1:17678\"]" timeout 15 /tmp/node first &
first=$!
sleep .5
ZENOH_CONFIG_OVERRIDE="$base;listen/endpoints=[];connect/endpoints=[\"tcp/127.0.0.1:17678\"]" timeout 15 /tmp/node second
wait "$first"
TEST
