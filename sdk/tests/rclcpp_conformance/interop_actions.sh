#!/usr/bin/env bash
# rclcpp_action interoperation between LWRCL (Zenoh) and real ROS 2 (rmw_zenoh_cpp) on one private router:
#   ros2 action send_goal --feedback  -> an LWRCL action server
#   an rclpy action client (goal, feedback, cancel) -> the LWRCL action server
#   an LWRCL action client -> an rclpy action server (goal, feedback, result)
#   ros2 action list -t / ros2 action info -> the LWRCL server and client are listed
# Called by run.sh (with its variables) or alone. Ports 22000-22999.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
lwrcl=${LWRCL_SOURCE_DIR:-$(cd "$here/../../../dev-env/vendor/lwrcl/lwrcl" && pwd)}
types=${CONFORMANCE_TYPES:-/opt/zenoh-libs}
cdr=${CONFORMANCE_CDR:-/opt/zenoh}
cxx=${CXX:-c++}
domain=${CONFORMANCE_DOMAIN:-$(( 150 + $$ % 70 ))}
if [[ -n ${CONFORMANCE_WORK:-} ]]; then work=$CONFORMANCE_WORK/interop-actions; mkdir -p "$work"
else work=$(mktemp -d); trap 'rm -rf "$work"' EXIT; fi
# LWRCL's feature profile header and the runtime sources it adds (sdk/tools/lwrcl-runtime).
lwrcl_flags=($("$(dirname "${BASH_SOURCE[0]}")/../../tools/lwrcl-runtime" "$lwrcl" "$work/lwrcl-profile"))
[[ -x /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd ]] || { echo "OK: action interop skipped (no rmw_zenoh_cpp)"; exit 0; }

action_types=${CONFORMANCE_WORK:+$CONFORMANCE_WORK/action_types}
action_types=${action_types:-$work/action_types}
LWRCL_SOURCE_DIR=$lwrcl CONFORMANCE_TYPES=$types bash "$here/action_types.sh" "$action_types" >"$work/action_types.log" 2>&1 ||
  { tail -n 20 "$work/action_types.log" >&2; echo "NG: action types for the interop test" >&2; exit 1; }
prefix=$action_types/ros/install

cat >"$work/lwrcl_actions.cpp" <<'CPP'
#include <atomic>
#include <cstdio>
#include <thread>
#include "rclcpp/rclcpp.hpp"
#include "rclcpp_action/rclcpp_action.hpp"
#include "example_interfaces/action/fibonacci.hpp"
using Fibonacci = example_interfaces::action::Fibonacci;
using GoalHandle = rclcpp_action::ServerGoalHandle<Fibonacci>;
int main(int argc, char **argv)
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("lwrcl_actions", "/interop");
  auto server = rclcpp_action::create_server<Fibonacci>(
      node, "lwrcl_fib",
      [](const rclcpp_action::GoalUUID &, std::shared_ptr<const Fibonacci::Goal> goal) {
        return goal->order >= 0 ? rclcpp_action::GoalResponse::ACCEPT_AND_EXECUTE : rclcpp_action::GoalResponse::REJECT;
      },
      [](const std::shared_ptr<GoalHandle>) { return rclcpp_action::CancelResponse::ACCEPT; },
      [](const std::shared_ptr<GoalHandle> handle) {
        std::thread([handle] {
          auto feedback = std::make_shared<Fibonacci::Feedback>();
          auto result = std::make_shared<Fibonacci::Result>();
          int32_t a = 0, b = 1;
          for (int32_t i = 0; i < handle->get_goal()->order; ++i)
          {
            if (handle->is_canceling())
            {
              result->sequence = feedback->sequence;
              handle->canceled(result);
              std::printf("LWRCL server: goal canceled\n");
              std::fflush(stdout);
              return;
            }
            feedback->sequence.push_back(a);
            int32_t c = a + b; a = b; b = c;
            handle->publish_feedback(feedback);
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
          }
          result->sequence = feedback->sequence;
          handle->succeed(result);
        }).detach();
      });
  auto client = rclcpp_action::create_client<Fibonacci>(node, "ros_fib");
  std::atomic<bool> sent{false};
  std::atomic<int> feedbacks{0};
  auto timer = node->create_wall_timer(std::chrono::milliseconds(500), [&] {
    if (sent || !client->action_server_is_ready()) return;
    sent = true;
    rclcpp_action::Client<Fibonacci>::SendGoalOptions options;
    options.feedback_callback = [&](rclcpp_action::ClientGoalHandle<Fibonacci>::SharedPtr,
                                    const std::shared_ptr<const Fibonacci::Feedback>) { ++feedbacks; };
    options.result_callback = [&](const rclcpp_action::ClientGoalHandle<Fibonacci>::WrappedResult &r) {
      std::printf("LWRCL client got: code=%d size=%zu last=%d feedbacks=%d\n", static_cast<int>(r.code),
                  r.result->sequence.size(), r.result->sequence.empty() ? -1 : r.result->sequence.back(),
                  feedbacks.load());
      std::fflush(stdout);
    };
    client->async_send_goal([] { Fibonacci::Goal g; g.order = 6; return g; }(), options);
  });
  auto stop = node->create_wall_timer(std::chrono::seconds(60), [] { rclcpp::shutdown(); });
  rclcpp::spin(node);
  return 0;
}
CPP

