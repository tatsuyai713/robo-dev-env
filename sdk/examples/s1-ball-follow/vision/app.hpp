// 自分の処理を書くファイルです。
// 「USER CODE BEGIN」から「USER CODE END」までの間が、自分で書くコードです。
// s1 project generate を実行しても、その間は残ります。それ以外は自動生成で、実行のたびに io.yaml から作り直されます。
#pragma once
#include "policy.hpp"  // モデルの呼び出し。node.hpp（このアプリのノード App）も含みます
// USER CODE BEGIN includes
#include "vision.hpp"  // この例題の処理
// USER CODE END includes

// io.yaml で選んだ信号。App のメンバーなので、下の関数の中で名前をそのまま使えます。
//   入力 camera_yuy2  fixedsized_msgs::msg::FixedImage360pYuy2  ※モデルが使用
//     if (camera_yuy2 && camera_yuy2_age_ms() < 200) { ... }  // 受信済みで 200 ms 以内。未受信の camera_yuy2 は nullptr
//   出力 ball  visualization_msgs::msg::ImageMarker  ※モデルが使用
//     visualization_msgs::msg::ImageMarker msg;  ball->publish(msg);  // publish したときだけ送信
// モデルの出力を加工してから送るときは、policy::step(*this); を次の形に置き換えます。
//   static model::Input x[policy::inputs];  // 画像などの大きな入力は静的な領域に
//   float y[policy::outputs] = {};
//   if (policy::observe(*this, x)) model::forward(x, y);
//   y[0] = std::clamp(y[0], -0.05f, 0.05f);
//   policy::publish(*this, policy::command(y));

// camera_yuy2 を受信したときに呼ばれます（io.yaml の model.trigger。33 ms ごとに間引き、camera_yuy2 が届かない間は
// io.yaml の timers の detect の周期 33 ms ごと）。
inline void App::detect() {
    // USER CODE BEGIN detect
    vision_step(*this);  // vision.hpp を参照
    // USER CODE END detect
}
