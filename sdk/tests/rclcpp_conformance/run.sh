#!/usr/bin/env bash
# LWRCL's rclcpp conformance test (vendor test/src/test_rclcpp_conformance.cpp), built on this PC the way
# a SIM project builds LWRCL (sdk/cmake/Lwrcl.cmake: lwrcl.cpp + common_runtime.cpp from the vendored
# source) for the Zenoh and Native backends, then run. With ROS 2 Jazzy installed, the same source is
# also built against real rclcpp, which shows that the expected results are rclcpp's.
# Also checks that RCLCPP_* rejects a std::string passed to "%s" at compile time (with LWRCL's own
# static_assert message), that rcl_interfaces headers and rclcpp.hpp compile in either order, and that
# a node kept in a namespace-scope variable (destroyed after main() returns) exits cleanly, under
# AddressSanitizer when the compiler has it.
# No robot, no container, no network (Zenoh multicast scouting is off; Native uses a private directory).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
sdk=$(cd "$here/../.." && pwd)
lwrcl=${LWRCL_SOURCE_DIR:-$(cd "$sdk/../dev-env/vendor/lwrcl/lwrcl" && pwd)}
test_src=$lwrcl/../test/src/test_rclcpp_conformance.cpp
types=${CONFORMANCE_TYPES:-/opt/zenoh-libs}  # another message prefix, e.g. one with newer data types
cdr=/opt/zenoh
cxx=${CXX:-c++}
[[ -f $test_src ]] || { echo "Missing $test_src" >&2; exit 1; }
work=$(mktemp -d)
# Native socket paths are limited to ~100 bytes, so its directory must be short.
ipc=$(mktemp -d /tmp/lwrcl-conf.XXXXXX)
trap 'rm -rf "$work" "$ipc"' EXIT
# LWRCL's feature profile header and the runtime sources it adds (sdk/tools/lwrcl-runtime).
lwrcl_flags=($("$sdk/tools/lwrcl-runtime" "$lwrcl" "$work/lwrcl-profile"))
lwrcl_extra=$work/lwrcl-profile/lwrcl_extra.cpp
domain=$(( 150 + $$ % 70 ))

build() {  # backend
  local backend=$1 transport defines
  if [[ $backend == native ]]; then
    transport=$lwrcl/native
    defines=(-DLWRCL_NATIVE_IPC=1)
  else
    transport=$lwrcl/zenoh/lwrcl
    defines=(-DZENOHCXX_ZENOHC)
  fi
  local flags=(-std=c++17 -O1 -pthread "${defines[@]}" -DROBOT_SIM_TIME=1 -I"$transport/include"
               "${lwrcl_flags[@]}" -I"$lwrcl/common/include" -I"$types/include" -I"$cdr/include" -I"$sdk/robot")
  local out=$work/$backend
  mkdir -p "$out"
  "$cxx" "${flags[@]}" -Wno-unused-result -c "$transport/src/lwrcl.cpp" -o "$out/lwrcl.o" &
  "$cxx" "${flags[@]}" -c "$lwrcl/common/src/common_runtime.cpp" -o "$out/common_runtime.o" &
  "$cxx" "${flags[@]}" -c "$lwrcl_extra" -o "$out/lwrcl_extra.o" &
  "$cxx" "${flags[@]}" -Wall -Wformat -c "$test_src" -o "$out/test.o" &
  wait %1 && wait %2 && wait %3 && wait %4
  # rcl_interfaces: the test includes its headers (LWRCL itself does not need the library).
  local libs=(-L"$types/lib" -lrcl_interfaces -lstd_srvs -lstd_msgs -lrosgraph_msgs -lbuiltin_interfaces -lyaml-cpp
              "$cdr/lib/liblwrcl_cdr.a")
  [[ $backend == zenoh ]] && libs+=("$cdr/lib/libzenohc.so")
  "$cxx" "$out/test.o" "$out/lwrcl.o" "$out/common_runtime.o" "$out/lwrcl_extra.o" "${libs[@]}" -pthread -Wl,--disable-new-dtags \
    -Wl,-rpath,"$types/lib" -Wl,-rpath,"$cdr/lib" -o "$out/conformance"
}

