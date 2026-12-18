# 15　画像認識と行動計画のプロセス間通信

## アプリ境界

`sdk/examples/s1-ball-follow/pair.py` が2個のプロジェクトを生成する。認識側は 640×360 YUY2（1行 1280 バイト）の入力から CNN と注意機構で20個の float32 を生成する。計画側はそれにジンバル角を加え、行動と球の状態、LED 色を推定する。画像そのものは計画側に渡さない。

生成時に vision.json の SHA-256 と plan.json の encoder_sha256 を照合し、重みの和集合が visual.json と一致することを確認する。実行時のトピックは機体名前空間配下の `local/pair_features` で、`sensor_msgs/msg/Image`（32FC1、20列1行）として送る。`header.stamp` は撮影時刻、`header.frame_id` は認識モデルのハッシュ先頭64ビットの10進表記で、受信側はこれを照合する。この値は組合せの識別用で、送信者認証には使えない。

## 通信

両アプリとも rclcpp の `create_publisher` と `create_subscription` だけを使う。共有メモリは LWRCL が内部で使う。

| 項目 | Native | Zenoh |
|---|---|---|
| カメラ | 機体内中継が camera/gal_yuy2 を受信し FixedImage360pYuy2 を渡す | `create_subscription<sensor_msgs::msg::Image>`（QoS 1）で camera/gal_yuy2 を受信する |
| アプリ間 | 認識側の中継（native_to_zenoh）→ Zenoh → 計画側の中継（zenoh_to_native）。中継は型、サイズ、時刻、識別子を検査する | 同じ機体内のアプリ同士で、Zenoh の共有メモリを通る |
| 受信判定 | 型、サイズ、識別子 | `rclcpp::MessageInfo` の `delivery_path` が `SharedMemory` であることと、型、サイズ、識別子 |

Zenoh では、送信側の LWRCL がメッセージを共有メモリへ直接シリアライズし、受信側はその領域から `sensor_msgs::msg::Image` に復元する。画素と特徴量は、送信時と受信時にそれぞれ1回コピーされる。

## 時刻とログ

計画周期は20 ms。関節と画像は撮影・取得から100 ms以内の値を使う。欠損、未来時刻、非有限値を拒否する。tx と rx は送受信に成功したサンプル数を60件ごとに出す。track の samples は関節と組み合わせて処理した新しい画像の件数で、30件ごとに出す。2行間の samples の差を ms の差で割り1000倍すると処理 Hz になる。age_us は撮影からの経過時間で、CNN 推論やタイマー待ちを含む。SHM 単体の遅延はこの値からは求められない。

認識用と計画用を個別に deploy すると、機体には停止状態で2件が登録される。start は指定した登録名の current を起動する。ball-plan は指令を出さない。ball-drive は独立した駆動用計画アプリで、認識側を残して ball-plan を停止した後に登録する。start --supervised は登録済みのファイルを照合し、Wi-Fi 接続を監視して実行する。切断時は実行を終了し、登録は残る。