cat >"$work/rclpy_actions.py" <<'PY'
import sys, time, threading
import rclpy
from rclpy.action import ActionServer, ActionClient, CancelResponse
from rclpy.executors import MultiThreadedExecutor
from example_interfaces.action import Fibonacci

rclpy.init()
node = rclpy.create_node('rclpy_actions', namespace='/interop')

def execute(goal_handle):
    fb = Fibonacci.Feedback()
    a, b = 0, 1
    for _ in range(goal_handle.request.order):
        fb.sequence.append(a)
        a, b = b, a + b
        goal_handle.publish_feedback(fb)
        time.sleep(0.05)
    goal_handle.succeed()
    result = Fibonacci.Result()
    result.sequence = fb.sequence
    return result

server = ActionServer(node, Fibonacci, 'ros_fib', execute)
client = ActionClient(node, Fibonacci, 'lwrcl_fib')
log = open(sys.argv[1], 'w')

def run_client():
    if not client.wait_for_server(timeout_sec=30):
        print('rclpy client: no server', file=log, flush=True); return
    feedbacks = []
    goal = Fibonacci.Goal(); goal.order = 5
    fut = client.send_goal_async(goal, feedback_callback=lambda m: feedbacks.append(list(m.feedback.sequence)))
    while not fut.done(): time.sleep(0.02)
    handle = fut.result()
    res_fut = handle.get_result_async()
    while not res_fut.done(): time.sleep(0.02)
    res = res_fut.result()
    print('rclpy client result: status=%d sequence=%s feedbacks=%d' % (res.status, list(res.result.sequence), len(feedbacks)), file=log, flush=True)
    # cancel: a long goal, canceled after the first feedback
    first = threading.Event()
    goal.order = 100
    fut = client.send_goal_async(goal, feedback_callback=lambda m: first.set())
    while not fut.done(): time.sleep(0.02)
    handle = fut.result()
    first.wait(10)
    cfut = handle.cancel_goal_async()
    while not cfut.done(): time.sleep(0.02)
    print('rclpy cancel response: code=%d canceling=%d' % (cfut.result().return_code, len(cfut.result().goals_canceling)), file=log, flush=True)
    res_fut = handle.get_result_async()
    while not res_fut.done(): time.sleep(0.02)
    print('rclpy canceled result: status=%d' % res_fut.result().status, file=log, flush=True)

threading.Thread(target=run_client, daemon=True).start()
executor = MultiThreadedExecutor()
executor.add_node(node)
end = time.monotonic() + 60  # ends by itself: rclpy does not stop on SIGTERM while it waits
while rclpy.ok() and time.monotonic() < end:
    executor.spin_once(timeout_sec=.2)
PY

t=$lwrcl/zenoh/lwrcl
if ! "$cxx" -std=c++17 -O1 -pthread -DZENOHCXX_ZENOHC -I"$action_types/lwrcl" -I"$t/include" "${lwrcl_flags[@]}" -I"$lwrcl/common/include" \
    -I"$types/include" -I"$cdr/include" "$work/lwrcl_actions.cpp" "$t/src/lwrcl.cpp" "$lwrcl/common/src/common_runtime.cpp" "$work/lwrcl-profile/lwrcl_extra.cpp" \
    -L"$types/lib" -lexample_interfaces -laction_msgs -lunique_identifier_msgs -lstd_msgs -lrosgraph_msgs -lrcl_interfaces -lbuiltin_interfaces \
    -lyaml-cpp "$cdr/lib/liblwrcl_cdr.a" "$cdr/lib/libzenohc.so" -Wl,--disable-new-dtags -Wl,-rpath,"$types/lib" \
    -Wl,-rpath,"$cdr/lib" -o "$work/lwrcl_actions" >"$work/build.log" 2>&1; then
  grep -E 'error|undefined' "$work/build.log" | head -n 20 >&2
  echo "NG: build of the action interop program failed" >&2
  exit 1
fi

