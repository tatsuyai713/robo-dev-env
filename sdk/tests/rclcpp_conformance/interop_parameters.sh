#!/usr/bin/env bash
# Parameters between LWRCL (Zenoh) and real ROS 2 (rmw_zenoh_cpp) on a private router:
#  - ros2 param list/get/set/describe/dump against an LWRCL node (its parameter services);
#  - ros2 topic echo /parameter_events --once sees a change of an LWRCL parameter;
#  - an LWRCL SyncParametersClient reads and sets the parameters of an rclpy node.
# Called by run.sh with LWRCL_SOURCE_DIR, CONFORMANCE_TYPES, CONFORMANCE_CDR, CXX, CONFORMANCE_DOMAIN,
# CONFORMANCE_WORK (also runnable alone). Ports 23000-23999.
set -euo pipefail
lwrcl=${LWRCL_SOURCE_DIR:?}
types=${CONFORMANCE_TYPES:-/opt/zenoh-libs}
cdr=${CONFORMANCE_CDR:-/opt/zenoh}
cxx=${CXX:-c++}
domain=${CONFORMANCE_DOMAIN:-$(( 150 + $$ % 70 ))}
work=$(mktemp -d "${CONFORMANCE_WORK:-/tmp}/interop-parameters.XXXXXX")
# LWRCL's feature profile header and the runtime sources it adds (sdk/tools/lwrcl-runtime).
lwrcl_flags=($("$(dirname "${BASH_SOURCE[0]}")/../../tools/lwrcl-runtime" "$lwrcl" "$work/lwrcl-profile"))
[[ -x /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd ]] || { echo "OK: parameter interop skipped (no rmw_zenoh_cpp)"; exit 0; }

cat >"$work/node.cpp" <<'CPP'
#include "rclcpp/rclcpp.hpp"
#include "rclcpp/parameter_client.hpp"
#include <cstdio>
#include <cstring>
int main(int argc, char **argv)
{
  rclcpp::init(argc, argv);
  if (argc > 1 && std::strcmp(argv[1], "client") == 0)
  {
    // LWRCL SyncParametersClient -> rclpy node.
    auto node = std::make_shared<rclcpp::Node>("lwrcl_param_client", "/interop_p");
    rclcpp::SyncParametersClient client(node, "/interop_p/rclpy_params");
    if (!client.wait_for_service(std::chrono::seconds(30))) { std::printf("LWRCL client: no service\n"); return 1; }
    const auto before = client.get_parameter<int>("py_value", -1);
    auto results = client.set_parameters({rclcpp::Parameter("py_value", 8)});
    const auto after = client.get_parameter<int>("py_value", -1);
    const bool listed = client.has_parameter("py_value");
    std::printf("LWRCL client: py_value=%d set=%s after=%d listed=%d\n", before,
                (!results.empty() && results[0].successful) ? "ok" : "failed", after, listed ? 1 : 0);
    std::fflush(stdout);
    rclcpp::shutdown();
    return 0;
  }
  auto node = std::make_shared<rclcpp::Node>("lwrcl_params", "/interop_p");
  node->declare_parameter("speed", 10);
  node->declare_parameter("label", std::string("slow"));
  rcl_interfaces::msg::ParameterDescriptor d;
  d.description = "ratio of the thing";
  rcl_interfaces::msg::FloatingPointRange range;
  range.from_value = 0.0;
  range.to_value = 1.0;
  d.floating_point_range.push_back(range);
  node->declare_parameter("ratio", 0.5, d);
  node->declare_parameter("nested.flag", true);
  auto stop = node->create_wall_timer(std::chrono::seconds(90), [] { rclcpp::shutdown(); });
  rclcpp::spin(node);
  return 0;
}
CPP
cat >"$work/rclpy_params.py" <<'PY'
import time
import rclpy
rclpy.init()
node = rclpy.create_node('rclpy_params', namespace='/interop_p')
node.declare_parameter('py_value', 7)
end = time.monotonic() + 90  # ends by itself: rclpy does not stop on SIGTERM while it waits
while rclpy.ok() and time.monotonic() < end:
    rclpy.spin_once(node, timeout_sec=.2)
PY
t=$lwrcl/zenoh/lwrcl
if ! "$cxx" -std=c++17 -O1 -pthread -DZENOHCXX_ZENOHC -I"$t/include" "${lwrcl_flags[@]}" -I"$lwrcl/common/include" -I"$types/include" \
    -I"$cdr/include" "$work/node.cpp" "$t/src/lwrcl.cpp" "$lwrcl/common/src/common_runtime.cpp" "$work/lwrcl-profile/lwrcl_extra.cpp" -L"$types/lib" \
    -lstd_msgs -lrosgraph_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp "$cdr/lib/liblwrcl_cdr.a" "$cdr/lib/libzenohc.so" \
    -Wl,--disable-new-dtags -Wl,-rpath,"$types/lib" -Wl,-rpath,"$cdr/lib" -o "$work/node" >"$work/build.log" 2>&1; then
  grep -E 'error|undefined' "$work/build.log" | head -n 20 >&2
  echo "NG: build of the parameter interop program failed" >&2
  exit 1
