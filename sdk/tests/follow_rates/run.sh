#!/usr/bin/env bash
# s1/follow_rates.hpp, compiled and run on this PC. No robot, no container, no network.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
${CXX:-c++} -std=c++17 -Wall -Wextra -Werror -I"$here/../../robot" "$here/test.cpp" -o "$work/follow_rates"
"$work/follow_rates" 2>"$work/log" || { cat "$work/log" >&2; exit 1; }
# A burst of refusals is reported once, with its reason.
lines=$(grep -c 'local/follow_rates refused' "$work/log" || true)
if [[ $lines != 1 ]] || ! grep -q 'refused (duplicate or out-of-order stamp), 1 since the last report' "$work/log"; then
  cat "$work/log" >&2
  echo "expected one throttled refusal line, got $lines" >&2
  exit 1
fi
