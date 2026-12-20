# 08　純正の学習 → ONNX → SIM2SIM → 実機（Microduck）

[第 16 章　純正 SIM のライブ表示・MCAP と実機での試験・復帰](16-stock-operation.md)

自作の関節 PPO を純正 robotd で検証する手順は [第 15 章](15-stock-compatibility.md) にあります。

Pollen Robotics が公開している学習コード（microduck_rl）と制御プログラム（robotd）を、そのまま使う手順です。01〜07 の目標追従モデルとは別の流れで、歩行モデルそのものを GPU で学習し、純正の robotd に入れて動かします。すべて `duck stock` から実行します。

| 段階 | コマンド | 使う upstream の道具 | 結果 |
|---|---|---|---|
| 準備 | `duck stock setup` | microduck_rl の `uv.lock` | 学習イメージと Python 環境 |
| 学習 | `duck stock train` | mjlab の `train`（GPU） | `model_N.pt`、学習ログ、manifest.json |
| 書き出し | `duck stock export` | microduck_rl の `scripts/export.py` | 正規化込みの `NAME.onnx` |
| SIM2SIM | `duck stock sim` | robotd `--sim` と MuJoCo の機体 | MCAP と判定 |
| 実機 | `duck stock deploy` で転送後に | `robotctl policy load` | 機体のスロットに新しいモデル |

コマンドはホスト PC の端末でも、ブラウザの KDE の端末（Konsole）でも同じように使えます。結果は `workspace/microduck/results/stock/NAME/` にまとまります。

## 準備

NVIDIA GPU と NVIDIA Container Toolkit が必要です。初回は学習イメージ（約 7 GB）と PyTorch などの取得に数分かかります。

```bash
duck stock setup
duck stock tasks
```

