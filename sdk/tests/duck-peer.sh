#!/usr/bin/env bash
# Verify the deployed launcher with isolated, routerless LWRCL processes.
# Sources are copied, so this also works where Docker cannot bind-mount.
set -eu
cd "$(dirname "$0")/../.."
tmp=$(mktemp -d)
network=duck-discovery-$$
prefix=duck-peer-$$
cleanup() {
  for part in local low first second; do docker rm -f "$prefix-$part" >/dev/null 2>&1 || true; done
  docker network rm "$network" >/dev/null 2>&1 || true
  rm -rf "$tmp"
}
trap cleanup EXIT
image=robot-dev-lwrcl-native:local
# create PART MEMLOCK NETWORK
create() {
  docker run -d --name "$prefix-$1" --pull never --ulimit "memlock=$2" --network "$3" "$image" sleep 600 >/dev/null
  tar -cf - sdk/tools/duck-peer sdk/tools/lwrcl-runtime sdk/tests/zenoh_peer/peer.cpp | docker exec -i "$prefix-$1" tar -C / -xf -
}
create local -1:-1 none
docker exec "$prefix-local" mkdir /src
tar -C dev-env/vendor/lwrcl/lwrcl -cf - zenoh/lwrcl common | docker exec -i "$prefix-local" tar -C /src -xf -
docker exec -i "$prefix-local" bash -se <<'TEST'
echo 123456789012345678901234567890ab >/etc/machine-id
mkdir -p "$HOME/.microduck/zenoh/bin"
cd "$HOME/.microduck/zenoh/bin"
# Supply the test's node label from the binary name, as on the device. Messages
# must exceed the shared memory threshold.
sed -e 's/argc!=2/argc!=1/' -e 's/argv\[1\]/argv[0]/' -e 's/=="first"/==".\/first"/' \
  -e "s/message.data = name;/message.data = name+std::string(4096,'x');/" \
  -e "s/msg->data == other/msg->data == other+std::string(4096,'x')/" \
  /sdk/tests/zenoh_peer/peer.cpp >/tmp/test.cpp
[ "$(grep -c '4096' /tmp/test.cpp)" = 2 ]
# LWRCL's feature profile header and the runtime sources it adds.
lwp=($(bash /sdk/tools/lwrcl-runtime /src /tmp/lwrcl-profile))
g++ -DDUCK_ACL_TEST -std=c++17 -pthread -DZENOHCXX_ZENOHC -I/src/zenoh/lwrcl/include "${lwp[@]}" -I/src/common/include \
  -I/opt/zenoh-libs/include -I/opt/zenoh/include /tmp/test.cpp /src/zenoh/lwrcl/src/lwrcl.cpp \
  /src/common/src/common_runtime.cpp /tmp/lwrcl-profile/lwrcl_extra.cpp -L/opt/zenoh-libs/lib -L/opt/zenoh/lib \
  -lstd_msgs -lrosgraph_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp -lzenohc -llwrcl_cdr -o first
cp first second
# Two apps on one robot. The soft limit must be raised by the launcher.
pair() { # on|off
  (ulimit -S -l 64; export DUCK_PEER_ROLE=bridge; exec sh /sdk/tools/duck-peer ./first) >first.log 2>&1 &
  first=$!
  (ulimit -S -l 64; exec sh /sdk/tools/duck-peer ./second) >second.log 2>&1 &
  second=$!
  sleep 3
  for pid in "$first" "$second"; do
    pools=$(grep -c '/dev/shm/.*zenoh' "/proc/$pid/maps" || :)
    echo "shared memory $1: mapped segments=$pools"
    if [ "$1" = on ]; then [ "$pools" -gt 0 ]; else [ "$pools" = 0 ]; fi
  done
  wait "$first"
  wait "$second"
  for node in first second; do
    grep -Ex "^$node commands=[1-9][0-9]*" "$node.log"
    grep -x "Zenoh shared memory: $1.*" "$node.log"
    # 100 messages at 25 Hz. Silent loss would leave only a few.
    grep -E "^$node received=([7-9][0-9]|100)$" "$node.log"
  done
}
pair on
chmod 555 /dev/shm
useradd -m plain
cp first /home/plain/first
cp first /home/plain/second
chown -R plain /home/plain
cd /home/plain
su plain -s /bin/sh -c '(DUCK_PEER_ROLE=bridge sh /sdk/tools/duck-peer ./first & sh /sdk/tools/duck-peer ./second; wait)' >plain.log 2>&1
[ "$(grep -cx 'Zenoh shared memory: off (/dev/shm is not writable)' plain.log)" = 2 ]
[ "$(grep -cE '^(first|second) received=([7-9][0-9]|100)$' plain.log)" = 2 ]
grep -E 'shared memory|received' plain.log
TEST
docker cp "$prefix-local:/root/.microduck/zenoh/bin/first" "$tmp/node"

# A hard limit below 16 MiB must select TCP instead of losing messages.
create low 8388608:8388608 none
docker cp "$tmp/node" "$prefix-low:/tmp/first" >/dev/null
docker exec -i "$prefix-low" bash -se <<'TEST'
echo 123456789012345678901234567890ab >/etc/machine-id
cd /tmp
cp first second
DUCK_PEER_ROLE=bridge sh /sdk/tools/duck-peer ./first >first.log 2>&1 &
first=$!
sh /sdk/tools/duck-peer ./second >second.log 2>&1
wait "$first"
for node in first second; do
  grep -x 'Zenoh shared memory: off (locked memory limit 8192 KiB, need 16384)' "$node.log"
  grep -E "^$node received=([7-9][0-9]|100)$" "$node.log"
done
TEST

# Each container has its own loopback, so success requires external discovery.
# Present the bridge address as wlan0 (there is no Wi-Fi device in Docker).
docker network create "$network" >/dev/null
for node in first second; do
  create "$node" -1:-1 "$network"
  docker cp "$tmp/node" "$prefix-$node:/tmp/$node" >/dev/null
done
remote_peer() {
  docker exec -i "$prefix-$1" bash -se -- "$1" <<'TEST'
echo 123456789012345678901234567890ab >/etc/machine-id
mkdir /tmp/bin
cat >/tmp/bin/ip <<'IP'
#!/bin/sh
echo '1: eth0: <UP>'
echo '    inet 192.0.2.1/24'
echo '2: wlan0: <UP,MULTICAST>'
echo "    inet $(hostname -I | cut -d' ' -f1)/24"
IP
chmod +x /tmp/bin/ip
cd /tmp
DUCK_PEER_ROLE=bridge PATH="/tmp/bin:$PATH" sh /sdk/tools/duck-peer "./$1" >"$1.log" 2>&1 || { cat "$1.log"; exit 1; }
grep -x "$1 commands=0" "$1.log"
grep -E "^$1 received=[1-9][0-9]+" "$1.log"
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
