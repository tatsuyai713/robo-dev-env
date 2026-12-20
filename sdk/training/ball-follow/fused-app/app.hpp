// 自分の処理を書くファイルです。
// 「USER CODE BEGIN」から「USER CODE END」までの間が、自分で書くコードです。
// s1 project generate を実行しても、その間は残ります。それ以外は自動生成で、実行のたびに io.yaml から作り直されます。
#pragma once
#include "node.hpp"  // io.yaml から生成された、このアプリのノード App
// USER CODE BEGIN includes
#include <cmath>
void action(const uint8_t*, float, float, float*);
// USER CODE END includes

// io.yaml で選んだ信号。App のメンバーなので、下の関数の中で名前をそのまま使えます。
//   入力 joints  sensor_msgs::msg::JointState
//     if (joints && joints_age_ms() < 200) { ... }  // 受信済みで 200 ms 以内。未受信の joints は nullptr
//   入力 camera_yuy2  fixedsized_msgs::msg::FixedImage360pYuy2
//     if (camera_yuy2 && camera_yuy2_age_ms() < 200) { ... }  // 受信済みで 200 ms 以内。未受信の camera_yuy2 は nullptr
//   出力 follow_rates  geometry_msgs::msg::TwistStamped
//     geometry_msgs::msg::TwistStamped msg;  follow_rates->publish(msg);  // publish したときだけ送信
//   出力 led_color  std_msgs::msg::ColorRGBA
//     std_msgs::msg::ColorRGBA msg;  led_color->publish(msg);  // publish したときだけ送信

// 10 ms ごとに呼ばれます（io.yaml の timers の infer）。
inline void App::infer() {
    // USER CODE BEGIN infer
    // 1 画素 2 バイト × 640 × 360。古い画像や不足した関節値では推論を始めません。
    if (!camera_yuy2 || !joints || camera_yuy2_age_ms() >= 200 || joints_age_ms() >= 200 ||
        joints->position.size()<6 || camera_yuy2->data.size()!=460800) return;
    // タイマーがカメラより速く動くため、同じ撮影時刻の画像は 1 回だけ処理します。
    const auto& stamp = camera_yuy2->header.stamp;
    static int64_t last = -1;
    const int64_t t = int64_t(stamp.sec)*1000000000 + stamp.nanosec;
    if (t <= last) return;
    last = t;
    float y[7];
    // position[4] は左右、[5] は上下の角度 [rad] です。画像と一緒に 1 回で推論します。
    action(camera_yuy2->data.data(), joints->position[4], joints->position[5], y);
    // 初回のモデル読み込みなどで時間がかかったときは、古くなった推論結果を捨てます。
    if (camera_yuy2_age_ms() >= 200 || joints_age_ms() >= 200) return;
    for (auto v : y) if (!std::isfinite(v)) return;
    geometry_msgs::msg::TwistStamped rates;
    rates.header.stamp = now();
    // follow_rates の取り決めに従い、前進 [m/s]、車体旋回、首の左右、首の上下 [rad/s] を入れます。
    rates.twist.linear.x = y[0];
    rates.twist.angular.x = y[1];
    rates.twist.angular.z = y[2];
    rates.twist.angular.y = y[3];
    std_msgs::msg::ColorRGBA led;
    // 残る 3 値は 0〜1 の RGB です。ログで表示するときだけ 255 倍します。
    led.r = y[4]; led.g = y[5]; led.b = y[6]; led.a = 1;
    follow_rates->publish(rates);
    led_color->publish(led);
    static unsigned n = 0;
    if (n++ % 30 == 0)
        std::fprintf(stderr, "forward=%.3f turn=%.3f yaw=%.3f pitch=%.3f led=%.0f,%.0f,%.0f\n",
                     y[0],y[1],y[2],y[3],255*y[4],255*y[5],255*y[6]);
    // USER CODE END infer
}
