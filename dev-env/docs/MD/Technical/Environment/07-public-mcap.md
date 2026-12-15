# 07　ロボット学習の公開 MCAP サンプル

`/samples/public-mcap/` に、遠隔操作や手作業の記録を 4 件保存しました。取得元の SHA-256 は `config/public-mcap.tsv` に固定しています。新しいチェックアウトでサンプルを取得するには `./scripts/prepare-assets public-mcap` を実行します。ダウンロードと検証はコンテナ内で行います。時刻付きの観測・動作や映像を使った模倣学習、オフライン学習向けデータ処理の試験に使えます。学習器が要求する報酬・終了条件・動作の変換はデータセットの仕様に合わせて定義します。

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

[tatsuyai713/mcap-navigator](https://github.com/tatsuyai713/mcap-navigator) を利用した [MCAP Navigator](https://127.0.0.1:8081/) を開き、左側の `samples/public-mcap` からファイルを選びます。ROS 2 で各ファイルのヘッダとトピック情報を確認するには、次を実行します。

ファイルを切り替えた後は Image パネルで映像トピックを選び直してください。例として TeleXperience では `/camera_low/color/image_raw/compressed` を選択できます。

```bash
./scripts/workspace exec dev /usr/local/bin/robot-entrypoint ros2 bag info -s mcap \
  /samples/public-mcap/telexperience/fold-tshirt.mcap
```

TeleXperience の記録からカメラトピックだけをローカルの検証用名前空間に再生し、ROS 2 の購読側で JPEG フレームを受信できることを確認しました。

Protobuf / JSON の記録はナビゲーターで確認できます。ROS 2 トピックとして公開する場合は、対応するメッセージ型への変換が必要です。

## MCAP Navigator のストレージ

[7cbe4b8](https://github.com/tatsuyai713/mcap-navigator/commit/7cbe4b87a360f9583eabf38c25c36399e73e439b) の Web UI と配信サーバーを使います。左ペインの色と選択状態は Lichtblick のテーマに追従します。既定はローカルの `samples` と `recordings` です。Microduck の記録は `samples → microduck` から選択すると再生を開始します。

### rclone 経由の読み取り

設定は任意です。ホストで `dev-env` に移動し、次のコマンドで専用の接続設定を作成します。認証情報は Git とイメージの外に保存します。

```bash
config_dir="${ROBOT_NAVIGATOR_CONFIG:-$HOME/.config/robot-dev-env/navigator}"
mkdir -p -m 700 "$config_dir"
docker run --rm -it --user "$(id -u):$(id -g)" -e HOME=/tmp \
  -v "$config_dir:/config" --entrypoint rclone robot-dev-lichtblick:local \
  --config /config/rclone.conf config
```

同じディレクトリの `sources.json` に表示名と読み取り対象を指定します。次の例では rclone に `archive` を登録しています。

```json
{
  "Robot archive": "archive:my-bucket/recordings"
}
```

`./scripts/workspace up -d --no-deps --no-build --pull never --force-recreate mcap-navigator` で設定を再読込し、ブラウザを更新します。左ペインの **Storage** で接続先を選択できます。設定ディレクトリは通常起動時に読み取り専用でマウントします。サービスは対話式のパスワード入力に対応していません。接続先には録画フォルダーの一覧取得と読み取りのみを許可してください。ローカルの Navigator にアクセスできるユーザーは、設定した録画も閲覧できます。
