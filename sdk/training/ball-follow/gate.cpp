// export.py（書き出し前の確認）が ctypes で呼ぶ、計画ノードの床の確認（例題の plan/floor.hpp そのもの）。
// pair_model.hpp は、export.py が s1 project new と同じ ball_pair.py で書き出します。
// 2 つのネットワークは、ノードと同じ model.c と model.hpp（onnx2c の出力）を export.py が別にビルドして確かめます。
#include "floor.hpp"

extern "C" int floor_check(float x, float y, float size, float tilt) { return on_floor(x, y, size, tilt); }