run() {  # name binary
  local log=$work/$1.log
  if ! timeout 180 "$2" >"$log" 2>&1; then
    grep -E 'FAIL|checks|rror|what' "$log" >&2 || tail -n 30 "$log" >&2
    echo "NG: rclcpp conformance ($1)" >&2
    return 1
  fi
  echo "OK: rclcpp conformance ($1): $(grep -E 'checks' "$log")"
}

for backend in zenoh native; do
  build "$backend" >"$work/build-$backend.log" 2>&1 &
  eval "pid_$backend=\$!"
done
for backend in zenoh native; do
  pid_var=pid_$backend
  if ! wait "${!pid_var}"; then
    grep -E 'error|undefined' "$work/build-$backend.log" | head -n 40 >&2
    echo "NG: build of the conformance test failed ($backend)" >&2
    exit 1
  fi
done

status=0
( unset LD_LIBRARY_PATH ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER
  export ROS_DOMAIN_ID=$domain ZENOH_CONFIG_OVERRIDE='scouting/multicast/enabled=false'
  run zenoh "$work/zenoh/conformance" ) || status=1
( unset LD_LIBRARY_PATH; export ROS_DOMAIN_ID=$domain LWRCL_IPC_DIR="$ipc"
  run native "$work/native/conformance" ) || status=1

