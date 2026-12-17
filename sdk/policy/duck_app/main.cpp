// 自動生成。このファイルに自分で書く場所はありません。duck project generate のたびに作り直されます。
// 自分のコードは app.hpp と node.hpp の「USER CODE BEGIN」から「USER CODE END」までの間に書きます。
// LWRCL（rclcpp 互換の API）のノードを 1 つ作って回すだけの、ふつうの ROS 2 の main です。
// このノードは duck_bridge のトピックだけを使います。robotd のソケットは開きません（安全の判断は robotd と duck_bridge）。
#include "app.hpp"  // タイマーから呼ばれる自分の処理。App クラスは node.hpp（io.yaml から生成）
#include <atomic>
#include <chrono>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <memory>
#include <thread>
#include <time.h>
#include <unistd.h>
#if __has_include("model_reference.hpp")
#include "model_reference.hpp"  // 推論アプリだけ: 学習時の PyTorch の入出力（--self-test で照合）
#endif

namespace {
// 見張り: ノードが止まったまま「動作中」に見えないようにします。spin が 10 秒（起動時は 15 秒）進まないと、
// 終了コード 70 で終わり、機体のユニット（Restart=on-failure）が起動し直します。
// 起動中の SIGINT/SIGTERM もここで処理します（起動中はまだ何も送っていないので、すぐ終わって安全です）。
std::atomic<long long> beat_ns{0};
std::atomic<int> stop_signal{0};
std::atomic<bool> running{false};
void (*lwrcl_handler)(int) = nullptr;
long long mono_ns() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000000000LL + ts.tv_nsec;
}
extern "C" void on_stop(int sig) {
    stop_signal = sig;
    if (lwrcl_handler && lwrcl_handler != SIG_DFL && lwrcl_handler != SIG_IGN) lwrcl_handler(sig);
}
void start_watchdog() {
    beat_ns = mono_ns() + 5000000000LL;
    std::thread([] {
        for (;;) {
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
            if (stop_signal && !running) std::_Exit(0);
            if (mono_ns() - beat_ns > 10000000000LL) {
                static const char line[] = "Microduck app: watchdog: no progress for 10 s, exiting for a restart\n";
                (void)!::write(2, line, sizeof line - 1);
                std::_Exit(70);
            }
        }
    }).detach();
}
}  // namespace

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
    start_watchdog();
    rclcpp::init(argc, argv);
    for (int sig : {SIGINT, SIGTERM}) {
        auto previous = std::signal(sig, on_stop);  // LWRCL のハンドラーも呼びます
        if (previous != SIG_ERR) lwrcl_handler = previous;
    }
    // ノード名と名前空間は、起動する側（duck コマンドや機体のユニット）が環境変数で渡します。
    // 名前空間は、SIM では /sim、実機では /duck_機体 ID です。このコードは動作環境を区別しません。
    const char* name = std::getenv("DUCK_PROJECT_NODE");
    const char* ns = std::getenv("DUCK_NAMESPACE");
    auto node = std::make_shared<App>(name ? name : "duck_app", ns ? ns : "/");
    auto alive = node->create_wall_timer(std::chrono::milliseconds(500), [] { beat_ns = mono_ns(); });
    running = true;
    rclcpp::spin(node);  // 受信とタイマーを処理し続けます。io.yaml の timers の周期で、App の関数が呼ばれます
#if __has_include("policy.hpp")
    policy::stop(*node);  // 終了時に速度 0 を 1 回送ります（duck_bridge の見張りより先に止めるため）
    std::this_thread::sleep_for(std::chrono::milliseconds(50));
#endif
    rclcpp::shutdown();
    return 0;
} catch (const std::exception& error) {
    std::cerr << "Microduck app: " << error.what() << '\n';
    return 1;
}
