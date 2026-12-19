// io.yaml から自動生成。信号を変えるときは io.yaml を直して s1 project generate を実行します。
// 「USER CODE BEGIN」から「USER CODE END」までの間が、自分で書くコードです。
// s1 project generate を実行しても、その間は残ります。それ以外は自動生成で、実行のたびに io.yaml から作り直されます。
//
// このアプリのノードです。LWRCL（rclcpp 互換の API）の Node を継承した、ふつうの ROS 2 ノードです。
//   コンストラクタ  io.yaml で選んだ信号の購読（create_subscription）と配信（create_publisher）を作り、
//                   io.yaml の timers に書いたタイマー（create_wall_timer）を始めます
//   plan()  ball を受信したときに呼ばれます（33 ms ごとに間引く。ball が届かない間は 33 ms ごと）。中身は app.hpp に自分で書きます
// トピック名は相対名なので、名前空間（SIM は /sim、実機は /s1_シリアル番号）が前に付きます。
#pragma once
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <functional>
#include <geometry_msgs/msg/twist_stamped.hpp>
#include <memory>
#include <rclcpp/rclcpp.hpp>
#include <sensor_msgs/msg/joint_state.hpp>
#include <std_msgs/msg/color_rgba.hpp>
#include <string>
#include <visualization_msgs/msg/image_marker.hpp>
// USER CODE BEGIN includes
// USER CODE END includes

class App : public rclcpp::Node {
public:
    App(const std::string& name, const std::string& ns) : Node(name, ns) {
        joints_sub_ = create_subscription<sensor_msgs::msg::JointState>("joint_states", 1,
            [this](sensor_msgs::msg::JointState::SharedPtr msg) { joints = msg; joints_ns_ = now().nanoseconds(); if (on_joints_) on_joints_(*msg); });
        ball_sub_ = create_subscription<visualization_msgs::msg::ImageMarker>("local/ball", 1,
            [this](visualization_msgs::msg::ImageMarker::SharedPtr msg) { ball = msg; ball_ns_ = now().nanoseconds(); plan_on_input_(); if (on_ball_) on_ball_(*msg); });
        follow_rates = create_publisher<geometry_msgs::msg::TwistStamped>("local/follow_rates", 1);
        led_color = create_publisher<std_msgs::msg::ColorRGBA>("leds/color", 1);
        // 自分の初期化（パラメータの宣言、追加の購読や配信など）
        // USER CODE BEGIN init
        // USER CODE END init
        // io.yaml の timers。周期ごとに、同じ名前の関数を呼びます
        // plan() は ball を受信したときに呼びます（io.yaml の model.trigger）。タイマーは見張りで、
        // ball が届かない間だけ plan() を呼びます
        plan_timer_ = create_wall_timer(std::chrono::milliseconds(33), [this] { plan_on_timer_(); });
    }

    // タイマーから呼ばれる自分の処理。中身は app.hpp に書きます。
    void plan();  // ball を受信したときに呼ばれます（33 ms ごとに間引く。ball が届かない間は 33 ms ごと）

    // 入力 joints  トピック joint_states  車輪 4 軸と gimbal_joint・blaster_joint の位置・速度
    sensor_msgs::msg::JointState::SharedPtr joints;  // 受信した最新のメッセージ。未受信は nullptr
    // 最後に受信してからの時間 ms。未受信は無限大
    double joints_age_ms() const { return joints ? (now().nanoseconds() - joints_ns_) / 1e6 : INFINITY; }
    // 受信したときに呼ぶ処理（任意）。init の区画で  on_joints_ = [this](const auto& msg) { ... };
    std::function<void(const sensor_msgs::msg::JointState&)> on_joints_;

    // 入力 ball  トピック local/ball  S1 ボール追従の例題の検出結果。action 0 で見えている（1 で見えていない）、position.x と position.y が画像 640×360 での中心 px、scale が直径 px、fill_color がボールの色、header.stamp が画像の時刻。ノード間の信号で、受け取るノードはここ（inputs）だけ、送るノードは outputs だけで選ぶ
    visualization_msgs::msg::ImageMarker::SharedPtr ball;  // 受信した最新のメッセージ。未受信は nullptr
    // 最後に受信してからの時間 ms。未受信は無限大
    double ball_age_ms() const { return ball ? (now().nanoseconds() - ball_ns_) / 1e6 : INFINITY; }
    // 受信したときに呼ぶ処理（任意）。init の区画で  on_ball_ = [this](const auto& msg) { ... };
    std::function<void(const visualization_msgs::msg::ImageMarker&)> on_ball_;

    // 出力 follow_rates  トピック local/follow_rates  時刻付きの車体速度（linear.x、linear.y、旋回 angular.x）とジンバル角速度（左右 angular.z、上下 angular.y）。機体側は 80 ms より古い指令、時刻が前回より新しくない指令、有限でない値、linear.z が 0 でない指令を捨てて停止し、大きすぎる値は 1.5 m/s・90°/s までに抑える。SIM・実機共通（今の版の機体側の処理は実機で未確認）
    rclcpp::Publisher<geometry_msgs::msg::TwistStamped>::SharedPtr follow_rates;  // follow_rates->publish(msg) で送信

    // 出力 led_color  トピック leds/color  表示色
    rclcpp::Publisher<std_msgs::msg::ColorRGBA>::SharedPtr led_color;  // led_color->publish(msg) で送信

    // 自分の変数や関数（周期をまたいで覚えておく値など）
    // USER CODE BEGIN members
    // USER CODE END members

private:
    rclcpp::Subscription<sensor_msgs::msg::JointState>::SharedPtr joints_sub_;
    int64_t joints_ns_ = 0;  // joints を受信した時刻
    rclcpp::Subscription<visualization_msgs::msg::ImageMarker>::SharedPtr ball_sub_;
    int64_t ball_ns_ = 0;  // ball を受信した時刻
    // plan() を呼ぶ時刻（io.yaml の model.trigger: ball）。
    // ball を受信するたびに、前に呼んでから周期 33 ms が過ぎていれば呼びます。受信の間隔の半分を
    // 見込むので、周期に一番近い受信で呼びます（50 Hz の受信と 100 ms なら 5 回に 1 回、20 Hz と 50 ms なら毎回）。
    // ball が周期の 1.5 倍より長く届かない間は、タイマーが周期ごとに呼びます（古い入力の扱いは plan() の中）。
    rclcpp::TimerBase::SharedPtr plan_timer_;  // 見張りのタイマー（33 ms ごと）
    static constexpr int64_t plan_period_ns_ = 33000000LL;
    int64_t plan_called_ns_ = 0;  // 最後に plan() を呼んだ時刻
    int64_t plan_input_ns_ = 0;   // 最後に ball を受信した時刻
    int64_t plan_gap_ns_ = 0;     // ball の受信の間隔（平均。周期を上限にする）
    void plan_on_input_() {
        const int64_t t = now().nanoseconds();
        if (plan_input_ns_) {
            const int64_t gap = std::min(t - plan_input_ns_, plan_period_ns_);
            plan_gap_ns_ = plan_gap_ns_ ? (3 * plan_gap_ns_ + gap) / 4 : gap;
        }
        plan_input_ns_ = t;
        if (t - plan_called_ns_ >= plan_period_ns_ - plan_gap_ns_ / 2) {
            plan_called_ns_ = t;
            plan();
        }
    }
    void plan_on_timer_() {
        const int64_t t = now().nanoseconds();
        if (t - plan_input_ns_ < plan_period_ns_ + plan_period_ns_ / 2) return;  // 受信で呼んでいる
        plan_called_ns_ = t;
        plan();
    }
};
