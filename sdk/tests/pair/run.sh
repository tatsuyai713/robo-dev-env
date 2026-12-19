#!/usr/bin/env bash
# The ball example as it is deployed: its two nodes, each built from its own generated main.cpp and policy.hpp,
# as separate LWRCL Native processes in one IPC group, around a camera and robot stand-in.
#   bench (camera, joints) -> vision -> plan (drive version) -> bench checks the commands and the LED
# The trained networks are replaced by stand-in model.c files with the same entry points (vision_model.c,
# plan_model.c); model.hpp is written by the SDK's own onnx_c.header, as s1 project new writes it.
set -euo pipefail
cd "$(dirname "$0")"
root=$(cd ../../.. && pwd)
dev=${ROBOT_HOST_WORKSPACE:-$root/dev-env}
# LWRCL_SOURCE_DIR: another LWRCL source tree (its lwrcl/ folder), e.g. an export of the pinned
# submodule commit, to check that this test still builds against it.
lwrcl_src=${LWRCL_SOURCE_DIR:-$dev/vendor/lwrcl/lwrcl}
work=$(mktemp -d "$root/dev-env/artifacts/pair-test-XXXXXXXX")
trap 'rm -rf "$work"' EXIT
# Generate the nodes the way s1 project new --example ball-drive does, with the stand-in models.
python3 -B - "$work" <<'PY'
import shutil, sys
from pathlib import Path
import onnx
from onnx import TensorProto, helper
here = Path.cwd()
sdk = here.parents[1]
sys.path[:0] = [str(sdk/'tools'), str(sdk/'policy')]
import app_io, ball_pair, onnx_c
work = Path(sys.argv[1])
# An ONNX file with the vision network's signature (uint8 image in, 7 values out): model.hpp reads it from there.
graph = helper.make_graph([helper.make_node('Identity', ['x'], ['y'])], 'signature',
                          [helper.make_tensor_value_info('x', TensorProto.UINT8, [1, 360, 1280])],
                          [helper.make_tensor_value_info('y', TensorProto.FLOAT, [1, 7])])
onnx.save(helper.make_model(graph), work/'vision.onnx')
for node in ('vision', 'plan'):
    folder = work/node
    shutil.copytree(sdk/'examples/s1-ball-follow'/node, folder)
    (folder/'io.yaml').write_text(ball_pair.io_yaml(node == 'vision', 'pairtest', True))
    spec = ball_pair.MODELS[node]
    (folder/'model.hpp').write_text(onnx_c.header(spec['inputs'], spec['outputs'],
                                                  work/'vision.onnx' if node == 'vision' else None))
    shutil.copy(here/f'{node}_model.c', folder/'model.c')
    if node == 'plan':
        (folder/'pair_model.hpp').write_text(ball_pair.model_hpp(True))
    app_io.generate_app(folder)
PY
name=$(basename "$work")
docker run --rm -i --pull never --network none -v "$lwrcl_src:/src:ro" \
  -v "$dev/../sdk:/sdk:ro" -v "$dev/artifacts/$name:/work:ro" -e S1_ONESHOT=1 \
  robot-dev-lwrcl-native:local bash -se <<'TEST'
set -e
# LWRCL's feature profile header and the runtime sources it adds.
lwp=($(bash /sdk/tools/lwrcl-runtime /src /tmp/lwrcl-profile))
flags=(-std=c++17 -O2 -pthread -DLWRCL_NATIVE_IPC=1 -I/sdk/robot -I/src/native/include
       "${lwp[@]}" -I/src/common/include -I/opt/zenoh-libs/include -I/opt/zenoh/include)
libs=(-L/opt/zenoh-libs/lib -L/opt/zenoh/lib -lfixedsized_msgs -lsensor_msgs -lgeometry_msgs -lvisualization_msgs
      -lstd_msgs -lrosgraph_msgs -lrcl_interfaces -lbuiltin_interfaces -lyaml-cpp -llwrcl_cdr)
cd /tmp
g++ "${flags[@]}" -c /src/native/src/lwrcl.cpp /src/common/src/common_runtime.cpp /tmp/lwrcl-profile/lwrcl_extra.cpp \
    /sdk/robot/fixedsized_msgs/msg/FixedImage360pYuy2.cpp
gcc -std=c99 -O2 -c /work/vision/model.c -o vision_model.o
gcc -std=c99 -O2 -c /work/plan/model.c -o plan_model.o
objects=(lwrcl.o common_runtime.o lwrcl_extra.o FixedImage360pYuy2.o)
g++ "${flags[@]}" -I/work/vision /work/vision/main.cpp vision_model.o "${objects[@]}" "${libs[@]}" -lm -o /tmp/vision &
g++ "${flags[@]}" -I/work/plan /work/plan/main.cpp plan_model.o "${objects[@]}" "${libs[@]}" -o /tmp/plan &
g++ "${flags[@]}" /sdk/tests/pair/bench.cpp "${objects[@]}" "${libs[@]}" -o /tmp/bench &
wait %1 && wait %2 && wait %3
export LD_LIBRARY_PATH=/opt/zenoh/lib:/opt/zenoh-libs/lib LWRCL_IPC_DIR=/tmp/pair ROS_DOMAIN_ID=14
export S1_NAMESPACE=/sim
S1_PROJECT_NODE=vision timeout 10 /tmp/vision 2>/tmp/vision.log &
vision=$!
S1_PROJECT_NODE=plan timeout 10 /tmp/plan 2>/tmp/plan.log &
plan=$!
sleep .3
status=0
timeout 10 /tmp/bench || status=$?
kill "$vision" "$plan" 2>/dev/null || true
wait "$vision" "$plan" 2>/dev/null || true
tail -n 3 /tmp/vision.log /tmp/plan.log >&2
# The plan node logged a seen ball (floor check passed) and a refused one (the wall square).
grep -q 'plan seen=1' /tmp/plan.log
grep -q 'plan seen=0' /tmp/plan.log
exit $status
TEST
echo 'pair OK'
