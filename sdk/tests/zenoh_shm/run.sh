#!/usr/bin/env bash
# Two isolated containers with the project's own Zenoh configuration. No running service is used.
# Same container: shared memory. Other container: TCP. No message may be lost or altered.
set -euo pipefail
cd "$(dirname "$0")/../../.."
image=${1:-robot-dev-ros:jazzy}
id=zenoh-shm-$$
trap 'docker rm -f "$id-router" "$id-a" "$id-b" >/dev/null 2>&1 || true; docker network rm "$id" >/dev/null' EXIT
docker network create "$id" >/dev/null
create() {
  docker create --name "$id-$1" --network "$id" --network-alias "$1" --pull never --user 1000:1000 \
    --shm-size 512m --ulimit memlock=-1 -e HOME=/tmp -e RUST_LOG=error -e RMW_IMPLEMENTATION=rmw_zenoh_cpp \
    -e ZENOH_SESSION_CONFIG_URI=/zenoh-session.json5 -e ZENOH_ROUTER_CONFIG_URI=/zenoh-router.json5 \
    "$image" "${@:2}" >/dev/null
  for file in dev-env/config/{session,zenoh-session,zenoh-router}.json5 sdk/tests/zenoh_shm/probe.py; do
    docker cp -q "$file" "$id-$1:/"
  done
  docker start "$id-$1" >/dev/null
}
create router ros2 run rmw_zenoh_cpp rmw_zenohd
create a sleep 300
create b sleep 300
sleep 2
probe() {
  local container=$1
  shift
  docker exec "$id-$container" bash -c 'source /opt/ros/jazzy/setup.bash; exec python3 /probe.py "$@"' bash "$@"
}
expect() {
  echo "$1: $2"
  [[ $2 =~ $3 ]] || { echo "FAIL: expected $3" >&2; exit 1; }
}
out=$(mktemp -d)
for size in 1000 345600 1382400; do
  probe a sub /shm/image "$size" 9 >"$out/same" &
  same=$!
  probe b sub /shm/image "$size" 9 >"$out/cross" &
  cross=$!
  sleep 2
  probe a pub /shm/image "$size" 5 >"$out/pub"
  wait "$same"
  wait "$cross"
  expect "$size bytes, same container" "$(<"$out/same")" '^got=1[0-9][0-9] bad=0 lost=0 maps=1 '
  expect "$size bytes, other container" "$(<"$out/cross")" '^got=1[0-9][0-9] bad=0 lost=0 maps=0 '
done
# Every receiver locks the pool of every sender.
probe a sub /shm/many%d 345600 10 8 >"$out/many" &
many=$!
sleep 2
for i in {0..7}; do probe a pub "/shm/many$i" 345600 5 >/dev/null & done
wait "$many"
expect '8 senders' "$(<"$out/many")" '^senders=8 min=1[0-9][0-9] maps=8'
# A killed process must not disturb the next one.
probe a pub /shm/kill 345600 60 >/dev/null 2>&1 &
sleep 3
docker exec "$id-a" pkill -9 -f '[p]robe.py pub /shm/kill' || true
probe a sub /shm/again 345600 7 >"$out/again" &
again=$!
sleep 2
probe a pub /shm/again 345600 3 >/dev/null
wait "$again"
expect 'after SIGKILL' "$(<"$out/again")" '^got=[0-9]+ bad=0 lost=0 maps=1 '
# Root uses the TCP client configuration because the user cannot open its segments.
root() {
  docker exec -u 0 -e ZENOH_SESSION_CONFIG_URI=/session.json5 "$id-a" \
    bash -c 'source /opt/ros/jazzy/setup.bash; exec python3 /probe.py "$@"' bash "$@"
}
root pub /shm/root 345600 8 >/dev/null &
sleep 2
expect 'root to user' "$(probe a sub /shm/root 345600 4)" '^got=[0-9]+ bad=0 lost=0 maps=0 '
wait
rm -r "$out"
echo 'PASS: shared memory inside a container, TCP between containers, no loss'
