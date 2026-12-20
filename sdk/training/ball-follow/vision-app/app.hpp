#pragma once
#include "node.hpp"
// USER CODE BEGIN includes
#include <cmath>
#include <cstdio>
void recognize(const uint8_t*, float*);
// USER CODE END includes

inline void App::detect() {
    // USER CODE BEGIN detect
    // 10 ms ごとのタイマーで、撮影時刻が変わったときだけ推論する。
    if (!camera_yuy2 || camera_yuy2_age_ms() >= 200 || camera_yuy2->data.size() != 460800) return;
    const auto& stamp = camera_yuy2->header.stamp;
    static int64_t last = -1;
    const int64_t t = int64_t(stamp.sec) * 1000000000 + stamp.nanosec;
    if (t <= last) return;
    last = t;

    float y[7];
    recognize(camera_yuy2->data.data(), y);
    if (camera_yuy2_age_ms() >= 200) return;
    for (float value : y) if (!std::isfinite(value)) return;

    // 認識モデルのスコアが正なら ADD、それ以外は REMOVE。
    // 元画像と重ねて確認できるよう、推論完了時刻ではなく撮影時刻を入れる。
    visualization_msgs::msg::ImageMarker marker;
    marker.header.stamp.sec = stamp.sec;
    marker.header.stamp.nanosec = stamp.nanosec;
    marker.ns = "ball";
    marker.action = y[0] > 0 ? 0 : 1;
    marker.position.x = y[1];
    marker.position.y = y[2];
    marker.scale = y[3];
    marker.fill_color.r = y[4];
    marker.fill_color.g = y[5];
    marker.fill_color.b = y[6];
    marker.fill_color.a = 1;
    ball->publish(marker);

    // 全画像の結果を送信し、端末の表示だけ 30 枚ごとに間引く。
    static unsigned count = 0;
    if (count++ % 30 == 0)
        std::fprintf(stderr, "vision seen=%d x=%.0f y=%.0f size=%.0f rgb=%.0f,%.0f,%.0f\n",
                     marker.action == 0, y[1], y[2], y[3], 255*y[4], 255*y[5], 255*y[6]);
    // USER CODE END detect
}
