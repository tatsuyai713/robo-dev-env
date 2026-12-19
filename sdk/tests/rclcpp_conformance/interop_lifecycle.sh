#!/usr/bin/env bash
# rclcpp_lifecycle interoperation between LWRCL (Zenoh) and real ROS 2 (rmw_zenoh_cpp) on a private router:
#  - `ros2 lifecycle get/set/list/nodes`, `ros2 service call <node>/get_state` and `ros2 topic echo
#    <node>/transition_event` against an LWRCL rclcpp_lifecycle::LifecycleNode;
#  - an LWRCL client driving an rclpy lifecycle node through its lifecycle services.
# Called by run.sh (variables below); can also run alone. Ports 21000-21999. No network.
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
lwrcl=${LWRCL_SOURCE_DIR:-$(cd "$here/../../../dev-env/vendor/lwrcl/lwrcl" && pwd)}
types=${CONFORMANCE_TYPES:-/opt/zenoh-libs}
cdr=${CONFORMANCE_CDR:-/opt/zenoh}
cxx=${CXX:-c++}
domain=${CONFORMANCE_DOMAIN:-$(( 150 + $$ % 70 ))}
sdk=${CONFORMANCE_SDK:-$(cd "$here/../.." && pwd)}
[[ -x /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd ]] || { echo "SKIP: lifecycle interop (no rmw_zenoh_cpp)"; exit 0; }
work=$(mktemp -d "${CONFORMANCE_WORK:-/tmp}/interop-lifecycle.XXXXXX")
# LWRCL's feature profile header and the runtime sources it adds (sdk/tools/lwrcl-runtime).
lwrcl_flags=($("$(dirname "${BASH_SOURCE[0]}")/../../tools/lwrcl-runtime" "$lwrcl" "$work/lwrcl-profile"))
trap 'rm -rf "$work"' EXIT

cat >"$work/lc.cpp" <<'CPP'
#include <atomic>
#include <cstdio>
#include "rclcpp/rclcpp.hpp"
#include "rclcpp_lifecycle/lifecycle_node.hpp"
#include "lifecycle_msgs/srv/change_state.hpp"
#include "lifecycle_msgs/srv/get_state.hpp"
#include "lifecycle_msgs/srv/get_available_transitions.hpp"
#include "std_msgs/msg/int32.hpp"
using CallbackReturn = rclcpp_lifecycle::node_interfaces::LifecycleNodeInterface::CallbackReturn;
// An LWRCL lifecycle node for `ros2 lifecycle`, and a client of the rclpy lifecycle node /ros_lc.
class Talker : public rclcpp_lifecycle::LifecycleNode
{
public:
  Talker() : LifecycleNode("lwrcl_lc", "/interop_lc") {}
  CallbackReturn on_configure(const rclcpp_lifecycle::State &) override
  {
    publisher_ = create_publisher<std_msgs::msg::Int32>("lc_count", 10);
    std::printf("LWRCL on_configure\n");
    std::fflush(stdout);
    return CallbackReturn::SUCCESS;
  }
  CallbackReturn on_activate(const rclcpp_lifecycle::State &state) override
  {
    std::printf("LWRCL on_activate\n");
    std::fflush(stdout);
    return LifecycleNode::on_activate(state);
  }
  rclcpp_lifecycle::LifecyclePublisher<std_msgs::msg::Int32>::SharedPtr publisher_;
};
int main(int argc, char **argv)
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<Talker>();
  auto peer = std::make_shared<rclcpp::Node>("lwrcl_lc_client", "/interop_lc");
  auto get_state = peer->create_client<lifecycle_msgs::srv::GetState>("/interop_lc/ros_lc/get_state");
  auto change_state = peer->create_client<lifecycle_msgs::srv::ChangeState>("/interop_lc/ros_lc/change_state");
  auto transitions =
      peer->create_client<lifecycle_msgs::srv::GetAvailableTransitions>("/interop_lc/ros_lc/get_available_transitions");
  std::atomic<int> step{0};
  std::atomic<bool> busy{false};
  auto timer = peer->create_wall_timer(std::chrono::milliseconds(300), [&] {
    if (busy || !change_state->service_is_ready() || !get_state->service_is_ready() || !transitions->service_is_ready()) return;
    busy = true;
    if (step == 0)
    {
      auto req = std::make_shared<lifecycle_msgs::srv::ChangeState::Request>();
      req->transition.id = 1;  // configure
      change_state->async_send_request(req, [&](rclcpp::Client<lifecycle_msgs::srv::ChangeState>::SharedFuture f) {
        if (f.get()->success) { std::printf("LWRCL client: rclpy configure success\n"); step = 1; }
        std::fflush(stdout);
        busy = false;
      });
    }
    else if (step == 1)
    {
      get_state->async_send_request(std::make_shared<lifecycle_msgs::srv::GetState::Request>(),
          [&](rclcpp::Client<lifecycle_msgs::srv::GetState>::SharedFuture f) {
            auto r = f.get();
            if (r->current_state.id == 2 && r->current_state.label == "inactive")
            { std::printf("LWRCL client: rclpy state inactive\n"); step = 2; }
            std::fflush(stdout);
            busy = false;
          });
    }
    else if (step == 2)
    {
      transitions->async_send_request(std::make_shared<lifecycle_msgs::srv::GetAvailableTransitions::Request>(),
          [&](rclcpp::Client<lifecycle_msgs::srv::GetAvailableTransitions>::SharedFuture f) {
            auto r = f.get();
            bool has_activate = false;
            for (auto &t : r->available_transitions)
              if (t.transition.label == "activate" && t.goal_state.label == "activating") has_activate = true;
            if (has_activate) { std::printf("LWRCL client: rclpy transitions ok\n"); step = 3; }
            std::fflush(stdout);
            busy = false;
          });
    }
    else
    {
      busy = false;
    }
  });
  auto stop = peer->create_wall_timer(std::chrono::seconds(90), [] { rclcpp::shutdown(); });
  auto count = peer->create_wall_timer(std::chrono::milliseconds(200), [&] {
    if (node->publisher_) node->publisher_->publish(std_msgs::msg::Int32());
  });
  rclcpp::executors::SingleThreadedExecutor exec;
  exec.add_node(node->get_node_base_interface());
  exec.add_node(peer);
  exec.spin();
  return 0;
}
CPP

