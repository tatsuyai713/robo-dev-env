#!/usr/bin/env bash
# Graph introspection between LWRCL (Zenoh) and real ROS 2 (rmw_zenoh_cpp) on a private router:
#  - ros2 node list / node info, ros2 topic info -v and ros2 service list -t see the LWRCL node's
#    publisher, subscription, service and client (names, types, QoS);
#  - the LWRCL graph API (get_node_names_and_namespaces, get_publishers_info_by_topic,
#    get_publisher_names_and_types_by_node, count_services, wait_for_graph_change) sees an rclpy node.
# Called by run.sh with LWRCL_SOURCE_DIR, CONFORMANCE_TYPES, CONFORMANCE_CDR, CXX, CONFORMANCE_DOMAIN,
# CONFORMANCE_WORK (also runnable alone). Ports 24000-24999.
set -euo pipefail
lwrcl=${LWRCL_SOURCE_DIR:?}
types=${CONFORMANCE_TYPES:-/opt/zenoh-libs}
cdr=${CONFORMANCE_CDR:-/opt/zenoh}
cxx=${CXX:-c++}
domain=${CONFORMANCE_DOMAIN:-$(( 150 + $$ % 70 ))}
work=$(mktemp -d "${CONFORMANCE_WORK:-/tmp}/interop-graph.XXXXXX")
# LWRCL's feature profile header and the runtime sources it adds (sdk/tools/lwrcl-runtime).
lwrcl_flags=($("$(dirname "${BASH_SOURCE[0]}")/../../tools/lwrcl-runtime" "$lwrcl" "$work/lwrcl-profile"))
[[ -x /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd ]] || { echo "OK: graph interop skipped (no rmw_zenoh_cpp)"; exit 0; }

cat >"$work/node.cpp" <<'CPP'
#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/int32.hpp"
#include "std_msgs/msg/string.hpp"
#include "std_srvs/srv/trigger.hpp"
#include <chrono>
#include <cstdio>
#include <cstring>
#include <thread>
using namespace std::chrono_literals;
int main(int argc, char **argv)
{
  rclcpp::init(argc, argv);
  if (argc > 1 && std::strcmp(argv[1], "observer") == 0)
  {
    // The LWRCL graph API looking at the rclpy node.
    auto node = std::make_shared<rclcpp::Node>("lwrcl_observer", "/interop_g");
    auto event = node->get_graph_event();
    const auto end = std::chrono::steady_clock::now() + 30s;
    bool node_seen = false, pub_seen = false, types_seen = false, srv_seen = false;
    std::string qos;
    while (std::chrono::steady_clock::now() < end && !(node_seen && pub_seen && types_seen && srv_seen))
    {
      node->wait_for_graph_change(event, 500ms);
      event->check_and_clear();
      for (const auto &nn : node->get_node_names_and_namespaces())
        if (nn.first == "rclpy_graph" && nn.second == "/interop_g") node_seen = true;
      auto infos = node->get_publishers_info_by_topic("/interop_g/py_chatter");
      for (const auto &i : infos)
        if (i.node_name() == "rclpy_graph" && i.topic_type() == "std_msgs/msg/String")
        {
          pub_seen = true;
          qos = i.qos_profile().reliability() == rclcpp::ReliabilityPolicy::BestEffort ? "best_effort" : "reliable";
        }
      try
      {
        for (const auto &t : node->get_publisher_names_and_types_by_node("rclpy_graph", "/interop_g"))
          if (t.first == "/interop_g/py_chatter" && !t.second.empty() && t.second[0] == "std_msgs/msg/String") types_seen = true;
      }
      catch (const std::exception &) {}
      srv_seen = node->count_services("/interop_g/py_srv") == 1;
    }
    std::printf("LWRCL observer: node=%d pub=%d qos=%s by_node=%d service=%d\n", node_seen, pub_seen, qos.c_str(),
                types_seen, srv_seen);
    std::fflush(stdout);
    rclcpp::shutdown();
    return 0;
  }
  auto node = std::make_shared<rclcpp::Node>("lwrcl_graph", "/interop_g");
  auto pub = node->create_publisher<std_msgs::msg::Int32>("lw_chatter", rclcpp::QoS(5).best_effort());
  auto sub = node->create_subscription<std_msgs::msg::String>("lw_input", 10, [](std_msgs::msg::String::ConstSharedPtr) {});
  auto srv = node->create_service<std_srvs::srv::Trigger>(
      "lw_srv", [](const std::shared_ptr<std_srvs::srv::Trigger::Request>, std::shared_ptr<std_srvs::srv::Trigger::Response> r) {
        r->success = true;
      });
  auto client = node->create_client<std_srvs::srv::Trigger>("lw_remote_srv");
  auto timer = node->create_wall_timer(200ms, [pub] { pub->publish(std_msgs::msg::Int32()); });
  auto stop = node->create_wall_timer(90s, [] { rclcpp::shutdown(); });
  rclcpp::spin(node);
  return 0;
}
CPP
cat >"$work/rclpy_graph.py" <<'PY'
import time
import rclpy
from rclpy.qos import QoSProfile, ReliabilityPolicy
from std_msgs.msg import String
from std_srvs.srv import Trigger
rclpy.init()
node = rclpy.create_node('rclpy_graph', namespace='/interop_g')
pub = node.create_publisher(String, 'py_chatter', QoSProfile(depth=3, reliability=ReliabilityPolicy.BEST_EFFORT))
srv = node.create_service(Trigger, 'py_srv', lambda req, res: res)
end = time.monotonic() + 90  # ends by itself: rclpy does not stop on SIGTERM while it waits
while rclpy.ok() and time.monotonic() < end:
    rclpy.spin_once(node, timeout_sec=.2)
