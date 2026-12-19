#pragma once
// =============================================================================
// floor.hpp　この例題だけの確認：見えたものは「床の上のボール」として筋が通るか
// =============================================================================
//
// 小さな CNN は、ボールと同じ色の壁や板も「ボールらしい」と答えることがあります。しかし床に置いたボールは、
// 画面のどの行に写るかで距離が決まり、見かけの直径も決まります。そこで次のものは見えていない扱いにします。
//   - 地平線より上に写っている（床のボールは必ず地平線より下に写る）
//   - 写っている行にしては大きすぎる（遠くの壁一面、色のパネル）
// 小さすぎるのは認めます（画面の端で欠けたボール、一部が隠れたボール）。
// 半径 5 cm のボールを床に置く前提の、この例題だけの確認です。ほかのアプリには必要ありません。
//
// カメラとジンバルの寸法は pair_model.hpp の値です（s1 project new が学習結果から書き出す。学習側の
// sdk/training/ball-follow/optics.py と同じ数値）。レンズは校正していない（焦点距離が ±10% ほど違うかも
// しれない）ので、余裕を大きめに取っています。
#include "pair_model.hpp"
#include <cmath>

constexpr float floor_angle_margin = .06f;  // 見下ろす角度の余裕 rad（3.4 度）
constexpr float floor_size_ratio = 2.f;     // 見かけの直径が、床のボールの何倍までなら認めるか
constexpr float floor_size_slack = 8.f;     // さらに足す余裕（画素）。CNN は 8×8 画素のマス単位で見るため
constexpr float floor_edge_ratio = 1.25f;   // 画面の下の端にかかったものの上限（下の説明）

// 床の上のボールの中心が画面の (u, v) に写っているとしたら、直径は何画素に見えるはずか。地平線より上なら 0。
// tilt はジンバルの上下の角度 rad（joint_states の position[5]、下向きが正）です。
inline float floor_diameter(float u, float v, float tilt) {
    // カメラの高さ。ジンバルを下に向けると、カメラは回転軸の周りを回って少し下がります
    const float height = PAIR_PIVOT_HEIGHT_M + PAIR_CAMERA_ABOVE_M * std::cos(tilt) - PAIR_CAMERA_AHEAD_M * std::sin(tilt);
    // 画素 (u, v) を通る光線が、水平から何度下を向いているか（見下ろす角度）
    const float axis = tilt - PAIR_CAMERA_UPTILT_RAD;
    const float right = (u - 320) / PAIR_FOCAL_PX, down = (v - 180) / PAIR_FOCAL_PX;
    const float forward = std::cos(axis) - down * std::sin(axis), drop = std::sin(axis) + down * std::cos(axis);
    const float depression = std::asin(drop / std::sqrt(forward * forward + drop * drop + right * right)) + floor_angle_margin;
    if (!(depression > 0)) return 0;  // 地平線より上
    // 光線がボールの中心の高さに届くまでの距離と、そこでの見かけの直径
    const float range = (height - PAIR_BALL_RADIUS_M) / std::sin(depression);
    if (!(range > PAIR_BALL_RADIUS_M)) return 2 * PAIR_FOCAL_PX;  // カメラのすぐ前
    return 2 * PAIR_FOCAL_PX * std::tan(std::asin(PAIR_BALL_RADIUS_M / range));
}

// 中心 (x, y)、直径 size（画素）に見えたものが、床の上のボールとして筋が通るか。
inline bool on_floor(float x, float y, float size, float tilt) {
    if (!std::isfinite(x) || !std::isfinite(y) || !std::isfinite(size) || !std::isfinite(tilt)) return false;
    const float expected = floor_diameter(x, y, tilt);
    if (!(expected > 0)) return false;  // 地平線より上
    if (y + size / 2 >= 360 - floor_size_slack) {
        // 画面の下の端にかかったもの（ジンバルを下に向ける前に見た近くのボール）は、見えている部分の中心が
        // 本当の中心より上に来るので、写っている行では確かめられません。中心が画面のすぐ下にある床のボール
        // （その列でまだ一部が見える、いちばん近いもの）の floor_edge_ratio 倍までを認めます。
        const float edge = floor_diameter(x, 360, tilt);
        return size <= floor_edge_ratio * floor_diameter(x, 360 + edge / 2, tilt) + floor_size_slack;
    }
    return size <= floor_size_ratio * expected + floor_size_slack;
}
