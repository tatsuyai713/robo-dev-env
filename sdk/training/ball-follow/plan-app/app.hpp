#pragma once
#include "node.hpp"
// USER CODE BEGIN includes
#include "model.hpp"
#include "reference.hpp"
#include <cstdio>
// USER CODE END includes

inline void App::plan() {
    // USER CODE BEGIN plan
    // 33 ms のタイマー約 15 回ごとに模擬検出を切り替える。受信値は使わない。
    static unsigned tick = 0;
    if (tick++ % 15 != 0) return;
    struct Sample { const char* name; float lost, x, y, diameter; };
    static constexpr Sample cases[] = {
        {"far", 0, 320, 180, .6f * stop_px}, {"hold", 0, 320, 180, stop_px},
        {"near", 0, 320, 180, 1.8f * stop_px}, {"left", 0, 160, 180, stop_px},
        {"right", 0, 480, 180, stop_px}, {"above", 0, 320, 80, stop_px},
        {"below", 0, 320, 280, stop_px}, {"lost", 1, 320, 180, stop_px},
    };
    static unsigned index = 0;
    const auto& s = cases[index++ % (sizeof(cases) / sizeof(cases[0]))];
    // 未検出フラグ、中心座標、直径、RGB、ジンバル左右・上下角の順。
    const float input[] = {s.lost, s.x, s.y, s.diameter, .88f, .14f, .14f, 0, tilt_rad};
    float output[7] = {};
    model::forward(input, output);
    // 推論結果を記録するだけで、車体、ジンバル、LED には何も送信しない。
    std::fprintf(stderr, "PLAN case=%s x=%.0f y=%.0f diameter=%.1f forward=%+.3f "
                 "turn=%+.3f yaw=%+.3f pitch=%+.3f rgb=(%.2f,%.2f,%.2f)\n",
                 s.name, s.x, s.y, s.diameter, output[0], output[1], output[2],
                 output[3], output[4], output[5], output[6]);
    // USER CODE END plan
}