PY
t=$lwrcl/zenoh/lwrcl
if ! "$cxx" -std=c++17 -O1 -pthread -DZENOHCXX_ZENOHC -I"$t/include" "${lwrcl_flags[@]}" -I"$lwrcl/common/include" -I"$types/include" \
    -I"$cdr/include" "$work/node.cpp" "$t/src/lwrcl.cpp" "$lwrcl/common/src/common_runtime.cpp" "$work/lwrcl-profile/lwrcl_extra.cpp" -L"$types/lib" \
    -lstd_srvs -lstd_msgs -lrosgraph_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp "$cdr/lib/liblwrcl_cdr.a" "$cdr/lib/libzenohc.so" \
    -Wl,--disable-new-dtags -Wl,-rpath,"$types/lib" -Wl,-rpath,"$cdr/lib" -o "$work/node" >"$work/build.log" 2>&1; then
  grep -E 'error|undefined' "$work/build.log" | head -n 20 >&2
  echo "NG: build of the graph interop program failed" >&2
  exit 1
fi

port=$(( 24000 + $$ % 1000 ))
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
python3 "$work/rclpy_graph.py" >"$work/rclpy.log" 2>&1 &
py=$!
pids="$router $lw $py"
trap 'kill -9 $pids 2>/dev/null; wait 2>/dev/null; rm -rf "$work"' EXIT
sleep 2
status=0
node=/interop_g/lwrcl_graph
ok() { echo "OK: $1"; }
ng() { tail -n 20 "$2" >&2; echo "NG: $1" >&2; status=1; }
has_all() {  # file patterns...
  local f=$1; shift
  for p in "$@"; do grep -qF -- "$p" "$f" || return 1; done
}
cli() {  # out args...
  local out=$1; shift
  timeout -k 2 30 ros2 "$@" --no-daemon >"$out" 2>&1 || true
}

cli "$work/node_list.log" node list
if has_all "$work/node_list.log" "$node"; then ok "ros2 node list sees the LWRCL node"; else ng "ros2 node list sees the LWRCL node" "$work/node_list.log"; fi

cli "$work/node_info.log" node info "$node"
if has_all "$work/node_info.log" "/interop_g/lw_chatter: std_msgs/msg/Int32" "/interop_g/lw_input: std_msgs/msg/String" \
     "/interop_g/lw_srv: std_srvs/srv/Trigger" "/interop_g/lw_remote_srv: std_srvs/srv/Trigger"; then
  ok "ros2 node info -> LWRCL node (publisher, subscription, service, client)"
else
  ng "ros2 node info -> LWRCL node (publisher, subscription, service, client)" "$work/node_info.log"
fi

cli "$work/topic_info.log" topic info -v /interop_g/lw_chatter
if has_all "$work/topic_info.log" "Node name: lwrcl_graph" "Node namespace: /interop_g" "Topic type: std_msgs/msg/Int32" \
     "Endpoint type: PUBLISHER" "Reliability: BEST_EFFORT" "KEEP_LAST (5)"; then
  ok "ros2 topic info -v -> LWRCL publisher (node, type, QoS)"
else
  ng "ros2 topic info -v -> LWRCL publisher (node, type, QoS)" "$work/topic_info.log"
fi

cli "$work/service_list.log" service list -t
if has_all "$work/service_list.log" "/interop_g/lw_srv [std_srvs/srv/Trigger]"; then
  ok "ros2 service list -t sees the LWRCL service"
else
  ng "ros2 service list -t sees the LWRCL service" "$work/service_list.log"
fi

( unset LD_LIBRARY_PATH; timeout -k 2 60 "$work/node" observer ) >"$work/observer.log" 2>&1 || true
if grep -q "LWRCL observer: node=1 pub=1 qos=best_effort by_node=1 service=1" "$work/observer.log"; then
  ok "LWRCL graph API sees the rclpy node (names, endpoint info, names and types by node, services)"
else
  ng "LWRCL graph API sees the rclpy node (names, endpoint info, names and types by node, services)" "$work/observer.log"
fi
exit $status