cat >"$work/ros_lc.py" <<'PY'
import time
import rclpy
from rclpy.lifecycle import LifecycleNode, TransitionCallbackReturn
class RosLc(LifecycleNode):
    def on_configure(self, state):
        return TransitionCallbackReturn.SUCCESS
rclpy.init()
node = RosLc('ros_lc', namespace='/interop_lc')
end = time.monotonic() + 90  # ends by itself: rclpy does not stop on SIGTERM while it waits
while rclpy.ok() and time.monotonic() < end:
    rclpy.spin_once(node, timeout_sec=.2)
PY

t=$lwrcl/zenoh/lwrcl
if ! "$cxx" -std=c++17 -O1 -pthread -DZENOHCXX_ZENOHC -DROBOT_SIM_TIME=1 -I"$t/include" "${lwrcl_flags[@]}" -I"$lwrcl/common/include" \
    -I"$types/include" -I"$cdr/include" "$work/lc.cpp" "$t/src/lwrcl.cpp" "$lwrcl/common/src/common_runtime.cpp" "$work/lwrcl-profile/lwrcl_extra.cpp" \
    -L"$types/lib" -llifecycle_msgs -lrcl_interfaces -lstd_msgs -lrosgraph_msgs -lbuiltin_interfaces -lyaml-cpp \
    "$cdr/lib/liblwrcl_cdr.a" "$cdr/lib/libzenohc.so" -Wl,--disable-new-dtags -Wl,-rpath,"$types/lib" \
    -Wl,-rpath,"$cdr/lib" -o "$work/lc" >"$work/build.log" 2>&1; then
  grep -E 'error|undefined' "$work/build.log" | head -n 20 >&2
  echo "NG: build of the lifecycle interop program failed" >&2
  exit 1
fi

