# 20　作業データの置き場所（workspace）

この開発環境で **自分が作るもの、残しておくもの** は、すべてこのフォルダに入ります。`s1` と `duck` のコマンドが、ここにフォルダを作ります。作業領域は Git 管理外です。ホストでは `ROBOT_USER_WORKSPACE` で保存先の絶対パスを指定できます。新規環境は `$XDG_DATA_HOME/robo-dev-env/workspace`（既定は `~/.local/share/robo-dev-env/workspace`）を使用します。自分が所有するチェックアウトに作業済みの workspace がある場合はその場所を使用します。デスクトップ内では `/robo-dev-env/workspace` にマウントします。

| フォルダ | 中身 | 扱い |
|---|---|---|
| `s1/app/名前/` | `s1 project new 名前` で作った S1 のアプリ。使い方は中の README.md | **編集する**（io.yaml と、app.hpp・node.hpp の USER CODE 区画） |
| `s1/training/名前/` | `s1 project new 名前 --training` で作った学習用プロジェクト。使い方は中の README.md | **編集する**（io.yaml、model.py、train.py、task.py、reward.py） |
| `s1/results/training/名前/` | 学習済みモデルと、その試験結果 | 見る。必要なら残す |
| `s1/results/ball-follow/学習名/` | ボール追従の学習（`bash sdk/training/ball-follow/sim.sh`）の結果。`vision.json`（認識）、`plan.json`（計画）、`visual.json`（両方をまとめた重み）、`metrics.jsonl`、`play` の記録（`play-エンジン.npz` など）、`run` が確認に通ったあとに書く `vision.onnx`、`plan.onnx`、`gate.json` | 見る。`s1 project new 名前 --example ball-follow\|ball-drive --from 学習名` が読む |
| `s1/results/sessions/名前/` | アプリの SIM 試験と実機試験の結果 | 見る。必要なら残す |
| `s1/results/recordings/` | `s1 lichtblick` や `s1 demo` で保存した記録（MCAP） | 見る。必要なら残す |
| `microduck/app/名前/` | `duck project new 名前`（`--from 学習名`、`--cmake` も）で作った Microduck のアプリ。使い方は中の README.md（`--cmake` のアプリにはありません） | **編集する**（io.yaml と USER CODE 区画。`--cmake` のアプリは `src/behavior.cpp`） |
| `microduck/training/名前/` | `duck project new 名前 --training` で作った学習用プロジェクト。使い方は中の README.md | **編集する**（io.yaml、model.py、train.py、task.py、reward.py） |
| `microduck/results/training/名前/` | 学習済みモデルと、ビルド用に生成される `project/` | 見る。必要なら残す |
| `microduck/results/sessions/名前/` | 実機試験の結果 | 見る。必要なら残す |
| `microduck/results/recordings/` | SIM と実機の記録（MCAP） | 見る。必要なら残す |
| `microduck/results/walk/` | 歩行ポリシーの学習結果 | 見る。必要なら残す |
| `archive/` | 保管用の実験結果。通常のビルドと実行では参照しません | 不要なら消してよい |
| `settings/` | `s1 config`、`duck config` の設定と、S1 の登録情報（`s1-pair/`） | コマンドで変更する |

## ノードを持つ S1 のプロジェクト

`s1 project new P` で作ったプロジェクトに `s1 project node add P NODE` でノードを加えると、`s1/app/P/` は次の並びになります（[s1-project](../../../../sdk/tools/s1-project) の `add_node`）。最初のノードを加えるときに、`P/` 直下の `io.yaml` と `CMakeLists.txt` は消され、`P/` はノードをまとめるだけのフォルダになります。io.yaml を編集したか、生成をしたプロジェクトには、ノードを加えられません。

```text
s1/app/P/
├── project.json      ノードの一覧（"nodes": ["vision", "plan"]）
├── README.md         プロジェクトの説明（README-project.md から）
├── vision/           ノード 1 つ分。ふつうのアプリと同じ中身
│   ├── io.yaml       runtime: ipc_group: P が入る
│   ├── CMakeLists.txt
│   ├── project.json  "project": "P"、"node": "vision"
│   ├── README.md
│   └── app.hpp、node.hpp、main.cpp、signals.cmake など（s1 project generate が作る）
└── plan/             もう 1 つのノード
```

ノード名は英小文字で始まる 1〜16 文字の英小文字・数字・`_` で、`-` は使えません。ノードを持つプロジェクトの名前は 32 文字まで（IPC グループ名に使うため）、機体の登録名 `P-NODE` は 49 文字までです。機体には、ノードごとに `P-NODE` の名前で登録されます。

## 消してはいけないもの

`settings/s1-pair/` には、S1 との接続に使う鍵と、導入前に機体から取ったバックアップが入っています。消すと、USB での登録をやり直す必要があり、バックアップは元に戻せません。

## ほかのフォルダとの違い

| 場所 | 中身 |
|---|---|
| `workspace/` | 自分のファイル。**バックアップするのはここだけ** |
| `dev-env/artifacts/` | ビルド結果とキャッシュ。消しても、セットアップとビルドをやり直せば元に戻ります |
| `samples/` | 同梱のサンプル。通常は編集しません（KDE の desktop からは読み取り専用。dev などの開発系のコンテナからは書き込めるので、消したり上書きしたりしないでください） |
| `sdk/`、`dev-env/` | 開発環境そのもの。通常は編集しません |

KDE デスクトップでは、**Workspace** のアイコンからこのフォルダを開けます。開発コンテナの中でも、ホストと同じ並びの `/robo-dev-env/workspace` です。記録は、MCAP Navigator の **recordings** に同じ並びで表示されます。
