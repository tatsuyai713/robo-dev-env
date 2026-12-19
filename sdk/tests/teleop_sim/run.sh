#!/usr/bin/env bash
# Manual SIM test of the keyboard teleop (s1 teleop --sim / duck teleop --sim) through a pseudo-terminal:
# scripted key repeats drive the SIM robot, the odom shows it moved and then stopped after the last key,
# q quits cleanly, and SIGKILL while driving still stops the robot (robot-side watchdogs).
# Run in the KDE desktop terminal:  sdk/tests/teleop_sim/run.sh s1   (or duck)
# Not both at the same time: the S1 and Microduck SIMs share /sim. The robot is not used.
set -euo pipefail
robot=${1:?usage: run.sh s1|duck}
[[ $robot == s1 || $robot == duck ]] || { echo 'usage: run.sh s1|duck' >&2; exit 2; }
sdk=$(cd "$(dirname "$0")/../.." && pwd)
[[ $sdk == /sdk || -e /.dockerenv ]] || { echo 'KDE のデスクトップの端末で実行してください' >&2; exit 2; }
unset S1_IP ROBOT_TELEOP_STAGE
set +u
source "/opt/ros/${ROS_DISTRO:-jazzy}/setup.bash"
set -u
export RMW_IMPLEMENTATION=rmw_zenoh_cpp
unset ROS_DOMAIN_ID ZENOH_CONFIG_OVERRIDE
export RUST_LOG=${RUST_LOG:-warn,zenoh::net::runtime::orchestrator=error,zenoh_shm::watchdog=error}
exec /usr/bin/python3 -B "$sdk/tests/teleop_sim/run.py" "$robot"
