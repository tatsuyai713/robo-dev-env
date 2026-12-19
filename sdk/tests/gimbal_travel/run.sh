#!/usr/bin/env bash
# s1/gimbal_travel.hpp, compiled and run on this PC. No robot, no container, no network.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
${CXX:-c++} -std=c++17 -Wall -Wextra -Werror -I"$here/../../robot" "$here/test.cpp" -o "$work/gimbal_travel"
"$work/gimbal_travel"
