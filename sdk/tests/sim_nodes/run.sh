#!/usr/bin/env bash
# A project with two nodes on the PC's SIM (MuJoCo), as a user builds it:
#   s1 project new → s1 project node add (talker, listener) → io.yaml → s1 project generate → s1 sim,
# then the persistent form s1 project deploy|start|status|logs|stop|remove --sim.
# The talker publishes ball (the one signal that is both an input and an output), the listener
# receives it; both read joints from the SIM. Run in the desktop terminal. The robot is not used.
# SIM_NODES_PERSISTENT=0 skips the deploy/start part. The scratch project (aud…) is removed at the end.
set -euo pipefail
sdk=$(cd "$(dirname "$0")/../.." && pwd)
s1=$sdk/s1
work=$(cd "$sdk/../workspace" && pwd)
art=$(cd "$sdk/../dev-env" && pwd)/artifacts
name=${SIM_NODES_NAME:-audnodes$$}
[[ $name == aud* ]] || { echo "SIM_NODES_NAME must start with aud" >&2; exit 2; }
seconds=${SIM_NODES_SECONDS:-8}
unset S1_IP
out=$(mktemp -d)
cleanup() {
  "$s1" project remove "$name" --sim >/dev/null 2>&1 || :
  rm -rf "${work:?}/s1/app/$name" "$work/s1/results/sessions/$name" "$out"
  rm -rf "$art/s1-sim/$name-talker" "$art/s1-sim/$name-listener"
  local cache
  for cache in "$art"/cmake/*/sil-zenoh/CMakeCache.txt; do  # the nodes' SIM build folders
    if grep -Eqx "CMAKE_INSTALL_PREFIX:PATH=/artifacts/s1-sim/$name-(talker|listener)/host" "$cache"; then
      rm -rf "${cache%/sil-zenoh/CMakeCache.txt}"
    fi
  done
}
trap cleanup EXIT
fail() { echo "NG: $*" >&2; exit 1; }

"$s1" project new "$name" >/dev/null
"$s1" project node add "$name" talker >/dev/null
"$s1" project node add "$name" listener >/dev/null
project=$work/s1/app/$name
python3 - "$project" <<'EDIT'
import re, sys
from pathlib import Path
project = Path(sys.argv[1])

def select(node, inputs, outputs):
    path = project/node/'io.yaml'
    head, tail = path.read_text().split('\noutputs:', 1)
    for signal in inputs:
        head = head.replace(f'  # {signal}:', f'  {signal}:', 1)
    for signal in outputs:
        tail = tail.replace(f'  # {signal}:', f'  {signal}:', 1)
    path.write_text(head + '\noutputs:' + tail)

select('talker', ['joints'], ['ball'])
select('listener', ['joints', 'ball'], [])
EDIT
"$s1" project generate "$name" >/dev/null

python3 - "$project" <<'CODE'
import re, sys
from pathlib import Path
project = Path(sys.argv[1])

def region(path, name, text):
    source = path.read_text()
    pattern = re.compile(rf'(// USER CODE BEGIN {name}\n).*?(\s*// USER CODE END {name}\n)', re.S)
    assert len(pattern.findall(source)) == 1, (path, name)
    path.write_text(pattern.sub(lambda m: m[1] + text + '\n' + m[2].lstrip('\n'), source))

region(project/'talker/app.hpp', 'includes', '#include <iostream>')
region(project/'talker/app.hpp', 'control', '''    static unsigned sent = 0;
    visualization_msgs::msg::ImageMarker msg;
    msg.header.stamp = now();
    msg.ns = "ball";
    msg.action = 1;
    msg.position.x = 320;
    msg.position.y = 180;
    ball->publish(msg);
    if (++sent % 20 == 0)
        std::cout << "AUD talker sent=" << sent << " joints=" << (joints ? joints->name.size() : 0) << std::endl;''')
region(project/'listener/node.hpp', 'members', '    unsigned received_ = 0;')
region(project/'listener/node.hpp', 'init', '        on_ball_ = [this](const auto&) { ++received_; };')
region(project/'listener/app.hpp', 'includes', '#include <iostream>')
region(project/'listener/app.hpp', 'control', '''    static unsigned calls = 0;
    if (++calls % 20 == 0)
        std::cout << "AUD listener received=" << received_ << " joints=" << (joints ? joints->name.size() : 0) << std::endl;''')
CODE
"$s1" project generate "$name" >/dev/null  # user code stays

# Both logs: the listener received the talker's messages, and both nodes saw joints from the SIM.
check() {
  local talker=$1 listener=$2
  grep -Eq '^AUD talker sent=[1-9][0-9]* joints=[1-9]' "$talker" || { cat "$talker"; fail "talker: no joints from the SIM"; }
  grep -Eq '^AUD listener received=[1-9][0-9]* joints=[1-9]' "$listener" || { cat "$listener"; fail "listener: nothing from the talker or no joints"; }
}

echo "--- s1 sim $name --seconds $seconds"
"$s1" sim "$name" --engine mujoco --no-live --seconds "$seconds" | tee "$out/sim.log"
grep -q '^SIM OK ' "$out/sim.log" || fail "s1 sim did not end with SIM OK"
grep -q "ノード talker（$name-talker）のログ" "$out/sim.log" || fail "no labelled talker log"
grep -q "ノード listener（$name-listener）のログ" "$out/sim.log" || fail "no labelled listener log"
session=$(ls -d "$work/s1/results/sessions/$name"/sim-* | tail -n 1)
check "$session/$name-talker.log" "$session/$name-listener.log"
# The nodes start in order and run under their registered names (- replaced by _).
python3 - "$session/report.json" "$name" <<'REPORT'
import json, sys
report, name = json.load(open(sys.argv[1])), sys.argv[2]
assert report['success'], report
assert list(report['nodes']) == ['talker', 'listener'], report['nodes']
for node, entry in report['nodes'].items():
    assert entry['ros_name'] == f'{name}_{node}', entry
assert report['counts'].get('/sim/joint_states'), report['counts']
REPORT
echo "OK s1 sim: listener received ball from talker; both saw joints"

if [[ ${SIM_NODES_PERSISTENT:-1} == 1 ]]; then
  echo "--- s1 project deploy|start|status|logs|stop|remove $name --sim"
  "$s1" project deploy "$name" --sim
  "$s1" project start "$name" --sim
  sleep "$seconds"
  "$s1" project status "$name" --sim | tee "$out/status.log"
  [[ $(grep -c ' active ' "$out/status.log") == 2 ]] || fail "both nodes should be active"
  "$s1" project logs "$name-talker" --sim -n 50 >"$out/talker.log"
  "$s1" project logs "$name-listener" --sim -n 50 >"$out/listener.log"
  check "$out/talker.log" "$out/listener.log"
  "$s1" project stop "$name" --sim | tee "$out/stop.log"
  [[ $(sed -n 1p "$out/stop.log") == *"$name-listener"* ]] || fail "stop should begin with the last node"
  "$s1" project remove "$name" --sim
  echo "OK persistent SIM: deploy, start, status, logs, stop, remove"
fi
echo "SIM nodes OK"