port=$(( 22000 + $$ % 1000 ))
endpoint="tcp/127.0.0.1:$port"
# shellcheck disable=SC1091
set +u; source /opt/ros/jazzy/setup.bash; set -u
unset ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER
export RMW_IMPLEMENTATION=rmw_zenoh_cpp ROS_DOMAIN_ID=$domain RUST_LOG=error
export AMENT_PREFIX_PATH=$prefix:$AMENT_PREFIX_PATH LD_LIBRARY_PATH=$prefix/lib:${LD_LIBRARY_PATH:-}
export PYTHONPATH=$(echo "$prefix"/lib/python3*/site-packages):${PYTHONPATH:-}
ZENOH_CONFIG_OVERRIDE="listen/endpoints=[\"$endpoint\"];scouting/multicast/enabled=false" \
  /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd >"$work/router.log" 2>&1 &
router=$!; disown "$router"
export ZENOH_CONFIG_OVERRIDE="scouting/multicast/enabled=false;connect/endpoints=[\"$endpoint\"]"
( unset LD_LIBRARY_PATH; exec "$work/lwrcl_actions" ) >"$work/lwrcl.log" 2>&1 &
lw=$!; disown "$lw"
sleep 1
python3 "$work/rclpy_actions.py" "$work/rclpy-client.log" >"$work/rclpy.log" 2>&1 &
py=$!; disown "$py"
cleanup() {
  kill -9 "$py" "$lw" 2>/dev/null || true
  timeout 10 ros2 daemon stop >/dev/null 2>&1 || true
  kill -9 "$router" 2>/dev/null || true
}
trap cleanup EXIT
sleep 2
ok=0
pass() { echo "OK: $1"; }
fail() { tail -n 8 "$2" >&2 || true; echo "NG: $1" >&2; ok=1; }

if timeout -k 2 30 ros2 action send_goal --feedback /interop/lwrcl_fib example_interfaces/action/Fibonacci "{order: 5}" \
     >"$work/send_goal.log" 2>&1 && grep -q "SUCCEEDED" "$work/send_goal.log" &&
   grep -q "sequence:" "$work/send_goal.log" && grep -q "Feedback:" "$work/send_goal.log" &&
   tr -d '\n ' <"$work/send_goal.log" | grep -q -- "-0-1-1-2-3Goalfinishedwithstatus:SUCCEEDED"; then
  pass "ros2 action send_goal --feedback (rmw_zenoh_cpp) -> LWRCL action server"
else
  fail "ros2 action send_goal --feedback (rmw_zenoh_cpp) -> LWRCL action server" "$work/send_goal.log"
fi

for _ in $(seq 60); do grep -q "rclpy canceled result" "$work/rclpy-client.log" 2>/dev/null && break; sleep .5; done
if grep -q "rclpy client result: status=4 sequence=\[0, 1, 1, 2, 3\] feedbacks=5" "$work/rclpy-client.log" 2>/dev/null; then
  pass "rclpy action client -> LWRCL action server (goal, feedback, result)"
else
  fail "rclpy action client -> LWRCL action server (goal, feedback, result)" "$work/rclpy-client.log"
fi
if grep -q "rclpy cancel response: code=0 canceling=1" "$work/rclpy-client.log" 2>/dev/null &&
   grep -q "rclpy canceled result: status=5" "$work/rclpy-client.log"; then
  pass "rclpy action client cancels a goal of the LWRCL action server"
else
  fail "rclpy action client cancels a goal of the LWRCL action server" "$work/rclpy-client.log"
fi

for _ in $(seq 40); do grep -q "LWRCL client got" "$work/lwrcl.log" && break; sleep .5; done
if grep -q "LWRCL client got: code=4 size=6 last=5 feedbacks=6" "$work/lwrcl.log"; then
  pass "LWRCL action client -> rclpy action server (goal, feedback, result)"
else
  fail "LWRCL action client -> rclpy action server (goal, feedback, result)" "$work/lwrcl.log"
fi

timeout -k 2 30 ros2 action list -t >"$work/list.log" 2>&1 || true
if grep -q "^/interop/lwrcl_fib \[example_interfaces/action/Fibonacci\]" "$work/list.log" &&
   grep -q "^/interop/ros_fib \[example_interfaces/action/Fibonacci\]" "$work/list.log"; then
  pass "ros2 action list -t shows the LWRCL action server"
else
  fail "ros2 action list -t shows the LWRCL action server" "$work/list.log"
fi
timeout -k 2 30 ros2 action info /interop/ros_fib >"$work/info.log" 2>&1 || true
if grep -q "Action clients: 1" "$work/info.log" && grep -q "/interop/lwrcl_actions" "$work/info.log"; then
  pass "ros2 action info shows the LWRCL action client"
else
  fail "ros2 action info shows the LWRCL action client" "$work/info.log"
fi
timeout -k 2 30 ros2 action info /interop/lwrcl_fib >"$work/info2.log" 2>&1 || true
if grep -q "Action servers: 1" "$work/info2.log" && grep -q "/interop/lwrcl_actions" "$work/info2.log"; then
  pass "ros2 action info shows the LWRCL action server"
else
  fail "ros2 action info shows the LWRCL action server" "$work/info2.log"
fi
exit $ok
