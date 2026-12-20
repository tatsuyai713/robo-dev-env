// LibTorch はこのファイルだけで使う。ROS のメッセージの処理は app.hpp にまとめる。
#include <torch/script.h>
#include <ATen/Parallel.h>
#include <algorithm>

void recognize(const uint8_t* image, float* out) {
    // 初回に重みを読み込み、以降の画像では同じモデルを使う。
    static auto model = [] {
        at::set_num_threads(1);
        return torch::jit::load(VISION_PATH, torch::kCPU);
    }();
    c10::InferenceMode guard;
    // YUY2 は 2 画素 4 バイト。画像はこの呼び出しの間だけ読み取り専用で参照する。
    auto frame = torch::from_blob(const_cast<uint8_t*>(image), {1, 360, 1280}, torch::kUInt8);
    auto result = model.forward({frame}).toTensor().contiguous();
    TORCH_CHECK(result.numel() == 7);
    std::copy_n(result.data_ptr<float>(), 7, out);
}
