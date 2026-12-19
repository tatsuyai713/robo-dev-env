#!/usr/bin/env bash
# Generic and serialized topics between LWRCL (Zenoh) and real ROS 2 (rmw_zenoh_cpp) on a private
# router:
#  - an LWRCL create_generic_publisher("std_msgs/msg/String") is read by ros2 topic echo (started
#    first: the generic publisher takes the type hash from the subscriber it finds in the graph);
#  - ros2 topic pub reaches an LWRCL create_generic_subscription and an LWRCL
#    create_subscription<String> whose callback takes the SerializedMessage.
# Called by run.sh with LWRCL_SOURCE_DIR, CONFORMANCE_TYPES, CONFORMANCE_CDR, CXX, CONFORMANCE_DOMAIN,
# CONFORMANCE_WORK (also runnable alone). Ports 25000-25999.
set -euo pipefail
lwrcl=${LWRCL_SOURCE_DIR:?}
types=${CONFORMANCE_TYPES:-/opt/zenoh-libs}
cdr=${CONFORMANCE_CDR:-/opt/zenoh}
cxx=${CXX:-c++}
domain=${CONFORMANCE_DOMAIN:-$(( 150 + $$ % 70 ))}
work=$(mktemp -d "${CONFORMANCE_WORK:-/tmp}/interop-generic.XXXXXX")
# LWRCL's feature profile header and the runtime sources it adds (sdk/tools/lwrcl-runtime).
lwrcl_flags=($("$(dirname "${BASH_SOURCE[0]}")/../../tools/lwrcl-runtime" "$lwrcl" "$work/lwrcl-profile"))
[[ -x /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd ]] || { echo "OK: generic interop skipped (no rmw_zenoh_cpp)"; exit 0; }

cat >"$work/node.cpp" <<'CPP'
#include "rclcpp/rclcpp.hpp"
#include "rclcpp/serialization.hpp"
#include "std_msgs/msg/string.hpp"
#include <atomic>
#include <cstdio>
#include <cstring>
using String = std_msgs::msg::String;
static std::string decode(const rclcpp::SerializedMessage &serialized)
{
  rclcpp::Serialization<String> serialization;
  String out;
  serialization.deserialize_message(&serialized, &out);
  return out.data;
}
int main(int argc, char **argv)
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("lwrcl_generic", "/interop_g");
  if (argc > 1 && std::strcmp(argv[1], "pub") == 0)
  {
    auto pub = node->create_generic_publisher("/interop_g/out", "std_msgs/msg/String", rclcpp::QoS(10));
    rclcpp::Serialization<String> serialization;
    int count = 0;
    auto timer = node->create_wall_timer(std::chrono::milliseconds(100), [&] {
      String msg;
      msg.data = "lwrcl generic " + std::to_string(count++);
      rclcpp::SerializedMessage serialized;
      serialization.serialize_message(&msg, &serialized);
      pub->publish(serialized);
    });
    auto stop = node->create_wall_timer(std::chrono::seconds(40), [] { rclcpp::shutdown(); });
    rclcpp::spin(node);
    return 0;
  }
  std::atomic<bool> generic{false}, serialized{false};
  auto generic_sub = node->create_generic_subscription(
      "/interop_g/in", "std_msgs/msg/String", rclcpp::QoS(10),
      [&](std::shared_ptr<const rclcpp::SerializedMessage> msg) {
        if (!generic.exchange(true)) { std::printf("GENERIC: %s\n", decode(*msg).c_str()); std::fflush(stdout); }
      });
  auto typed_sub = node->create_subscription<String>(
      "/interop_g/in", 10, [&](std::shared_ptr<const rclcpp::SerializedMessage> msg) {
        if (!serialized.exchange(true)) { std::printf("SERIALIZED: %s\n", decode(*msg).c_str()); std::fflush(stdout); }
      });
  auto check = node->create_wall_timer(std::chrono::milliseconds(50), [&] {
    if (generic && serialized) rclcpp::shutdown();
  });
  auto stop = node->create_wall_timer(std::chrono::seconds(40), [] { rclcpp::shutdown(); });
  rclcpp::spin(node);
  return 0;
}
CPP
t=$lwrcl/zenoh/lwrcl
if ! "$cxx" -std=c++17 -O1 -pthread -DZENOHCXX_ZENOHC -I"$t/include" "${lwrcl_flags[@]}" -I"$lwrcl/common/include" -I"$types/include" \
    -I"$cdr/include" "$work/node.cpp" "$t/src/lwrcl.cpp" "$lwrcl/common/src/common_runtime.cpp" "$work/lwrcl-profile/lwrcl_extra.cpp" -L"$types/lib" \
    -lstd_msgs -lrosgraph_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp "$cdr/lib/liblwrcl_cdr.a" "$cdr/lib/libzenohc.so" \
    -Wl,--disable-new-dtags -Wl,-rpath,"$types/lib" -Wl,-rpath,"$cdr/lib" -o "$work/node" >"$work/build.log" 2>&1; then
  grep -E 'error|undefined' "$work/build.log" | head -n 20 >&2
  echo "NG: build of the generic interop program failed" >&2
  exit 1