fi

port=$(( 23000 + $$ % 1000 ))
endpoint="tcp/127.0.0.1:$port"
# shellcheck disable=SC1091
set +u; source /opt/ros/jazzy/setup.bash; set -u
unset ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER
export RMW_IMPLEMENTATION=rmw_zenoh_cpp ROS_DOMAIN_ID=$domain RUST_LOG=error
ZENOH_CONFIG_OVERRIDE="listen/endpoints=[\"$endpoint\"];scouting/multicast/enabled=false" \
  /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd >"$work/router.log" 2>&1 &
router=$!
export ZENOH_CONFIG_OVERRIDE="scouting/multicast/enabled=false;connect/endpoints=[\"$endpoint\"]"
( unset LD_LIBRARY_PATH; exec "$work/node" ) >"$work/node.log" 2>&1 &
lw=$!
python3 "$work/rclpy_params.py" >"$work/rclpy.log" 2>&1 &
py=$!
pids="$router $lw $py"
trap 'kill -9 $pids 2>/dev/null; wait 2>/dev/null; rm -rf "$work"' EXIT
sleep 2
status=0
node=/interop_p/lwrcl_params
check() {  # label file pattern
  if grep -q -- "$3" "$2"; then echo "OK: $1"; else tail -n 8 "$2" >&2; echo "NG: $1" >&2; status=1; fi
}
cli() {  # out args...
  local out=$1; shift
  timeout -k 2 30 ros2 "$@" --no-daemon >"$out" 2>&1 || true
}

cli "$work/list.log" param list "$node"
if grep -q "speed" "$work/list.log" && grep -q "nested.flag" "$work/list.log" && grep -q "label" "$work/list.log"; then
  echo "OK: ros2 param list -> LWRCL node"
else
  tail -n 8 "$work/list.log" >&2; echo "NG: ros2 param list -> LWRCL node" >&2; status=1
fi
cli "$work/get.log" param get "$node" speed
check "ros2 param get -> LWRCL node" "$work/get.log" "Integer value is: 10"

# /parameter_events from LWRCL, seen by ros2 topic echo (started before the change).
timeout -k 2 40 ros2 topic echo /parameter_events --once --no-daemon --filter "m.node == '$node'" \
  >"$work/events.log" 2>&1 &
echo_pid=$!
pids="$pids $echo_pid"
sleep 4
cli "$work/set.log" param set "$node" speed 42
check "ros2 param set -> LWRCL node" "$work/set.log" "Set parameter successful"
cli "$work/get2.log" param get "$node" speed
check "ros2 param get after set -> LWRCL node" "$work/get2.log" "Integer value is: 42"
wait "$echo_pid" || true
if grep -q "node: $node" "$work/events.log" && grep -q "name: speed" "$work/events.log" && grep -q "integer_value: 42" "$work/events.log"; then
  echo "OK: ros2 topic echo /parameter_events sees an LWRCL change"
else
  tail -n 20 "$work/events.log" >&2; echo "NG: ros2 topic echo /parameter_events sees an LWRCL change" >&2; status=1
fi

cli "$work/set_bad.log" param set "$node" speed not_a_number
check "ros2 param set of a wrong type is refused by LWRCL" "$work/set_bad.log" "Setting parameter failed"
cli "$work/set_undeclared.log" param set "$node" nope 1
check "ros2 param set of an undeclared parameter is refused by LWRCL" "$work/set_undeclared.log" "Setting parameter failed"
cli "$work/describe.log" param describe "$node" ratio
check "ros2 param describe -> LWRCL node" "$work/describe.log" "ratio of the thing"
check "ros2 param describe shows the range" "$work/describe.log" "Min value: 0.0"
cli "$work/dump.log" param dump "$node"
if grep -q "speed: 42" "$work/dump.log" && grep -q "label: slow" "$work/dump.log" && grep -q "flag: true" "$work/dump.log"; then
  echo "OK: ros2 param dump -> LWRCL node"
else
  tail -n 20 "$work/dump.log" >&2; echo "NG: ros2 param dump -> LWRCL node" >&2; status=1
fi

( unset LD_LIBRARY_PATH; timeout -k 2 60 "$work/node" client ) >"$work/client.log" 2>&1 || true
check "LWRCL SyncParametersClient -> rclpy node" "$work/client.log" "LWRCL client: py_value=7 set=ok after=8 listed=1"
exit $status
