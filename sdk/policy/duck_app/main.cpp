// 自動生成。このファイルに自分で書く場所はありません。duck project generate のたびに作り直されます。
// 自分のコードは app.hpp と node.hpp の「USER CODE BEGIN」から「USER CODE END」までの間に書きます。
// LWRCL（rclcpp 互換の API）のノードを 1 つ作って回すだけの、ふつうの ROS 2 の main です。
// このノードは duck_bridge のトピックだけを使います。robotd のソケットは開きません（安全の判断は robotd と duck_bridge）。
#include "app.hpp"  // タイマーから呼ばれる自分の処理。App クラスは node.hpp（io.yaml から生成）
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <memory>
#if __has_include("model_reference.hpp")
#include "model_reference.hpp"  // 推論アプリだけ: 学習時の PyTorch の入出力（--self-test で照合）
#endif

int main(int argc, char** argv) try {
    if (argc > 1 && std::strcmp(argv[1], "--self-test") == 0) {
        // 通信を始めずに、実行環境（ローダーとライブラリ）とモデルの計算を確かめます。配布のたびに機体でも実行します。
#ifdef DUCK_MODEL_REFERENCE
        return model_reference::check() ? 0 : 1;
#else
        std::cout << "self-test: ok (no model)\n";
        return 0;
#endif
    }
    rclcpp::init(argc, argv);
    // ノード名と名前空間は、起動する側（duck コマンドや機体のユニット）が環境変数で渡します。
    // 名前空間は、SIM では /sim、実機では /duck_機体 ID です。このコードは動作環境を区別しません。
    const char* name = std::getenv("DUCK_PROJECT_NODE");
    const char* ns = std::getenv("DUCK_NAMESPACE");
    auto node = std::make_shared<App>(name ? name : "duck_app", ns ? ns : "/");
    rclcpp::spin(node);  // 受信とタイマーを処理し続けます。io.yaml の timers の周期で、App の関数が呼ばれます
    rclcpp::shutdown();
    return 0;
} catch (const std::exception& error) {
    std::cerr << "Microduck app: " << error.what() << '\n';
    return 1;
}
