#pragma once
// =============================================================================
// plan.hpp　計画ノードの処理：ボールの検出結果とジンバル角を学習済みモデルに通して、動きと LED の色を決める
// =============================================================================
//
// 認識ノード（vision）から検出結果（ball）が届くたびに、app.hpp の plan() から plan_step() を呼びます。
//   (a) 入力を受け取る（policy::observe）。検出結果かジンバル角がない、200 ms より古い、前回と同じ検出結果の
//       ときは何も送らない（送らなければ、機体側が止める）
//   (b) 見えたものが床の上のボールか確かめる（この例題だけの確認。floor.hpp）
//   (c) 学習済みモデルを実行する（model::forward。中身は model.c）
//   (d) 駆動版は、車体とジンバルの指令（follow_rates）と LED の色を送る。予測版はログに出すだけ
//
// モデル（plan.onnx を onnx2c で C にした model.c）の入力と出力。io.yaml の model に同じ並びで書いてあります。
//   入力  x[0]  ball.action          0 = 見えている、1 = 見えていない
//         x[1..2] ball.position.x、y  画面の上のボールの中心（画素）→ ジンバルの向きと進む向きを決める
//         x[3]  ball.scale           見かけの直径（画素）→ 距離、つまり前に進むか下がるかを決める
//         x[4..6] ball.fill_color    ボールの色 → LED の色を決める
//         x[7..8] joints.position[4]、[5]  ジンバルの左右と上下の角度 rad
//   出力  y[0]  follow_rates.twist.linear.x   車体の前後 m/s
//         y[1]  follow_rates.twist.angular.x  車体の旋回 rad/s（左が正）
//         y[2]  follow_rates.twist.angular.z  ジンバルの左右 rad/s（左が正）
//         y[3]  follow_rates.twist.angular.y  ジンバルの上下 rad/s（下が正）
//         y[4..6] led_color.r、g、b          LED の色（0〜1。見えていなければ消す）
// 見えていないとき、動きの 4 値はモデルの中で 0 になり（plan.onnx の中で「見えている」を掛ける）、LED は
// 消えるように学習しています。
//
// 安全のための確認は、機体側（s1 setup が入れる SDK）が行います。アプリには書きません。
//   80 ms より古い指令や数値でない値は捨てる、速さとジンバルの範囲の制限、指令が途切れたら止める、
//   監視付きの起動（s1 project start … --supervised）の間しか動かない、など。
#include "floor.hpp"
#include <cstdint>
#include <cstdio>

inline void plan_step(App& node) {
    float x[policy::inputs], y[policy::outputs];
    if (!policy::observe(node, x)) return;  // (a) ない、古い
    // 認識が止まると、見張りのタイマーが同じ検出結果で plan() を呼ぶので、撮影時刻で新しい結果だけを使う
    static int64_t used = -1;
    const int64_t taken = int64_t(node.ball->header.stamp.sec) * 1000000000 + node.ball->header.stamp.nanosec;
    if (taken == used) return;
    used = taken;

    // (b) 床の上のボールとして筋が通らないもの（壁の模様、浮いた物）は「見えていない」としてモデルに渡す
    const float tilt = x[8];
    if (x[0] == 0 && !on_floor(x[1], x[2], x[3], tilt)) x[0] = 1;

    model::forward(x, y);  // (c) 学習済みモデル
    policy::Command out = policy::command(y);

    // 30 回に 1 回、ログに出す
    static unsigned count = 0;
    if (count++ % 30 == 0)
        std::fprintf(stderr, "plan seen=%d size=%.0f forward=%.2f turn=%.2f yaw=%.2f pitch=%.2f led=%.0f,%.0f,%.0f\n",
                     x[0] == 0, x[3], y[0], y[1], y[2], y[3], 255 * y[4], 255 * y[5], 255 * y[6]);

#ifdef PAIR_DRIVE  // (d) 駆動版（--example ball-drive）だけ。pair_model.hpp に定義がある
    out.follow_rates.header.stamp = node.now();  // 指令を作った時刻。機体側が古さを確かめる
    out.led_color.a = 1;
    policy::publish(node, out);
#else
    (void)out;
#endif
}
