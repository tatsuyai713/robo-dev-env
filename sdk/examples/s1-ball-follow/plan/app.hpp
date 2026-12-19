// 自分の処理を書くファイルです。
// 「USER CODE BEGIN」から「USER CODE END」までの間が、自分で書くコードです。
// s1 project generate を実行しても、その間は残ります。それ以外は自動生成で、実行のたびに io.yaml から作り直されます。
#pragma once
#include "policy.hpp"  // モデルの呼び出し。node.hpp（このアプリのノード App）も含みます
// USER CODE BEGIN includes
#include "plan.hpp"  // この例題の処理
// USER CODE END includes

// io.yaml で選んだ信号。App のメンバーなので、下の関数の中で名前をそのまま使えます。
//   入力 joints  sensor_msgs::msg::JointState  ※モデルが使用
//     if (joints && joints_age_ms() < 200) { ... }  // 受信済みで 200 ms 以内。未受信の joints は nullptr
//   入力 ball  visualization_msgs::msg::ImageMarker  ※モデルが使用
//     if (ball && ball_age_ms() < 200) { ... }  // 受信済みで 200 ms 以内。未受信の ball は nullptr
//   出力 follow_rates  geometry_msgs::msg::TwistStamped  ※モデルが使用
//     geometry_msgs::msg::TwistStamped msg;  follow_rates->publish(msg);  // publish したときだけ送信
//   出力 led_color  std_msgs::msg::ColorRGBA  ※モデルが使用
//     std_msgs::msg::ColorRGBA msg;  led_color->publish(msg);  // publish したときだけ送信
// モデルの出力を加工してから送るときは、policy::step(*this); を次の形に置き換えます。
//   float x[policy::inputs], y[policy::outputs] = {};
//   if (policy::observe(*this, x)) model::forward(x, y);
//   y[0] = std::clamp(y[0], -0.05f, 0.05f);
//   policy::publish(*this, policy::command(y));

// ball を受信したときに呼ばれます（io.yaml の model.trigger。33 ms ごとに間引き、ball が届かない間は
// io.yaml の timers の plan の周期 33 ms ごと）。
inline void App::plan() {
    // USER CODE BEGIN plan
    plan_step(*this);  // plan.hpp を参照
    // USER CODE END plan
}
