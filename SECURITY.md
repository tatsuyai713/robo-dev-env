# セキュリティ（Security Policy）

English summary is at the end.

## 脆弱性の報告

脆弱性を見つけたときは、公開の Issue やプルリクエストには書かず、GitHub の非公開の報告機能で知らせてください。

1. このリポジトリの GitHub のページで **Security** タブを開きます。
2. **Report a vulnerability** を押します。
3. 次の内容を書いて送ります。
   - 影響を受ける部分（ファイル、コマンド、機体側か PC 側か）
   - 再現の手順と、起きること
   - 使った版（コミット）と環境

報告は非公開で扱います。内容を確かめたうえで、対応の方針をその報告の中で返信します。修正を公開するまで、内容を公開しないでください。

## 対象

- このリポジトリのコード（`sdk/`、`dev-env/`、`ci/`）と、そこから作るイメージ、機体に入れるプログラム。
- 第三者のソフトウェア（[ライセンス一覧](docs/MD/LICENSES.md) に載っているもの）自体の脆弱性は、それぞれの配布元に報告してください。このリポジトリでの使い方に問題があるときは、ここに報告してください。

対応するのは `main` ブランチの最新の状態です。

## 使うときの前提

このソフトウェアは、信頼できる人だけが使う開発用のネットワークで使うことを前提にしています。

- 機体と PC の間の通信（ROS 2 のトピック）は、同じネットワークにいる機器から読み書きできます。機体をインターネットや不特定の人が使うネットワークにつながないでください。
- 機体を動かす指令は、PC 側が動作の許可（ベンチの許可）を持っている間だけ受け付け、速度の上限と時間切れで止まります。これは誤操作と通信断への備えで、悪意のある送信を防ぐ仕組みではありません。
- トピック名の `local/` は機体内で使う取り決めで、ネットワーク上の隔離ではありません。
- 実機を動かすときは、すぐ止められる状態で使ってください（`s1 estop`、電源）。

## English summary

Please do not report vulnerabilities in public issues or pull requests. Use GitHub private vulnerability reporting: open the **Security** tab of this repository and choose **Report a vulnerability**, with the affected component, reproduction steps and the commit you used. Only the latest `main` is supported. The software assumes a trusted development network: robot topics are readable and writable by any device on the same network, and the motion permission, speed limits and timeouts guard against mistakes and link loss, not against a malicious sender.
