#pragma once
// =============================================================================
// vision.hpp　認識ノードの処理：カメラ画像を学習済みモデルに通して、ボールの検出結果を送る
// =============================================================================
//
// カメラ画像（camera_yuy2）が届くたびに、app.hpp の detect() から vision_step() を呼びます。
//   1. 画像を受け取る（policy::observe。画像がない、200 ms より古いときは何もしない）
//   2. 学習済みモデルを実行する（model::forward。中身は model.c）
//   3. 出力を ball（トピック local/ball）に送る
//
// モデル（vision.onnx を onnx2c で C にした model.c）の入力と出力。io.yaml の model に同じ並びで書いてあります。
//   入力  x  カメラ画像 640×360 YUY2 のバイト列そのまま（460800 バイト）。縮小や色の変換もモデルの中
//   出力  y[0]  action      0 = ボールが 1 個見えている（ADD）、1 = 見えていない（REMOVE）
//         y[1]  position.x  ボールの中心の横位置（画素。左端が 0、右端が 640）
//         y[2]  position.y  ボールの中心の縦位置（画素。上端が 0、下端が 360）
//         y[3]  scale       ボールの見かけの直径（画素）
//         y[4..6] fill_color.r、g、b  ボールの色（0〜1）
// 出力は policy::command(y) が ROS 2 の標準のメッセージ visualization_msgs/msg/ImageMarker（画像の上に円を描く
// ためのもの）に入れます。モデルの出力にないフィールド（時刻、名前、色の不透明度）だけを、ここで入れます。
//
// 計算している間に届いた画像は待たされ、受信の待ち行列（深さ 1）には、いちばん新しい 1 枚だけが残ります。
#include <cstdio>

inline void vision_step(App& node) {
    static model::Input x[policy::inputs];  // 画像 1 枚（大きいのでスタックではなく静的な領域に置く）
    float y[policy::outputs];
    if (!policy::observe(node, x)) return;  // 1. 画像がない、古い
    model::forward(x, y);                   // 2. 学習済みモデル
    policy::Command out = policy::command(y);

    // 3. モデルの出力（action、position、scale、fill_color）に、時刻などを足して送る
    visualization_msgs::msg::ImageMarker& ball = out.ball;
    ball.header.stamp.sec = node.camera_yuy2->header.stamp.sec;  // 撮影時刻のまま
    ball.header.stamp.nanosec = node.camera_yuy2->header.stamp.nanosec;
    ball.ns = "ball";
    ball.fill_color.a = 1;
    policy::publish(node, out);

    // 30 枚に 1 回、ログに出す（s1 project logs で見られる）
    static unsigned count = 0;
    if (count++ % 30 == 0)
        std::fprintf(stderr, "vision seen=%d x=%.0f y=%.0f size=%.0f rgb=%.0f,%.0f,%.0f\n", ball.action == 0,
                     ball.position.x, ball.position.y, ball.scale, 255 * ball.fill_color.r, 255 * ball.fill_color.g,
                     255 * ball.fill_color.b);
}
