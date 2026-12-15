# ロボットを動かし、学習して、実機で確かめる

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミスや書き込み中の電源断、予期しない不具合により、最悪の場合、機体が起動せず復旧できなくなります。**実機への SDK 導入・設定変更・操作は、すべてご自身の責任で行ってください。** 事前に復旧手順を確認し、リスクを受け入れられない場合は PC 上のシミュレーションだけをご利用ください。

最初は PC だけで試せます。機種を選び、最初のデモで Lichtblick に動きが表示されることを確認してください。

| 機種 | 最初のデモ | 手順書 |
|---|---|---|
| Microduck | [立ち上がりと歩行を観測](dev-env/docs/MD/User/Microduck/01-drive.md) | [全章](dev-env/docs/MD/User/Microduck/00-start.md) |
| RoboMaster S1 | [走行とカメラを観測](dev-env/docs/MD/User/RoboMaster-S1/01-drive.md) → [C++ アプリを作る・実機なしで推論を試す](dev-env/docs/MD/User/RoboMaster-S1/02-project.md) | [全章](dev-env/docs/MD/User/RoboMaster-S1/00-start.md) |

## 初回の起動

Ubuntu 24.04 の PC で Docker Engine と Compose v2 を準備し、このディレクトリで実行します。

```bash
./dev-env/scripts/run-dev setup  # 初回のみ
./dev-env/scripts/run-dev gui
```

端末に表示された KDE の URL を開き、セットアップで指定したパスワードでログインします。RoboMaster S1 はブラウザ内の KDE で **Konsole** を開き、次を実行します。Microduck は [初回デモの手順](dev-env/docs/MD/User/Microduck/01-drive.md) を参照してください。

```bash
s1 demo
```

## 操作を終えたら

デモは自動で停止し、MCAP を保存します。記録先は端末に表示されます。接続先の再表示は `./dev-env/scripts/run-dev urls`、診断は `./dev-env/scripts/run-dev doctor`、環境の停止は `./dev-env/scripts/run-dev stop` です。

## 次のステップ

[機種ごとの手順書](dev-env/docs/MD/User/README.md) で、MuJoCo または Isaac Sim での学習、C++ プログラムの作成、SIL、配布、記録の比較まで進めます。

[共通の推論 API](dev-env/docs/MD/Technical/Environment/17-policy-api.md) ｜ [詳細技術資料](dev-env/docs/MD/Technical/README.md) ｜ [調査記録](dev-env/docs/MD/Research/README.md)

## OSS・第三者提供物

[ライセンス一覧](dev-env/docs/MD/LICENSES.md)