fi

port=$(( 25000 + $$ % 1000 ))
endpoint="tcp/127.0.0.1:$port"
# shellcheck disable=SC1091
set +u; source /opt/ros/jazzy/setup.bash; set -u
unset ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER
export RMW_IMPLEMENTATION=rmw_zenoh_cpp ROS_DOMAIN_ID=$domain RUST_LOG=error
ZENOH_CONFIG_OVERRIDE="listen/endpoints=[\"$endpoint\"];scouting/multicast/enabled=false" \
  /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd >"$work/router.log" 2>&1 &
pids=$!
trap 'kill -9 $pids 2>/dev/null; wait 2>/dev/null; rm -rf "$work"' EXIT
export ZENOH_CONFIG_OVERRIDE="scouting/multicast/enabled=false;connect/endpoints=[\"$endpoint\"]"
sleep 1
status=0
check() {  # label file pattern
  if grep -q -- "$3" "$2"; then echo "OK: $1"; else tail -n 8 "$2" >&2; echo "NG: $1" >&2; status=1; fi
}

# LWRCL generic publisher -> ros2 topic echo. $1: label, $2: log name, $3: "noament" runs the
# publisher without AMENT_PREFIX_PATH, so it takes the type hash from the echo subscriber in the
# graph instead of the installed std_msgs/msg/String.json.
echo_case() {
  local label=$1 log=$2 mode=$3
  timeout -k 2 60 ros2 topic echo /interop_g/out std_msgs/msg/String --once --no-daemon >"$work/$log.log" 2>&1 &
  local echo_pid=$!
  pids="$pids $echo_pid"
  # Start the publisher only once the echo subscription is in the graph (ros2 starts slowly).
  for _ in $(seq 1 40); do
    timeout -k 2 10 ros2 topic info /interop_g/out --no-daemon 2>/dev/null | grep -q "Subscription count: [1-9]" && break
    sleep 0.5
  done
  if [[ $mode == noament ]]; then
    ( unset LD_LIBRARY_PATH AMENT_PREFIX_PATH; exec "$work/node" pub ) >"$work/$log-pub.log" 2>&1 &
  else
    ( unset LD_LIBRARY_PATH; exec "$work/node" pub ) >"$work/$log-pub.log" 2>&1 &
  fi
  local pub_pid=$!
  pids="$pids $pub_pid"
  wait "$echo_pid" || true
  kill "$pub_pid" 2>/dev/null || true
  check "$label" "$work/$log.log" "data: lwrcl generic"
}
echo_case "LWRCL create_generic_publisher -> ros2 topic echo (installed type hash)" echo ament
echo_case "LWRCL create_generic_publisher -> ros2 topic echo (type hash from the graph)" echo2 noament

# ros2 topic pub -> LWRCL generic and serialized subscriptions.
( unset LD_LIBRARY_PATH; exec timeout -k 2 45 "$work/node" sub ) >"$work/sub.log" 2>&1 &
sub_pid=$!
pids="$pids $sub_pid"
sleep 2
timeout -k 2 30 ros2 topic pub -r 5 -t 50 /interop_g/in std_msgs/msg/String "{data: 'from ros2'}" \
  >"$work/rpub.log" 2>&1 &
rpub_pid=$!
pids="$pids $rpub_pid"
wait "$sub_pid" || true
kill "$rpub_pid" 2>/dev/null || true
check "ros2 topic pub -> LWRCL create_generic_subscription" "$work/sub.log" "GENERIC: from ros2"
check "ros2 topic pub -> LWRCL create_subscription<String> with SerializedMessage callback" "$work/sub.log" \
  "SERIALIZED: from ros2"
exit $status
