#!/usr/bin/env bash
# Action types for the rclcpp_action conformance and interop tests. Usage: action_types.sh OUTDIR
#
# OUTDIR/lwrcl: a header overlay for LWRCL builds (put it first on the include path). The installed
#   message headers (/opt/zenoh-libs/include) were generated before the data-types generator wrote the
#   action and combined-service umbrella structs (example_interfaces::action::Fibonacci,
#   action_msgs::srv::CancelGoal) and the rosidl-style constant members (State::PRIMARY_STATE_ACTIVE,
#   GoalStatus::STATUS_SUCCEEDED, ...); this runs the same generator steps (add_interface_umbrellas.sh,
#   add_constant_members.py) on a copy of the folders concerned. Header-only: the classes are already compiled into the installed libraries. Images
#   built with the updated generator have these headers already and need no overlay.
# OUTDIR/ros: example_interfaces (Fibonacci only) built for ROS 2 Jazzy, which does not ship it, so that
#   real rclcpp/rclpy and `ros2 action` can use the same action (only when Jazzy is installed).
#   Use it with: source OUTDIR/ros/install/share/example_interfaces/local_setup.bash (or the
#   -isystem/-L flags printed by `action_types.sh OUTDIR --ros-flags`).
set -euo pipefail
out=${1:?outdir}
here=$(cd "$(dirname "$0")" && pwd)
lwrcl=${LWRCL_SOURCE_DIR:-$(cd "$here/../../../dev-env/vendor/lwrcl/lwrcl" && pwd)}
types=${CONFORMANCE_TYPES:-/opt/zenoh-libs}
scripts=$lwrcl/../data_types/src/ros-data-types-cyclonedds/scripts
ros_prefix=$out/ros/install
if [[ ${2:-} == --ros-flags ]]; then
  echo "-isystem $ros_prefix/include/example_interfaces -L$ros_prefix/lib -Wl,-rpath,$ros_prefix/lib"
  exit 0
fi
mkdir -p "$out"

# --- LWRCL overlay ---------------------------------------------------------------------------------
if [[ ! -f $out/lwrcl/.done ]]; then
  rm -rf "$out/lwrcl"
  mkdir -p "$out/lwrcl/example_interfaces" "$out/lwrcl/action_msgs"
  cp -r "$types/include/example_interfaces/action" "$out/lwrcl/example_interfaces/"
  cp -r "$types/include/action_msgs/srv" "$out/lwrcl/action_msgs/"
  # Whole folders of the headers with constants (relative includes then stay inside the overlay).
  ( cd "$types/include" && grep -rl --include='*_cyclone.hpp' '_Constants' . | xargs -r -n1 dirname | sort -u ) |
    while read -r dir; do mkdir -p "$out/lwrcl/$dir"; cp -r "$types/include/$dir/." "$out/lwrcl/$dir/"; done
  # Headers generated from the old Fibonacci.idl name the field `sequence_` (IDL keyword); ROS names
  # it `sequence`. The IDL now escapes it as `_sequence`, which idlc turns into `sequence`.
  sed -i -E 's/\bsequence_\b/sequence/g' "$out/lwrcl/example_interfaces/action/Fibonacci_cyclone.hpp"
  bash "$scripts/add_interface_umbrellas.sh" "$out/lwrcl" >/dev/null
  python3 "$scripts/add_constant_members.py" "$out/lwrcl" >/dev/null
  touch "$out/lwrcl/.done"
fi

# --- example_interfaces for ROS 2 Jazzy ----------------------------------------------------------
if [[ -f /opt/ros/jazzy/setup.bash && ! -f $ros_prefix/.done ]]; then
  pkg=$out/ros/src/example_interfaces
  mkdir -p "$pkg/action"
  printf 'int32 order\n---\nint32[] sequence\n---\nint32[] sequence\n' >"$pkg/action/Fibonacci.action"
  cat >"$pkg/package.xml" <<'XML'
<?xml version="1.0"?>
<package format="3">
  <name>example_interfaces</name>
  <version>0.12.0</version>
  <description>Fibonacci action only (test build)</description>
  <maintainer email="none@example.com">none</maintainer>
  <license>Apache License 2.0</license>
  <buildtool_depend>ament_cmake</buildtool_depend>
  <buildtool_depend>rosidl_default_generators</buildtool_depend>
  <depend>action_msgs</depend>
  <exec_depend>rosidl_default_runtime</exec_depend>
  <member_of_group>rosidl_interface_packages</member_of_group>
  <export><build_type>ament_cmake</build_type></export>
</package>
XML
  cat >"$pkg/CMakeLists.txt" <<'CMAKE'
cmake_minimum_required(VERSION 3.8)
project(example_interfaces)
find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
find_package(action_msgs REQUIRED)
rosidl_generate_interfaces(${PROJECT_NAME} "action/Fibonacci.action" DEPENDENCIES action_msgs)
ament_package()
CMAKE
  # shellcheck disable=SC1091
  ( set +u; source /opt/ros/jazzy/setup.bash
    cmake -S "$pkg" -B "$out/ros/build" -DCMAKE_INSTALL_PREFIX="$ros_prefix" -DBUILD_TESTING=OFF \
      -DPython3_EXECUTABLE=/usr/bin/python3 >"$out/ros/configure.log" 2>&1
    cmake --build "$out/ros/build" -j "$(nproc)" >"$out/ros/build.log" 2>&1
    cmake --install "$out/ros/build" >"$out/ros/install.log" 2>&1 ) ||
    { tail -n 30 "$out"/ros/*.log >&2; echo "NG: example_interfaces build for ROS 2 failed" >&2; exit 1; }
  touch "$ros_prefix/.done"
fi