`tasks` は upstream に登録されている学習タスクと、そのモデルが入る robotd のスロットを表示します。歩行は `walk` スロットに入ります。同梱の歩行モデル `velstand.onnx` は、upstream の[設計資料](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/design/simulation.md#L366-L370)によると `Mjlab-VelStand-Rough-Backlash`（バックラッシュのある機体モデル）で学習されています。

## 学習する

最初は小さな設定で一巡させ、環境が動くことを確かめます。

```bash
duck stock train walk01 --task Mjlab-Velocity-Flat-MicroDuck --envs 256 --iterations 5
```

端末に upstream の学習器の表示がそのまま流れます。`[INFO] Training with: device=cuda:0` と `"cuda:0" : "NVIDIA ..."` の行で、シミュレーションと学習が GPU で動いていることがわかります。W&B のアカウントは不要です（TensorBoard 形式で保存します）。

並列環境数 `--envs` は GPU のメモリに合わせます。この PC（RTX A2000 Laptop 8 GB、他の作業と共用）での実測です。

| 並列環境数 | GPU メモリ（学習コンテナ） | 1 反復 | steps/s |
|---:|---:|---:|---:|
| 256 | 0.5 GB | 1.10 s | 5,600 |
| 1024 | 1.1 GB | 1.99 s | 12,400 |
| 2048 | 1.9 GB | 2.81 s | 17,500 |

続きから学習するときは `--resume` を付けます。学習中は Ctrl+C で止められ、それまでのチェックポイントは残ります。

```bash
duck stock train walk01 --task Mjlab-Velocity-Flat-MicroDuck --envs 2048 --iterations 500 --resume
duck stock list
```

学習結果を目で見るときは `duck stock play walk01` を実行します。upstream の Viser ビューアが起動し、KDE の Chrome に表示されます（ホストのブラウザでは `http://127.0.0.1:8090/`）。`train` に `--view` を付けると、学習の後に続けて開きます。

## ONNX に書き出す

```bash
duck stock export walk01
```

最新の `model_N.pt` を upstream の書き出し処理で ONNX にします。観測（歩行ポリシーへの入力。関節角、関節速度、IMU、指令などを並べた数値）の正規化（値の大きさをそろえる計算）はモデルに組み込まれます。書き出した後、robotd が読み込むときと同じ規則（観測 65→行動（ポリシーの出力。関節の目標角を決める値）15 の `mouth-v1`、または 61→14 の `legacy`、メタデータの `layout` と `mouth`）で検査し、合わなければ失敗にします。`--checkpoint 300` のように番号を指定することもできます。

## SIM2SIM で確かめる

書き出したモデルを、この環境の robotd SIM の `walk` スロットに入れて歩かせます。`duck sim` と同じセッションを使うので、トピックと記録の形式も同じです。

```bash
duck stock sim velstand
duck stock sim walk01 --live
```

1 行目は、同梱の `velstand.onnx` で比較の基準を取ります。2 行目の `--live` は、KDE の Lichtblick で動きを見ながら実行します。終わると次のような判定を表示します。

```text
=== SIM2SIM 判定 ===
robotd の受け入れ  OK  (legacy, スロット walk)
walk で動いた通知  749 / 1000 件  (policy 別 {'homing': 101, 'sit': 100, 'rise': 50, 'walk': 749})
転倒              なし  (fallen 通知 0 件, 胴体高さ 0.068 → 最小 0.059 → 最後 0.116 m)
前進              指令 2.596 m (0.2 m/s × 12.98 s) に対し 真値 1.297 m (直線距離 1.333 m)
```

robotd は着座から起き上がり、約 7 秒後から前進指令（既定 0.2 m/s）を受けます。真値は MuJoCo の機体の位置で、robotd の推定とは別に記録しています。上は同梱モデルの実測で、指令の約半分の距離を転倒せずに歩きました。この PC で `Mjlab-Velocity-Flat-MicroDuck` を 2048 環境・500 反復（約 26 分）学習したモデルは、同じ条件で転倒せずに 1.6 m 進みました（SIM だけの結果で、旋回や実機は試していません）。5 反復ほどの短い学習のモデルは転倒しますが、それでも「受け入れ OK」と記録ができていれば、ここまでの経路は動いています。MCAP は `workspace/microduck/results/recordings/` に保存され、[07](07-review.md) の手順で比べられます。

## 実機に入れる

**機体が動きます。** 台に載せて支え、周囲を空け、いつでも電源を切れるようにしてから実行します。純正の資料（[cheatsheet](https://github.com/pollen-robotics/microduck/blob/7ebe9ae24e0d6847e776a194e0cbf151ce570cd4/docs/robot/cheatsheet.md#L335-L337)）によると、歩行中に入れ替えると、機体はいったん初期姿勢に戻ってから歩行を続けます（本 SDK では実機で試していません）。

[01 の SSH 接続確認](01-drive.md) を済ませておきます。`microduck@robot-host` は実際の接続先に置き換えます。

```bash
duck stock deploy walk01 microduck@robot-host
# 適用するときだけ、表示された ssh 行をここで別途実行します。
duck policies microduck@robot-host
duck stock reset microduck@robot-host --slot walk
```

deploy は ONNX を機体の `~/policies/` に SHA-256 を含むファイル名で転送し、ハッシュを照合します。この時点ではスロットは変わりません。適用時は表示された SSH コマンドを実行して robotctl policy load を呼び、duck policies で確認します。reset で標準モデルに戻せます。

robotd そのものを自分で変更して機体に入れる場合は `duck stock push` を使います。開発用の署名鍵と開発ボードが必要なので、まず `duck stock push microduck@robot-host --check` で条件を確かめてください。

## 実機がないとき

`duck stock fake-robot up` で、機体の代わりになる疑似機体（Debian 13 のコンテナで robotd を SIM で実行）を起動できます。モーターはないので、実機での歩行の確認にはなりません。

新しい端末で起動し、表示された `export` の行をその端末に貼り付けて実行します。次はホスト PC での例です。KDE の端末では、接続先を表示どおり `microduck@duck-fake-robot` に置き換えます。

```bash
duck stock deploy walk01 microduck@127.0.0.1
# 適用するときだけ、表示された ssh 行をここで別途実行します。
duck policies microduck@127.0.0.1
duck stock reset microduck@127.0.0.1 --slot walk
duck stock fake-robot down
```

練習が終わったら、この端末を閉じてください。疑似機体用の SSH 鍵やポートの設定が端末に残るためです。

**この章の手順のうち、確認できているのは SIM と疑似機体までです。** 実機での `deploy` と `push` は、まだ実機で試していません。

---

[この機種の目次に戻る](00-start.md)
