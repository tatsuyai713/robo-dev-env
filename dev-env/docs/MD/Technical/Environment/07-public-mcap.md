# 07　ロボット学習の公開 MCAP サンプル

`/samples/public-mcap/` に、遠隔操作や手作業の記録を 4 件置いています。取得元の SHA-256 は `config/public-mcap.tsv` に固定してあります。新しくチェックアウトした環境でサンプルを取得するには、`./scripts/prepare-assets public-mcap` を実行してください。ダウンロードと検証は、コンテナの中で行います。

これらの記録は、時刻付きの観測と動作や映像を使った模倣学習、オフライン学習向けのデータ処理を試すのに使えます。学習器が必要とする報酬、終了条件、動作の変換は、データセットの仕様に合わせて定義してください。

| ファイル | 内容 | 時間 | エンコーディング | 出典 |
|---|---|---:|---|---|
| `telexperience/fold-tshirt.mcap` | DualArxR5a の T シャツ折り。カメラ、関節状態・指令、手先目標 | 60.9 秒 | CDR | [TeleXperience FoldingTShirt](https://huggingface.co/datasets/io-intelligence/FoldingTShirt_DualArxR5a_Samples) |
| `abc-130k/put-screwdriver-in-bin.mcap` | ドライバーを容器に入れる双腕遠隔操作 | 4.6 秒 | Protobuf / JSON | [Voxel51 版 ABC-130k](https://huggingface.co/datasets/Voxel51/ABC-130k) |
| `abc-130k/organize-fruits.mcap` | 果物をボウルに並べる双腕遠隔操作 | 9.5 秒 | Protobuf / JSON | [Voxel51 版 ABC-130k](https://huggingface.co/datasets/Voxel51/ABC-130k) |
| `labelbox/arrange-pans.mcap` | 調理器具を並べる手作業を収録したマルチカメラデータ | 61.9 秒 | Protobuf | [Labelbox Robotics Datasets](https://huggingface.co/datasets/Labelbox/robotics-datasets) |

```bash
./scripts/run-dev setup --headless  # 初回のみ
./scripts/run-dev start
```

[tatsuyai713/mcap-navigator](https://github.com/tatsuyai713/mcap-navigator) を利用した [MCAP Navigator](https://127.0.0.1:8081/) を開き、左側の `samples/public-mcap` からファイルを選びます。ファイルを切り替えたあとは、Image パネルで映像トピックを選び直してください。たとえば TeleXperience では `/camera_low/color/image_raw/compressed` を選べます。

各ファイルのヘッダーとトピック情報を ROS 2 で調べるには、次を実行します。

```bash
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 bag info -s mcap \
  /samples/public-mcap/telexperience/fold-tshirt.mcap
```

TeleXperience の記録については、カメラトピックだけをローカルの検証用名前空間に再生し、ROS 2 の購読側で JPEG フレームを受信できるところまで確かめてあります。

Protobuf や JSON の記録は、ナビゲーターで中身を見られます。ROS 2 のトピックとして公開する場合は、対応するメッセージ型に変換する必要があります。

## MCAP Navigator のストレージ

[6ec6882](https://github.com/tatsuyai713/mcap-navigator/commit/6ec688249f09f5fc240f106b69009316bf6d8a34) の Web UI と配信サーバーを使っています。左ペインの色と選択状態は、Lichtblick のテーマに合わせて変わります。既定のストレージは、ローカルの `samples` と `recordings` です。Microduck の記録は、`samples → microduck` から選ぶと再生が始まります。

### rclone 経由の読み取り

この設定は、必要な場合だけ行えば構いません。ホストで `dev-env` に移動し、次のコマンドで専用の接続設定を作ります。認証情報は、Git にもイメージにも入らない場所に保存します。

```bash
config_dir="${ROBOT_NAVIGATOR_CONFIG:-$HOME/.config/robot-dev-env/navigator}"
mkdir -p -m 700 "$config_dir"
docker run --rm -it --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$config_dir:/config" --entrypoint rclone robot-dev-lichtblick:local \
  --config /config/rclone.conf config
```

続いて、同じディレクトリの `sources.json` に、表示名と読み取り対象を書きます。次の例は、rclone に `archive` を登録してある場合です。

```json
{
  "Robot archive": "archive:my-bucket/recordings"
}
```

`./scripts/workspace up -d --no-deps --no-build --pull never --force-recreate mcap-navigator` で設定を読み込み直し、ブラウザを更新すると、左ペインの **Storage** で接続先を選べるようになります。設定ディレクトリは、通常の起動では読み取り専用でマウントします。サービスは対話式のパスワード入力に対応していません。接続先に許可する操作は、録画フォルダの一覧取得と読み取りだけにしてください。なお、ローカルの Navigator にアクセスできるユーザーは、ここで設定した録画も見られます。
