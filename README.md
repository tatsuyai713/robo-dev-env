# robo-dev-env

Microduck と RoboMaster S1 向けの開発環境と SDK です。Docker で開発用デスクトップを起動し、シミュレーション、学習、C++ アプリのビルド、実機への配布を行えます。動作の観測には Lichtblick、記録には MCAP を使います。

## セットアップ

Ubuntu 24.04 の PC に Docker Engine と Compose v2 を用意し、リポジトリ直下で実行します。

```bash
./dev-env/scripts/run-dev setup  # 初回のみ
./dev-env/scripts/run-dev gui
```

端末に表示された KDE の URL をブラウザで開き、ホストのユーザー名とセットアップ時のパスワードでログインします。

## デモ

| 機種 | デモ | ガイド |
|---|---|---|
| Microduck | [立ち上がりと歩行](dev-env/docs/MD/User/Microduck/01-drive.md) | [Microduck](dev-env/docs/MD/User/Microduck/00-start.md) |
| RoboMaster S1 | [走行とカメラ映像](dev-env/docs/MD/User/RoboMaster-S1/01-drive.md) | [RoboMaster S1](dev-env/docs/MD/User/RoboMaster-S1/00-start.md) |

デモは PC のシミュレーターで動きます。S1 のデモは KDE の Konsole からも起動できます。

```bash
s1 demo
```

デモの終了時に MCAP が保存され、保存先が端末に表示されます。

URL の再表示は `./dev-env/scripts/run-dev urls`、診断は `./dev-env/scripts/run-dev doctor`、停止は `./dev-env/scripts/run-dev stop` を使います。

> **警告｜RoboMaster S1 が使用不能になるおそれがあります**
>
> 操作ミス、書き込み中の電源断、不具合により、機体が起動せず復旧できない場合があります。実機への SDK 導入、設定変更、操作はご自身の責任で行い、作業前に復旧手順を確認してください。PC 上のシミュレーションも利用できます。

## ドキュメント

- [ユーザーガイド](dev-env/docs/MD/User/README.md)・[S1 の C++ アプリと学習プロジェクト](dev-env/docs/MD/User/RoboMaster-S1/02-project.md)
- [技術資料](dev-env/docs/MD/Technical/README.md)・[共通の推論 API](dev-env/docs/MD/Technical/Environment/17-policy-api.md)
- [試験・調査記録](dev-env/docs/MD/Research/README.md)・[ライセンス一覧](dev-env/docs/MD/LICENSES.md)
