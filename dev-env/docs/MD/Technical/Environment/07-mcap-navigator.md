# 07　MCAP Navigator で記録を見る

[tatsuyai713/mcap-navigator](https://github.com/tatsuyai713/mcap-navigator) を利用した [MCAP Navigator](https://127.0.0.1:8081/) で、S1 と Microduck の記録を再生します。先に開発環境を起動してください。

```bash
./scripts/run-dev setup --headless  # 初回のみ
./scripts/run-dev start
```

左側の `samples` には [同梱の走行例](../../../../../samples/README.md)、`recordings` には新しく保存した記録が表示されます。ファイルを切り替えたあとに映像が出ない場合は、Image パネルで映像トピックを選び直してください。

## ストレージ

[1dc6ce2](https://github.com/tatsuyai713/mcap-navigator/commit/1dc6ce2631fc4256b93c4f0d8eea6354def3b716) の Web UI と配信サーバーを使っています。左ペインの色と選択状態は、Lichtblick のテーマに合わせて変わります。既定のストレージは、ローカルの `samples` と `recordings` です。Microduck の記録は、`samples → microduck` から選ぶと再生が始まります。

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
