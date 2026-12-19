// io.yaml から自動生成。信号を変えるときは io.yaml を直して s1 project generate を実行します。
// 「USER CODE BEGIN」から「USER CODE END」までの間が、自分で書くコードです。
// s1 project generate を実行しても、その間は残ります。それ以外は自動生成で、実行のたびに io.yaml から作り直されます。
//
// このアプリのノードです。LWRCL（rclcpp 互換の API）の Node を継承した、ふつうの ROS 2 ノードです。
//   コンストラクタ  io.yaml で選んだ信号の購読（create_subscription）と配信（create_publisher）を作り、
//                   io.yaml の timers に書いたタイマー（create_wall_timer）を始めます
//   detect()  camera_yuy2 を受信したときに呼ばれます（33 ms ごとに間引く。camera_yuy2 が届かない間は 33 ms ごと）。中身は app.hpp に自分で書きます
// トピック名は相対名なので、名前空間（SIM は /sim、実機は /s1_シリアル番号）が前に付きます。
#pragma once
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <fixedsized_msgs/msg/fixed_image360p_yuy2.hpp>
#include <functional>
#include <memory>
#include <rclcpp/rclcpp.hpp>
#include <string>
#include <visualization_msgs/msg/image_marker.hpp>
// USER CODE BEGIN includes
// USER CODE END includes

class App : public rclcpp::Node {
public:
    App(const std::string& name, const std::string& ns) : Node(name, ns) {
        camera_yuy2_sub_ = create_subscription<fixedsized_msgs::msg::FixedImage360pYuy2>("camera/image_yuy2", 1,
            [this](fixedsized_msgs::msg::FixedImage360pYuy2::ConstSharedPtr msg) { camera_yuy2 = msg; camera_yuy2_ns_ = now().nanoseconds(); detect_on_input_(); if (on_camera_yuy2_) on_camera_yuy2_(*msg); });
        ball = create_publisher<visualization_msgs::msg::ImageMarker>("local/ball", 1);
        // 自分の初期化（パラメータの宣言、追加の購読や配信など）
        // USER CODE BEGIN init
        // USER CODE END init
        // io.yaml の timers。周期ごとに、同じ名前の関数を呼びます
        // detect() は camera_yuy2 を受信したときに呼びます（io.yaml の model.trigger）。タイマーは見張りで、
        // camera_yuy2 が届かない間だけ detect() を呼びます
        detect_timer_ = create_wall_timer(std::chrono::milliseconds(33), [this] { detect_on_timer_(); });
    }

    // タイマーから呼ばれる自分の処理。中身は app.hpp に書きます。
    void detect();  // camera_yuy2 を受信したときに呼ばれます（33 ms ごとに間引く。camera_yuy2 が届かない間は 33 ms ごと）

    // 入力 camera_yuy2  トピック camera/image_yuy2  カラー画像 640×360 YUY2（step 1280）。大きさの決まったメッセージで、共有メモリから受け取る。Native・Zenoh 共通（今の版の受け取り方は実機で未確認）
    fixedsized_msgs::msg::FixedImage360pYuy2::ConstSharedPtr camera_yuy2;  // 受信した最新のメッセージ。未受信は nullptr
    // 最後に受信してからの時間 ms。未受信は無限大
    double camera_yuy2_age_ms() const { return camera_yuy2 ? (now().nanoseconds() - camera_yuy2_ns_) / 1e6 : INFINITY; }
    // 受信したときに呼ぶ処理（任意）。init の区画で  on_camera_yuy2_ = [this](const auto& msg) { ... };
    std::function<void(const fixedsized_msgs::msg::FixedImage360pYuy2&)> on_camera_yuy2_;

    // 出力 ball  トピック local/ball  S1 ボール追従の例題の検出結果。action 0 で見えている（1 で見えていない）、position.x と position.y が画像 640×360 での中心 px、scale が直径 px、fill_color がボールの色、header.stamp が画像の時刻。ノード間の信号で、送るノードはここ（outputs）だけ、受け取るノードは inputs だけで選ぶ
    rclcpp::Publisher<visualization_msgs::msg::ImageMarker>::SharedPtr ball;  // ball->publish(msg) で送信

    // 自分の変数や関数（周期をまたいで覚えておく値など）
    // USER CODE BEGIN members
    // USER CODE END members

private:
    rclcpp::Subscription<fixedsized_msgs::msg::FixedImage360pYuy2>::SharedPtr camera_yuy2_sub_;
    int64_t camera_yuy2_ns_ = 0;  // camera_yuy2 を受信した時刻
    // detect() を呼ぶ時刻（io.yaml の model.trigger: camera_yuy2）。
    // camera_yuy2 を受信するたびに、前に呼んでから周期 33 ms が過ぎていれば呼びます。受信の間隔の半分を
    // 見込むので、周期に一番近い受信で呼びます（50 Hz の受信と 100 ms なら 5 回に 1 回、20 Hz と 50 ms なら毎回）。
    // camera_yuy2 が周期の 1.5 倍より長く届かない間は、タイマーが周期ごとに呼びます（古い入力の扱いは detect() の中）。
    rclcpp::TimerBase::SharedPtr detect_timer_;  // 見張りのタイマー（33 ms ごと）
    static constexpr int64_t detect_period_ns_ = 33000000LL;
    int64_t detect_called_ns_ = 0;  // 最後に detect() を呼んだ時刻
    int64_t detect_input_ns_ = 0;   // 最後に camera_yuy2 を受信した時刻
    int64_t detect_gap_ns_ = 0;     // camera_yuy2 の受信の間隔（平均。周期を上限にする）
    void detect_on_input_() {
        const int64_t t = now().nanoseconds();
        if (detect_input_ns_) {
            const int64_t gap = std::min(t - detect_input_ns_, detect_period_ns_);
            detect_gap_ns_ = detect_gap_ns_ ? (3 * detect_gap_ns_ + gap) / 4 : gap;
        }
        detect_input_ns_ = t;
        if (t - detect_called_ns_ >= detect_period_ns_ - detect_gap_ns_ / 2) {
            detect_called_ns_ = t;
            detect();
        }
    }
    void detect_on_timer_() {
        const int64_t t = now().nanoseconds();
        if (t - detect_input_ns_ < detect_period_ns_ + detect_period_ns_ / 2) return;  // 受信で呼んでいる
        detect_called_ns_ = t;
        detect();
    }
};