port=$(( 21000 + $$ % 1000 ))
endpoint="tcp/127.0.0.1:$port"
# shellcheck disable=SC1091
( set +u; source /opt/ros/jazzy/setup.bash
  unset ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER LD_LIBRARY_PATH_KEEP
  export RMW_IMPLEMENTATION=rmw_zenoh_cpp ROS_DOMAIN_ID=$domain RUST_LOG=error ROS_LOG_DIR="$work/log" ROS_HOME="$work"
  ZENOH_CONFIG_OVERRIDE="listen/endpoints=[\"$endpoint\"];scouting/multicast/enabled=false" \
    /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd >"$work/router.log" 2>&1 &
  router=$!
  export ZENOH_CONFIG_OVERRIDE="scouting/multicast/enabled=false;connect/endpoints=[\"$endpoint\"]"
  python3 "$work/ros_lc.py" >"$work/rclpy.log" 2>&1 &
  pyserver=$!
  ( unset LD_LIBRARY_PATH; exec "$work/lc" ) >"$work/lc.log" 2>&1 &
  lw=$!
  trap 'kill -9 $router $pyserver $lw 2>/dev/null' EXIT
  sleep 2
  ok=0
  node=/interop_lc/lwrcl_lc
  r2() {  # log, then the ros2 arguments
    local log=$1; shift
    timeout -k 2 30 ros2 "$@" >"$log" 2>&1
  }
  check() {  # description, then a command that succeeds when it holds
    local what=$1; shift
    if "$@"; then echo "OK: $what"; else echo "NG: $what" >&2; ok=1; fi
  }
  r2 "$work/nodes.log" lifecycle nodes --no-daemon
  check "ros2 lifecycle nodes lists the LWRCL lifecycle node" grep -qx "$node" "$work/nodes.log"
  r2 "$work/get1.log" lifecycle get --no-daemon "$node"
  check "ros2 lifecycle get -> unconfigured [1]" grep -q "unconfigured \[1\]" "$work/get1.log"
  r2 "$work/list.log" lifecycle list --no-daemon "$node"
  check "ros2 lifecycle list (unconfigured: configure, shutdown)" \
    bash -c "grep -q 'configure \[1\]' '$work/list.log' && grep -q 'shutdown \[5\]' '$work/list.log'"
  r2 "$work/graph.log" lifecycle list --no-daemon --all "$node"
  check "ros2 lifecycle list --all (transition graph)" \
    bash -c "grep -q 'transition_error \[62\]' '$work/graph.log' && grep -c '^- ' '$work/graph.log' | grep -qx 25"
  timeout -k 2 25 ros2 topic echo --no-daemon --once "$node/transition_event" lifecycle_msgs/msg/TransitionEvent \
    >"$work/event.log" 2>&1 &
  echo_pid=$!
  sleep 4
  r2 "$work/set1.log" lifecycle set --no-daemon "$node" configure
  check "ros2 lifecycle set configure -> Transitioning successful" grep -q "Transitioning successful" "$work/set1.log"
  wait $echo_pid
  check "ros2 topic echo transition_event (unconfigured -> configuring)" \
    bash -c "grep -A2 'start_state' '$work/event.log' | grep -q 'unconfigured' && grep -A2 'goal_state' '$work/event.log' | grep -q 'configuring'"
  check "LWRCL on_configure ran" grep -q "LWRCL on_configure" "$work/lc.log"
  r2 "$work/call.log" service call "$node/get_state" lifecycle_msgs/srv/GetState
  check "ros2 service call get_state -> inactive" bash -c "grep -q \"label='inactive'\" '$work/call.log'"
  r2 "$work/set2.log" lifecycle set --no-daemon "$node" activate
  check "ros2 lifecycle set activate" grep -q "Transitioning successful" "$work/set2.log"
  r2 "$work/get2.log" lifecycle get --no-daemon "$node"
  check "ros2 lifecycle get -> active [3]" grep -q "active \[3\]" "$work/get2.log"
  r2 "$work/echo.log" topic echo --no-daemon --once /interop_lc/lc_count std_msgs/msg/Int32
  check "the activated LifecyclePublisher publishes" grep -q "data: 0" "$work/echo.log"
  r2 "$work/set3.log" lifecycle set --no-daemon "$node" configure
  check "ros2 lifecycle set with a transition the state does not have fails" \
    bash -c "! grep -q 'Transitioning successful' '$work/set3.log'"
  r2 "$work/set4.log" service call "$node/change_state" lifecycle_msgs/srv/ChangeState "{transition: {label: shutdown}}"
  check "ros2 service call change_state by label (shutdown)" grep -q "success=True" "$work/set4.log"
  r2 "$work/get3.log" lifecycle get --no-daemon "$node"
  check "ros2 lifecycle get -> finalized [4]" grep -q "finalized \[4\]" "$work/get3.log"

  for _ in $(seq 60); do grep -q "rclpy transitions ok" "$work/lc.log" && break; sleep .5; done
  check "LWRCL client -> rclpy lifecycle node (change_state, get_state, get_available_transitions)" \
    bash -c "grep -q 'rclpy configure success' '$work/lc.log' && grep -q 'rclpy state inactive' '$work/lc.log' && grep -q 'rclpy transitions ok' '$work/lc.log'"
  if [[ $ok != 0 ]]; then
    for f in nodes get1 list graph event set1 call set2 get2 echo set3 set4 get3; do
      echo "--- $f" >&2; tail -n 6 "$work/$f.log" >&2
    done
    echo "--- lc" >&2; tail -n 20 "$work/lc.log" >&2
  fi
  exit $ok )