# The per-area conformance programs (test/src/rclcpp_conformance/*.cpp): each one source for real
# rclcpp and LWRCL, linked with the LWRCL objects built above. A source may name extra libraries and
# include folders in comment lines:
#   // conformance-libs-lwrcl: -llifecycle_msgs        (LWRCL builds, from $types/lib)
#   // conformance-libs-rclcpp: -lrclcpp_lifecycle     (real rclcpp build, from /opt/ros/jazzy/lib)
#   // conformance-include-lwrcl: test/include         (LWRCL builds, relative to the LWRCL repository)
#   // conformance-setup: action_types.sh               (a script here, run once as SCRIPT $work/SCRIPT-NAME
#                                                        before the builds; @WORK@ in directives is $work)
area_dir=$lwrcl/../test/src/rclcpp_conformance
directive() {  # file key
  sed -n "s|^// $2: *||p" "$1" | sed "s|@WORK@|$work|g" | tr '\n' ' '
}
build_area() {  # source backend
  local src=$1 backend=$2 name transport defines extra_inc=()
  name=$(basename "$src" .cpp)
  if [[ $backend == native ]]; then transport=$lwrcl/native defines=(-DLWRCL_NATIVE_IPC=1)
  else transport=$lwrcl/zenoh/lwrcl defines=(-DZENOHCXX_ZENOHC); fi
  for d in $(directive "$src" conformance-include-lwrcl); do
    if [[ $d == /* ]]; then extra_inc+=(-I"$d"); else extra_inc+=(-I"$lwrcl/../$d"); fi
  done
  local out=$work/$backend
  # shellcheck disable=SC2046
  "$cxx" -std=c++17 -O1 -pthread "${defines[@]}" -DROBOT_SIM_TIME=1 -Wall -Wformat "${extra_inc[@]}" -I"$area_dir" \
    -I"$transport/include" "${lwrcl_flags[@]}" -I"$lwrcl/common/include" -I"$types/include" -I"$cdr/include" -I"$sdk/robot" \
    "$src" "$out/lwrcl.o" "$out/common_runtime.o" "$out/lwrcl_extra.o" -L"$types/lib" $(directive "$src" conformance-libs-lwrcl) \
    -lrcl_interfaces -lstd_srvs -lstd_msgs -lrosgraph_msgs -lbuiltin_interfaces -lyaml-cpp "$cdr/lib/liblwrcl_cdr.a" \
    $([[ $backend == zenoh ]] && echo "$cdr/lib/libzenohc.so") -pthread -Wl,--disable-new-dtags \
    -Wl,-rpath,"$types/lib" -Wl,-rpath,"$cdr/lib" -o "$out/area-$name"
}
areas=()
[[ -d $area_dir ]] && for src in "$area_dir"/*.cpp; do [[ -f $src ]] && areas+=("$src"); done
for src in "${areas[@]}"; do
  for setup in $(directive "$src" conformance-setup); do
    [[ -e $work/${setup%.sh} ]] && continue
    LWRCL_SOURCE_DIR=$lwrcl CONFORMANCE_TYPES=$types bash "$here/$setup" "$work/${setup%.sh}" \
      >"$work/setup-${setup%.sh}.log" 2>&1 || { tail -n 20 "$work/setup-${setup%.sh}.log" >&2; echo "NG: $setup" >&2; status=1; }
  done
done
for src in "${areas[@]}"; do
  name=$(basename "$src" .cpp)
  for backend in zenoh native; do
    if ! build_area "$src" "$backend" >"$work/build-area-$name-$backend.log" 2>&1; then
      grep -E 'error|undefined' "$work/build-area-$name-$backend.log" | head -n 30 >&2
      echo "NG: build of conformance area $name failed ($backend)" >&2
      status=1
      continue
    fi
    if [[ $backend == zenoh ]]; then
      ( unset LD_LIBRARY_PATH ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER
        export ROS_DOMAIN_ID=$domain ZENOH_CONFIG_OVERRIDE='scouting/multicast/enabled=false'
        run "$name, zenoh" "$work/zenoh/area-$name" ) || status=1
    else
      ( unset LD_LIBRARY_PATH; export ROS_DOMAIN_ID=$domain LWRCL_IPC_DIR="$ipc"
        run "$name, native" "$work/native/area-$name" ) || status=1
    fi
  done
done

# std::string passed to "%s" does not compile (gcc only warns for real rclcpp; LWRCL refuses it), and the
# error is LWRCL's static_assert, not some other compile failure.
cat >"$work/format.cpp" <<'CPP'
#include "rclcpp/rclcpp.hpp"
int main() { std::string s = "x"; RCLCPP_INFO(rclcpp::get_logger("a"), "%s", s); }
CPP
format_message='printf-style arguments must be scalars or pointers'
if "$cxx" -std=c++17 -fsyntax-only -DZENOHCXX_ZENOHC -I"$lwrcl/zenoh/lwrcl/include" "${lwrcl_flags[@]}" -I"$lwrcl/common/include" \
    -I"$types/include" -I"$cdr/include" "$work/format.cpp" >"$work/format.log" 2>&1; then
  echo "NG: RCLCPP_INFO accepted a std::string for %s" >&2
  status=1
elif ! grep -q "$format_message" "$work/format.log"; then
  head -n 20 "$work/format.log" >&2
  echo "NG: RCLCPP_INFO with a std::string for %s failed without the expected static_assert message" >&2
  status=1
else
  echo "OK: RCLCPP_INFO rejects a std::string for %s"
fi

# The generated rcl_interfaces headers before rclcpp.hpp (the conformance test has the other order).
# The program links without the rcl_interfaces library only if it includes none of its headers, so
# this one is only compiled; its callback returns the generated SetParametersResult to the parameter API.
cat >"$work/include_order.cpp" <<'CPP'
#include "rcl_interfaces/srv/set_parameters.hpp"
#include "rcl_interfaces/msg/set_parameters_result.hpp"
#include "rclcpp/rclcpp.hpp"
void use(rclcpp::Node &node)
{
  auto handle = node.add_on_set_parameters_callback([](const std::vector<rclcpp::Parameter> &) {
    rcl_interfaces::msg::SetParametersResult result;
    result.successful = true;
    return result;
  });
  rcl_interfaces::msg::SetParametersResult result = node.set_parameter(rclcpp::Parameter("p", 1));
  (void)handle;
  (void)result;
}
CPP
for backend in zenoh native; do
  if [[ $backend == native ]]; then t=$lwrcl/native d=-DLWRCL_NATIVE_IPC=1; else t=$lwrcl/zenoh/lwrcl d=-DZENOHCXX_ZENOHC; fi
  if "$cxx" -std=c++17 -fsyntax-only "$d" -I"$t/include" "${lwrcl_flags[@]}" -I"$lwrcl/common/include" -I"$types/include" \
      -I"$cdr/include" "$work/include_order.cpp" >"$work/include-order-$backend.log" 2>&1; then
    echo "OK: rcl_interfaces headers before rclcpp.hpp ($backend)"
  else
    grep -E 'error' "$work/include-order-$backend.log" | head -n 10 >&2
    echo "NG: rcl_interfaces headers before rclcpp.hpp ($backend)" >&2
    status=1
  fi
done

# A node in namespace-scope variables is destroyed after main() returns, after LWRCL's function-local
# statics would be: it must not touch destroyed registries (rclcpp's own examples keep nodes this way).
cat >"$work/global_node.cpp" <<'CPP'
#include "rclcpp/rclcpp.hpp"
#include "std_msgs/msg/int32.hpp"
std::shared_ptr<rclcpp::Node> g_node;
rclcpp::Publisher<std_msgs::msg::Int32>::SharedPtr g_publisher;
rclcpp::Subscription<std_msgs::msg::Int32>::SharedPtr g_subscription;
rclcpp::TimerBase::SharedPtr g_timer;
int main(int argc, char **argv)
{
  rclcpp::init(argc, argv);
  g_node = std::make_shared<rclcpp::Node>("global_node");
  g_publisher = g_node->create_publisher<std_msgs::msg::Int32>("global_topic", 10);
  g_subscription = g_node->create_subscription<std_msgs::msg::Int32>(
      "global_topic", 10, [](std_msgs::msg::Int32::ConstSharedPtr) {});
  g_timer = g_node->create_wall_timer(std::chrono::milliseconds(5), []() {});
  RCLCPP_INFO(g_node->get_logger(), "global node %d", 1);
  g_publisher->publish(std_msgs::msg::Int32());
  rclcpp::spin_some(g_node);
  rclcpp::shutdown();
  return 0;
}
CPP
asan=()
if echo 'int main(){}' | "$cxx" -x c++ -fsanitize=address - -o "$work/asan-probe" >/dev/null 2>&1 && "$work/asan-probe"; then
  asan=(-fsanitize=address -fno-omit-frame-pointer)
fi
build_global() {  # backend
  local backend=$1 t d
  if [[ $backend == native ]]; then t=$lwrcl/native d=-DLWRCL_NATIVE_IPC=1; else t=$lwrcl/zenoh/lwrcl d=-DZENOHCXX_ZENOHC; fi
  local flags=(-std=c++17 -O1 -g -pthread "${asan[@]}" "$d" -I"$t/include" "${lwrcl_flags[@]}" -I"$lwrcl/common/include" -I"$types/include"
               -I"$cdr/include")
  local out=$work/global-$backend
  mkdir -p "$out"
  "$cxx" "${flags[@]}" -c "$t/src/lwrcl.cpp" -o "$out/lwrcl.o" &
  "$cxx" "${flags[@]}" -c "$lwrcl/common/src/common_runtime.cpp" -o "$out/common_runtime.o" &
  "$cxx" "${flags[@]}" -c "$lwrcl_extra" -o "$out/lwrcl_extra.o" &
  "$cxx" "${flags[@]}" -c "$work/global_node.cpp" -o "$out/main.o" &
  wait %1 && wait %2 && wait %3 && wait %4
  local libs=(-L"$types/lib" -lrcl_interfaces -lstd_msgs -lrosgraph_msgs -lbuiltin_interfaces -lyaml-cpp "$cdr/lib/liblwrcl_cdr.a")
  [[ $backend == zenoh ]] && libs+=("$cdr/lib/libzenohc.so")
  "$cxx" "${asan[@]}" "$out/main.o" "$out/lwrcl.o" "$out/common_runtime.o" "$out/lwrcl_extra.o" "${libs[@]}" -pthread \
    -Wl,--disable-new-dtags -Wl,-rpath,"$types/lib" -Wl,-rpath,"$cdr/lib" -o "$out/global_node"
}
for backend in zenoh native; do
  build_global "$backend" >"$work/build-global-$backend.log" 2>&1 &
  eval "gpid_$backend=\$!"
done
asan_label=${asan[*]:+, AddressSanitizer}
for backend in zenoh native; do
  pid_var=gpid_$backend
  if ! wait "${!pid_var}"; then
    grep -E 'error|undefined' "$work/build-global-$backend.log" | head -n 20 >&2
    echo "NG: build of the namespace-scope node program failed ($backend)" >&2
    status=1
    continue
  fi
  # LWRCL never frees its registries on purpose (they outlive every node): no leak report.
  if ( unset LD_LIBRARY_PATH ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER
       export ROS_DOMAIN_ID=$domain LWRCL_IPC_DIR="$ipc" ZENOH_CONFIG_OVERRIDE='scouting/multicast/enabled=false'
       export ASAN_OPTIONS=detect_leaks=0:abort_on_error=0
       timeout 60 "$work/global-$backend/global_node" ) >"$work/global-$backend.log" 2>&1 &&
     ! grep -q 'ERROR: AddressSanitizer' "$work/global-$backend.log"; then
    echo "OK: node destroyed after main() ($backend$asan_label)"
  else
    grep -E -A12 'ERROR: AddressSanitizer' "$work/global-$backend.log" >&2 || tail -n 20 "$work/global-$backend.log" >&2
    echo "NG: node destroyed after main() ($backend)" >&2
    status=1
  fi
done

# The same source against real rclcpp (reference), when ROS 2 Jazzy is installed.
if [[ -f /opt/ros/jazzy/include/rclcpp/rclcpp/rclcpp.hpp && ${CONFORMANCE_SKIP_ROS:-0} != 1 ]]; then
  inc=()
  for d in /opt/ros/jazzy/include/*/; do inc+=(-isystem "$d"); done
  "$cxx" -std=c++17 -O1 "$test_src" "${inc[@]}" -L/opt/ros/jazzy/lib -Wl,-rpath,/opt/ros/jazzy/lib \
    -lrclcpp -lrcl -lrcutils -lrmw -lrcl_yaml_param_parser -llibstatistics_collector -ltracetools \
    -lrmw_implementation -lament_index_cpp -lrcpputils -lrosidl_runtime_c -lrosidl_typesupport_cpp \
    -lrcl_interfaces__rosidl_typesupport_cpp -lrcl_interfaces__rosidl_generator_c \
    -lstd_msgs__rosidl_typesupport_cpp -lstd_srvs__rosidl_typesupport_cpp \
    -lbuiltin_interfaces__rosidl_generator_c -lrcl_logging_interface \
    -lstatistics_msgs__rosidl_typesupport_cpp -lrosgraph_msgs__rosidl_typesupport_cpp -o "$work/ros" \
    >"$work/build-rclcpp.log" 2>&1 || { grep -E 'error|undefined' "$work/build-rclcpp.log" >&2; exit 1; }
  # shellcheck disable=SC1091
  ( set +u; source /opt/ros/jazzy/setup.bash
    export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_DOMAIN_ID=$domain
    run rclcpp "$work/ros" ) || status=1
  for src in "${areas[@]}"; do
    name=$(basename "$src" .cpp)
    # shellcheck disable=SC2046
    if ! "$cxx" -std=c++17 -O1 -I"$area_dir" "$src" "${inc[@]}" -L/opt/ros/jazzy/lib -Wl,-rpath,/opt/ros/jazzy/lib \
        $(directive "$src" conformance-libs-rclcpp) \
        -lrclcpp -lrcl -lrcutils -lrmw -lrcl_yaml_param_parser -llibstatistics_collector -ltracetools \
        -lrmw_implementation -lament_index_cpp -lrcpputils -lrosidl_runtime_c -lrosidl_typesupport_cpp \
        -lrcl_interfaces__rosidl_typesupport_cpp -lrcl_interfaces__rosidl_generator_c \
        -lstd_msgs__rosidl_typesupport_cpp -lstd_srvs__rosidl_typesupport_cpp \
        -lbuiltin_interfaces__rosidl_generator_c -lrcl_logging_interface \
        -lstatistics_msgs__rosidl_typesupport_cpp -lrosgraph_msgs__rosidl_typesupport_cpp -o "$work/ros-$name" \
        >"$work/build-rclcpp-$name.log" 2>&1; then
      grep -E 'error|undefined' "$work/build-rclcpp-$name.log" | head -n 30 >&2
      echo "NG: build of conformance area $name failed (rclcpp)" >&2
      status=1
      continue
    fi
    # shellcheck disable=SC1091
    ( set +u; source /opt/ros/jazzy/setup.bash
      export RMW_IMPLEMENTATION=rmw_fastrtps_cpp ROS_AUTOMATIC_DISCOVERY_RANGE=LOCALHOST ROS_DOMAIN_ID=$domain
      run "$name, rclcpp" "$work/ros-$name" ) || status=1
  done
fi

# Interoperation with real ROS 2 over rmw_zenoh_cpp, one script per area (interop_*.sh next to this one).
# Each runs its own private router on a port of its own; it gets these variables.
if [[ -x /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd && ${CONFORMANCE_SKIP_ROS:-0} != 1 ]]; then
  for script in "$here"/interop_*.sh; do
    [[ -f $script ]] || continue
    if LWRCL_SOURCE_DIR=$lwrcl CONFORMANCE_TYPES=$types CONFORMANCE_CDR=$cdr CXX=$cxx CONFORMANCE_DOMAIN=$domain \
       CONFORMANCE_WORK=$work CONFORMANCE_SDK=$sdk bash "$script"; then :; else status=1; fi
  done
fi

# Services between LWRCL (Zenoh) and real ROS 2 (rmw_zenoh_cpp) on one private router, both directions:
# ros2 service call -> an LWRCL server, and an LWRCL client -> an rclpy server. rmw_zenoh_cpp queries with
# Z_QUERY_TARGET_ALL_COMPLETE, which reaches only complete queryables (an LWRCL server once was not).
if [[ -x /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd && ${CONFORMANCE_SKIP_ROS:-0} != 1 ]]; then
  cat >"$work/interop.cpp" <<'CPP'
#include "rclcpp/rclcpp.hpp"
#include "std_srvs/srv/trigger.hpp"
#include <atomic>
int main(int argc, char **argv)
{
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("lwrcl_interop", "/interop");
  auto server = node->create_service<std_srvs::srv::Trigger>("lwrcl_srv",
      [](const std::shared_ptr<std_srvs::srv::Trigger::Request>, std::shared_ptr<std_srvs::srv::Trigger::Response> res) {
        res->success = true;
        res->message = "from lwrcl";
      });
  auto client = node->create_client<std_srvs::srv::Trigger>("ros_srv");
  std::atomic<bool> got{false};
  auto timer = node->create_wall_timer(std::chrono::milliseconds(500), [&] {
    if (got || !client->service_is_ready()) return;
    client->async_send_request(std::make_shared<std_srvs::srv::Trigger::Request>(),
        [&](rclcpp::Client<std_srvs::srv::Trigger>::SharedFuture f) {
          if (f.get()->message == "from rclpy" && !got.exchange(true)) std::printf("LWRCL client got: from rclpy\n");
          std::fflush(stdout);
        });
  });
  auto stop = node->create_wall_timer(std::chrono::seconds(40), [] { rclcpp::shutdown(); });
  rclcpp::spin(node);
  return 0;
}
CPP
  cat >"$work/interop_server.py" <<'PY'
import time
import rclpy
from std_srvs.srv import Trigger
rclpy.init()
node = rclpy.create_node('rclpy_interop', namespace='/interop')
def reply(request, response):
    response.success, response.message = True, 'from rclpy'
    return response
node.create_service(Trigger, 'ros_srv', reply)
end = time.monotonic() + 60  # ends by itself: rclpy does not stop on SIGTERM while it waits
while rclpy.ok() and time.monotonic() < end:
    rclpy.spin_once(node, timeout_sec=.2)
PY
  t=$lwrcl/zenoh/lwrcl
  if "$cxx" -std=c++17 -O1 -pthread -DZENOHCXX_ZENOHC -DROBOT_SIM_TIME=1 -I"$t/include" "${lwrcl_flags[@]}" -I"$lwrcl/common/include"       -I"$types/include" -I"$cdr/include" "$work/interop.cpp" "$t/src/lwrcl.cpp" "$lwrcl/common/src/common_runtime.cpp" "$lwrcl_extra"       -L"$types/lib" -lrcl_interfaces -lstd_srvs -lstd_msgs -lrosgraph_msgs -lbuiltin_interfaces -lyaml-cpp "$cdr/lib/liblwrcl_cdr.a"       "$cdr/lib/libzenohc.so" -Wl,--disable-new-dtags -Wl,-rpath,"$types/lib" -Wl,-rpath,"$cdr/lib"       -o "$work/interop" >"$work/build-interop.log" 2>&1; then
    port=$(( 20000 + $$ % 20000 ))
    endpoint="tcp/127.0.0.1:$port"
    common="scouting/multicast/enabled=false;connect/endpoints=[\"$endpoint\"]"
    # shellcheck disable=SC1091
    ( set +u; source /opt/ros/jazzy/setup.bash
      unset ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER ROS_DOMAIN_ID LD_LIBRARY_PATH_KEEP
      export RMW_IMPLEMENTATION=rmw_zenoh_cpp ROS_DOMAIN_ID=$domain RUST_LOG=error
      ZENOH_CONFIG_OVERRIDE="listen/endpoints=[\"$endpoint\"];scouting/multicast/enabled=false" \
        /opt/ros/jazzy/lib/rmw_zenoh_cpp/rmw_zenohd >"$work/router.log" 2>&1 &
      router=$!
      export ZENOH_CONFIG_OVERRIDE="$common"
      python3 "$work/interop_server.py" >"$work/rclpy-server.log" 2>&1 &
      pyserver=$!
      ( unset LD_LIBRARY_PATH; exec "$work/interop" ) >"$work/interop.log" 2>&1 &
      lw=$!
      trap 'kill -9 $router $pyserver $lw 2>/dev/null' EXIT
      sleep 2
      ok=0
      if timeout -k 2 20 ros2 service call /interop/lwrcl_srv std_srvs/srv/Trigger >"$work/call.log" 2>&1 &&
         grep -q "from lwrcl" "$work/call.log"; then
        echo "OK: ros2 service call (rmw_zenoh_cpp) -> LWRCL service"
      else
        tail -n 5 "$work/call.log" >&2; echo "NG: ros2 service call (rmw_zenoh_cpp) -> LWRCL service" >&2; ok=1
      fi
      for _ in $(seq 40); do grep -q "LWRCL client got: from rclpy" "$work/interop.log" && break; sleep .5; done
      if grep -q "LWRCL client got: from rclpy" "$work/interop.log"; then
        echo "OK: LWRCL client -> rclpy service (rmw_zenoh_cpp)"
      else
        tail -n 5 "$work/interop.log" >&2; echo "NG: LWRCL client -> rclpy service (rmw_zenoh_cpp)" >&2; ok=1
      fi
      exit $ok ) || status=1
  else
    grep -E 'error|undefined' "$work/build-interop.log" | head -n 20 >&2
    echo "NG: build of the service interop program failed" >&2
    status=1
  fi
fi
exit $status
