#!/usr/bin/env bash
# Verify the deployed launcher with isolated, routerless LWRCL processes.
set -eu
cd "$(dirname "$0")/../.."
tmp=$(mktemp -d)
network=duck-discovery-$$
trap 'docker network rm "$network" >/dev/null 2>&1 || true; rm -rf "$tmp"' EXIT
image=robot-dev-lwrcl-native:local
opts=(--rm -i --pull never -v "$PWD/sdk:/sdk:ro")
docker run "${opts[@]}" --network none -v "$tmp:/out" \
  -v "$PWD/dev-env/vendor/lwrcl/lwrcl:/src:ro" "$image" bash -se <<'TEST'
mkdir -p "$HOME/.microduck/zenoh/bin"
cd "$HOME/.microduck/zenoh/bin"
# Supply the test's node label from the binary name, as on the device.
sed -e 's/argc!=2/argc!=1/' -e 's/argv\[1\]/argv[0]/' -e 's/=="first"/==".\/first"/' \
  /sdk/tests/zenoh_peer/peer.cpp >/tmp/test.cpp
g++ -std=c++17 -pthread -DZENOHCXX_ZENOHC -I/src/zenoh/lwrcl/include -I/src/common/include \
  -I/opt/zenoh-libs/include -I/opt/zenoh/include /tmp/test.cpp /src/zenoh/lwrcl/src/lwrcl.cpp \
  /src/common/src/common_runtime.cpp -L/opt/zenoh-libs/lib -L/opt/zenoh/lib \
  -lstd_msgs -lrosgraph_msgs -lbuiltin_interfaces -lyaml-cpp -lzenohc -llwrcl_cdr -o first
cp first /out/node
cp first second
peer() { sh /sdk/tools/duck-peer "$@"; }
hash=$(sha256sum first | cut -d' ' -f1)
peer run first "$hash"
if peer run first "$hash"; then exit 1; fi
peer run second "$hash"
sleep 5
for node in first second; do
  grep -E "^$node received=[1-9][0-9]+" "$node.log"
  peer stop "$node"
done
peer run first "$hash"
peer stop first
test ! -f first.pid
TEST

# Each container has its own loopback, so success requires external discovery.
# Present the bridge address as wlan0 (there is no Wi-Fi device in Docker).
docker network create "$network" >/dev/null
remote_peer() {
  docker run "${opts[@]}" --network "$network" -v "$tmp:/out:ro" "$image" bash -se -- "$1" <<'TEST'
mkdir -p "$HOME/.microduck/zenoh/bin"
cd "$HOME/.microduck/zenoh/bin"
cp /out/node "$1"
cat >/tmp/ip <<'IP'
#!/bin/sh
echo '1: eth0: <UP>'
echo '    inet 192.0.2.1/24'
echo '2: wlan0: <UP,MULTICAST>'
echo "    inet $(hostname -I | cut -d' ' -f1)/24"
IP
chmod +x /tmp/ip
PATH="/tmp:$PATH" sh /sdk/tools/duck-peer run "$1" "$(sha256sum "$1" | cut -d' ' -f1)"
sleep 5
grep -E "^$1 received=[1-9][0-9]+" "$1.log"
sh /sdk/tools/duck-peer stop "$1"
TEST
}
remote_peer first &
first=$!
remote_peer second &
second=$!
status=0
wait "$first" || status=1
wait "$second" || status=1
exit "$status"
