#include <torch/script.h>
#include <ATen/Parallel.h>
#include <algorithm>

void action(const uint8_t* image, float pan, float tilt, float* out) {
    // 初回だけ CPU に読み込みます。毎フレームのファイル読み込みを避けます。
    static auto model = [] {
        at::set_num_threads(1);
        return torch::jit::load(POLICY_PATH, torch::kCPU);
    }();
    c10::InferenceMode guard;
    // 画像バッファをコピーせずに参照します。呼び出しの間だけ使い、関数の外に保持しません。
    auto frame = torch::from_blob(const_cast<uint8_t*>(image), {1,360,1280}, torch::kUInt8);
    auto angles = torch::tensor({pan,tilt}).view({1,2});
    auto y = model.forward({frame, angles}).toTensor().contiguous();
    // 出力先は速度 4 成分と LED 3 成分の合計 7 要素です。コピー前に確認します。
    TORCH_CHECK(y.numel()==7);
    std::copy_n(y.data_ptr<float>(),7,out);
}
