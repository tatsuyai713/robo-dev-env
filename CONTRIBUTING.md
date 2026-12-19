# 開発に参加する（Contributing）

このリポジトリへの修正や提案の出し方をまとめています。English summary is at the end.

## 始める前に

- 開発環境の準備は [README.md](README.md) と [ユーザーガイド](docs/MD/User/README.md) の手順どおりです。
- 実機（RoboMaster S1、Microduck）がなくても、PC のシミュレーション（SIM）だけで開発と確認ができます。
- 不具合の報告や提案は GitHub の Issue に書いてください。脆弱性は Issue に書かず、[SECURITY.md](SECURITY.md) の手順で報告してください。

## 変更の進め方

1. `main` から作業用のブランチを作ります。
2. 変更します。守ることは次のとおりです。
   - ユーザーが書くコード（ひな形、例題）は rclcpp の API だけで書きます。通信方式（Zenoh、Native）や SIM と実機の違いで分岐するコードは入れません。rclcpp にある機能が LWRCL にないときは、LWRCL 側を直します。
   - 画面に出る文、ひな形のコメント、ドキュメントは日本語で、初めての人が読んで分かる書き方にします。
   - 動作を変えたら、同じ変更の中でドキュメント（`docs/MD`）とテスト（`sdk/tests`）も直します。
   - ドキュメントには今の状態だけを書きます。変更の経緯はコミットメッセージに書きます。
   - 実機で確かめていない動作は、ドキュメントにそう書きます。
3. 下の「確認」を実行します。
4. プルリクエストを出します。何を変えたか、どう確かめたか、実機で確かめたかどうかを書いてください。

## 確認

リポジトリのルート（`/robo-dev-env`）で実行します。

```bash
python3 -m unittest discover -s sdk/tests
(cd sdk && python3 -m pytest sim/learning tests/test_visual_ppo.py tests/test_app_cli.py -q -p no:cacheprovider)
python3 dev-env/scripts/pdf/check.py
```

通信や SIM に関わる変更では、次も実行します。CI では動かない確認です（内容は [ci/README.md](ci/README.md)）。

```bash
bash sdk/tests/pair/run.sh
bash sdk/tests/onboard_relay/run.sh
bash sdk/tests/onboard_relay/group.sh
bash sdk/tests/rclcpp_conformance/run.sh
bash sdk/tests/sim_nodes/run.sh
```

ドキュメントを変えたら、PDF も作り直します。

```bash
bash ci/pdf.sh
```

## 実機を動かす変更

車輪やジンバルを動かす変更は、先に SIM で確かめてください。実機では、車輪を浮かせるか広い場所で、すぐ止められる状態で試します。機体を止める仕組み（ベンチの許可、指令の時間切れ、速度の上限）を緩める変更は、理由と確認方法をプルリクエストに書いてください。

## 第三者のソフトウェアと素材

第三者のコード、モデル、画像を追加するときは、ライセンスを確かめ、[ライセンス一覧](docs/MD/LICENSES.md) に版とライセンスを追記します。商用利用に制限があるものは、同じ文書の「商用利用で注意が要るもの」にも追記します。

## ライセンス

このリポジトリは [Apache License 2.0](LICENSE) です。プルリクエストを出した変更は、同じライセンスで提供したものとして扱います（Apache License 2.0 の第 5 条）。第三者の提供物は、それぞれのライセンスに従います。

## English summary

- Report bugs and proposals as GitHub issues. Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).
- Work on a branch from `main`. User-facing code (templates, examples) must use only the rclcpp API, with no branches on backend or SIM/robot; fix LWRCL instead when an rclcpp feature is missing.
- Update docs (`docs/MD`, Japanese) and tests (`sdk/tests`) together with behaviour changes. State plainly what was not verified on hardware.
- Run the checks listed above before opening a pull request.
- Contributions are accepted under the [Apache License 2.0](LICENSE).
