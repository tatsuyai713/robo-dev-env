// 自動生成。このファイルに自分で書く場所はありません。s1 project generate のたびに作り直されます。
// 自分のコードは app.hpp と node.hpp の「USER CODE BEGIN」から「USER CODE END」までの間に書きます。
// LWRCL（rclcpp 互換の API）のノードを 1 つ作って回すだけの、ふつうの ROS 2 の main です。
#include "app.hpp"  // タイマーから呼ばれる自分の処理。App クラスは node.hpp（io.yaml から生成）
#include <cstdlib>
#include <iostream>
#include <memory>

int main(int argc, char** argv) try {
    rclcpp::init(argc, argv);
    // ノード名と名前空間は、アプリを起動する側（s1 コマンドや機体の起動処理）が環境変数で渡します。
    // 名前空間は、SIM では /sim、実機では /s1_シリアル番号 です。このコードは動作環境を区別しません。
    // 指定がないときは、名前空間なしの s1_app として動きます。
    const char* name = std::getenv("S1_PROJECT_NODE");
    const char* ns = std::getenv("S1_NAMESPACE");
    auto node = std::make_shared<App>(name ? name : "s1_app", ns ? ns : "/");
    rclcpp::spin(node);  // 受信とタイマーを処理し続けます。io.yaml の timers の周期で、App の関数が呼ばれます
    rclcpp::shutdown();
    return 0;
} catch (const std::exception& error) {
    std::cerr << "S1 app: " << error.what() << '\n';
    return 1;
}
