# はじめに

最近、Physical AIだとかロボティクス関連の求人もずいぶん増えて、ちょっとしたバブルのようになっています。LLMも発展してきて、ちょっと自分でロボットを動かしてみるということも、比較的簡単にできるようになってきました。

そんな中、Microduckというロボットが発売され、まさに機械学習の勉強をするには良さげな感じです。UnitreeのGoシリーズとかが本当はよかったりするのかもしれませんが、いかんせんお高いですし。。。

ただまあ、Microduckもかなりお高いですし、今買ったら来年の6月以降ということなので、とりあえず私の手元にあって以前からずっと解析しているDJIのRoboMaster S1でなにかできないかといろいろ解析含めて進めました。

そもそもRoboMaster S1はメカナムホイールで前後左右に動けますし、ジンバルもカメラもあってLEDもあり、当然、機体の中にはこれらを制御するコンピュータも入っています。このコンピュータさえ乗っ取れれば、機械学習の勉強に使えそうな気がします。

ただやろうと思えば純正アプリでScratchやPythonのプログラムを書くことはできるので、無理やり何かをできそうではありますが、プロセス間通信とかちょっとハイレベルなことをしようとすると、S1のインテリジェントコントローラーの中で自分で書いたC++のプログラムを動かして、ROS 2からもあれこれ触ってみる、というようなことをしたくなってくるわけです。

しかも、[DJIのお知らせ](https://support.dji.com/help/content?customId=ja-jp03400007185&lang=ja&re=JP&spaceId=34)によると、RoboMaster S1のサポート終了日は2026年12月31日です。これでいきなりアプリが使えなくなるのかどうかはわかりませんが、ログインが必要なアプリなので、いつDJIが閉じてしまって、ただのガラクタになりかねません。

ということで、今回、RoboMaster S1やMicroduckを使って、強化学習を試したり、ROS 2と連携させて自作のアプリを動かしたりできる開発環境を作ってみました。

![黄色いボールを追うRoboMaster S1と奥の並列環境](./images/s1-pursuit.png)
*動作しているところ。Isaac Labで学習中に車体とボールの動きを記録して後で再考して作成。*

https://github.com/tatsuyai713/robo-dev-env

ちなみにですが、**Microduckの実機はまだ手元にないです。** なのでこちらは今のところSIMでの確認までです。

# 設計構想

かくいう私も、これまでROS 2は触ってきているわけですが、強化学習についてはほぼやってきておらず、Isaac Simとかの存在は知っていて、ROS 2との連携もできんのかいなという感じで、一昔前はROS 2 HumbleをUbuntu 20.04で使えるようにパッケージを公開してくれていて重宝したものです（おい。

まず最初に、例えばS1のカメラでボールを見つけて、それを追いかけるプログラムを作れないものかを考えます。

ROS 2を使っていると、まずカメラの画像をSubscribeして、ボールの位置をPublishするノードを作って、それを別のノードで受け取って車体を動かそうかな、とか考えるわけです。ただし、当然RoboMaster S1ではROS 2は使えないですし（ふっるいAndroid）、ましてやCPUリソースもかなりへぼいです。

そこで、以下のようなことができるようにしなければいけません。

- 何はともあれ実機でセンサデータを取得したり、機械学習を実行できるようにする
- いきなり動かせるわけがないので、実機がなくても、PC上でS1を動かしてアプリの開発ができる
- ROS 2でプログラムを書いている人向けで、SIMで学習したモデルを、普段書いているC++のノードの中から呼び出せる
- 実機で動かすために、SIMで試したアプリを、同じソースからS1用にクロスコンパイルできる
- 機体の中で処理を完結させつつ、PCからはROS 2で中のセンサーデータとかコマンドとかを見たり、記録したりできるようにする

# RoboMaster S1を何とかする

これまで私はRoboMaster S1のCANの解析や、WiFIの解析を行って、SDKを構築したりしてきました。（URLをここに書く）しかし、今回実機で実際に実行しないとWiFi経由で画像を飛ばしてPCで計算してコマンドをWiFiから送るというのでは、レイテンシ的にもかなり不利ですし、カメラデータを扱うのはかなり厳しくなると思います。ということで、今回内部のAndroidのROOTを取得して、内部の解析を（LLMが）進めて、内部で各種センサを扱っているところや、コマンドの出入り口を見つけて、独自のサービスを実装することで、実機の内部だけでRoboMaster S1を動作できるようにしています。（詳細はまた別途）

ということで、RoboMaster S1で内部のAndroid内に自作のAppを実行できる環境と、内部のデータを観測用にWiFiで外にROS 2互換で出力したりできるようになったので、この記事では、本題の強化学習をどう勉強できるようにするかを進めていきたいと思います。

とはいえ、いきなり学習となるとちょっと知識もなさ過ぎて大変なので、この章ではまずは動かすところを進めます。

1. PCの中に仮想のS1（SIM）を立ち上げて、センサのデータが流れてくるのを眺める
2. キーボードでそのS1を動かして、ROS 2のトピックをのぞく
3. 実機のS1をセットアップして、同じデータを実機からも眺める

1と2はS1を持っていなくても試せます。3は実機を持っている方向けですので、持っていない方は読み飛ばしていただいて大丈夫です。

## この環境で何ができるのか

まず最初に、このリポジトリで構築してできあがった環境で何ができるのかを書いておきます。

| できること | 詳細 |
|---|---|
| 仮想のS1を動かす | MuJoCoまたはIsaac Labの中のS1から、カメラ、IMU、車輪、ジンバル、バッテリーなどのデータが出てくる。床にボールを置いた世界も選べる |
| キーボードで運転する | キーボードでSIMのS1を前後左右、旋回、ジンバルまで動かす |
| C++のアプリを書く | 使いたい信号を `io.yaml` で選ぶと、SubscriberやPublisherのコードが生成される。自分は `rclcpp` のAPIで処理を書くだけ |
| 強化学習する | 報酬やモデルをPythonで書いて、複数台のS1を並列に走らせて学習する。PPOなどのひな形つき |
| 学習したモデルをC++から呼ぶ | 学習結果をONNXにして、onnx2cでCのコードに変換し、アプリに組み込む |
| 同じソースを実機で動かす | SIMで試したアプリをAndroid ARMv7向けにクロスコンパイルして、Wi-FiでS1に配布、起動、停止する |
| 見る、記録する、Debugする | SIMでも実機でも、Lichtblickでリアルタイムに見て、MCAPに記録して、MCAP Navigatorであとから再生する |
| Microduckでも同じことをする | `s1` を `duck` に変えると、ほぼ同じ流れでダックのSIMと学習が使える |

当然、SIMと実機でトピックの名前や型をそろえているので、SIMで動いたアプリを、ソースを書き換えずに実機に持っていけるようになっています。

## 開発環境を立ち上げる

Ubuntu 24.04（x86_64）のPCにGitとDocker Engine、Docker Compose v2を用意して、以下を実行します。

```bash
git clone --branch main https://github.com/tatsuyai713/robo-dev-env.git
cd robo-dev-env
./dev-env/scripts/run-dev setup
./dev-env/scripts/run-dev gui
```

3行目が初回だけのセットアップで、4行目が毎回の起動です。セットアップの途中で、開発用デスクトップにログインするためのパスワードを聞かれますので、自分で決めて入力します。初回はいろいろとダウンロードしたりビルドしたりしますので、かなり時間がかかりますが正常です（たぶん。

端末に表示されたURLをブラウザで開いてログインすると、KDEのデスクトップが立ち上がります。このデスクトップはDockerのコンテナの中で動いていて、ブラウザはその画面を映しているだけです。以降のコマンドは、基本的にこのデスクトップの中にあるRobot Development Terminalに入力します（いろいろ既に設定済みです。

![KDEデスクトップの上部に並ぶRoboMaster S1、Microduck、Lichtblick、MCAP Navigatorと端末のアイコン](./images/kde-desktop.png)
*開発環境のデスクトップ画面。上の段にある黒い端末のアイコンがRobot Development Terminal*

```bash
cd /robo-dev-env
s1 --help
duck --help
```

この環境では、RoboMaster S1を扱うときは `s1`、Microduckを扱うときは `duck` から始めます。`s1 --help` で一覧が、`s1 コマンド名 --help` で個別の説明が出ます。イメージ的にros2コマンドみたいに使えると思って下さい。


**コマンドリスト**

| コマンド | 説明 |
|---|---|
| `s1 demo` | SIMを立ち上げて、少し前進するデモをLichtblickで見る。記録もとる |
| `s1 teleop --sim --live` | SIMを立ち上げて、キーボードで運転する |
| `s1 topic list` / `echo` / `hz` | トピックの一覧、中身、更新頻度を見る |
| `s1 live` | 動いているS1をLichtblickで見る |
| `s1 record` | 動いているS1のデータをMCAPに記録する |

**プロジェクト関連**

| コマンド | 説明 |
|---|---|
| `s1 project new 名前` | C++アプリのひな形を作る |
| `s1 project generate 名前` | `io.yaml` で選んだ信号から、通信のコードを生成する |
| `s1 project build 名前` | コンパイルする |
| `s1 sim 名前` | SIMで時間を区切って動かし、結果を記録する |
| `s1 project list` | 今あるプロジェクトの一覧 |

**学習関連**

| コマンド | 説明 |
|---|---|
| `s1 project new 名前 --training` | 学習用プロジェクトのひな形を作る |
| `s1 train 名前` | 学習する |
| `s1 evaluate 名前` | 学習したモデルを、条件を変えて評価する |
| `s1 project new アプリ名 --from 学習名` | 学習結果を組み込んだC++アプリを作る |

**機体にデプロイ**

| コマンド | 説明 |
|---|---|
| `s1 project deploy 名前` | アプリを登録する（まだ起動しない） |
| `s1 project start` / `stop` / `status` / `logs` | 起動、停止、状態、ログ |
| `s1 project installed` | 登録済みのアプリの一覧 |

**実機操作**

| コマンド | 説明 |
|---|---|
| `s1 setup` | USBでつないだS1にSDKを導入して、PCとペアリングする |
| `s1 list` / `s1 wifi-status` | ペアリング済みの機体の一覧、Wi-Fiでつながっているかの確認 |
| `s1 bench 名前 --raised` | 四輪を浮かせた実機で、アプリを一時的に動かす |
| `s1 estop stop` | 実機のソフトウェア非常停止 |

**`--sim` を付けると通信相手が、PCの中のSIMになり、付けないと実機が相手**になります。例えば `s1 topic list --sim` はSIMのトピック、`s1 topic list` は実機のトピックを確認でき、`s1 project deploy 名前 --sim` と書けば、SIM環境の実機の中にアプリをデプロイします。

`duck` のほうも、`duck demo`、`duck project new`、`duck train`、`duck sim`、`duck topic list --sim` というように準備しましたが、当然まだ実機向けは試してないので動くかはわかりません。

## SIM環境でデータを見る

まずは何はともあれ、SIM環境でのデモを立ち上げます。

```bash
s1 demo
```

これで、MuJoCoの中に仮想のS1が現れて、デスクトップにLichtblickというビューアが開きます。Lichtblickは、ROS 2をガシガシ使っている人はご存じ中田が多いと思いますが、ロボットから流れてくるデータを3D表示やグラフでリアルタイムに見られるツールです（Foxglove StudioのOSS版から派生したものです）。

SIM環境のS1は3秒待ってから、毎秒6cmで3秒だけ前進して止まります。その間、Lichtblickでは以下のようなものが見られます。

| パネル | データ |
|---|---|
| 3D | 機体の位置と向き |
| Image | 車載カメラの映像 |
| Wheels | 4つの車輪の回転速度 |
| IMU | 角速度と加速度 |
| Gimbal | ジンバルの左右と上下の角度 |

Wheelsのグラフが立ち上がって、3秒後に0に戻り、Imageが止まれば成功です。端末には `S1 SIM 変位 0.166 m` のように、どれだけ進んだかが表示されます。

ここで重要なのは、よくSim2Realが大変ということがあるので、この開発環境では、**仮想のS1からは、実機のS1と同じ名前、同じ型のデータが出てくるようにしてあります**。カメラ、IMU、車輪、ジンバルと、データを見ることができるので、あとは自分のプログラムでそれを受け取って、何か指令を返すだけでとりあえず、SIM環境で動かせる何かを作ることができ、それを実機向けにクロスコンパイルするだけで実機でも使えるようになっています。

ちなみに、このデモ実行時のデータは `workspace/s1/results/recordings/` の下に自動で記録されています。あとから再度見直すには、MCAP Navigatorというものを使うと便利です（後述）。

## キーボードで動かして、トピックを出力して動かす

続いて、今度は自分で操作してみます。

```bash
s1 teleop --sim --live
```

これでSIMとLichtblickが起動し、キーボードでS1を動かせます。キーを押している間だけ動いて、離すと止まります。

| キー | 動き |
|---|---|
| W、S | 前進、後退 |
| A、D | 左旋回、右旋回 |
| Z、C | 左、右へ横移動（メカナムホイールならでは） |
| I、K、J、L | ジンバルを上、下、左、右 |
| Space | すぐ止める |
| Q | 終了 |

ROS 2を使われている方ならよくあるros2コマンドのように、動かしたままもう一つ端末を開いてトピックを観察することができます。。

```bash
s1 topic list --sim
s1 topic echo /sim/joint_states --sim --once
s1 topic hz /sim/joint_states --sim
```

`s1 topic` の中身はいわずもがな普通の `ros2 topic` と同じで、SIMと同じ通信設定に合わせてから呼び出しているだけです。SIMのトピックには全部 `/sim` という名前空間が付いています。なのでWキーを押しながら `echo` すると、車輪の速度が変わっているのが見えるはずです。

あとで自分で書いたC++のアプリや学習済みのモデルで動かすようになっても、同じようにトピックをのぞけます。

![ROS 2の端末に表示されたSIMのトピックと関節データ](./images/s1-ros2.png)
*こちらはSIMの記録から一部のトピックを再生して確認した例。車輪とジンバルの関節が同じメッセージに入っています。*

次に進む前に、キーボード操作のほうはQで終了しておいてください。SIMも一緒に停止します。

## 実機でも同じことをする

S1をお持ちの方は、ここで実機からも同じデータを見てみます。SIMだけで進める方は、次の章まで飛ばしてください。

:::message alert
ここから先の作業は、S1の内部設定や起動時の設定を書き換えます。操作ミスや書き込み中の電源断で、機体が起動しなくなるおそれがあります。自己責任でお願いします。念のため、復旧をできる構成にはしているので、作業の前に[導入と復旧の手順](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md)を確認してください。
:::

**1. S1を自宅のWi-Fiにつなぐ**

これは純正のRoboMasterアプリで行うか、私が作成したWiFi SDK（URLをここにいれる）を使用して接続します。S1の接続モードのスイッチをルーター側にして、アプリで「ルーター経由」を選び、表示されたQRコードをS1のカメラに読ませます。PCも同じWi-Fiにつないでおきます。つながったら、純正アプリは終了しておきます。

**3. 機体のADBを開通させる**

RoboMaster S1はUSBでPCとつないでもADBを使用することはできません。純正のアプリでLabモードに入り、あるコマンドを入力することでADBを有効にすることができます。それは別の記事を確認してください。

具体的には、以下のコマンドをLabモードでPythonに記載して、それを実行すればよいだけです。また、このプログラムを自律プログラムに登録することで、インテリジェントコントローラーのサイドのボタンをPushするだけで、簡単にADBを復帰できるので、自律プログラムに登録することをお勧めします。

``` python
def root_me(module):
    __import__ = rm_define.__dict__['__builtins__']['__import__']
    return __import__(module, globals(), locals(), [], 0)

builtins = root_me('builtins')
sub = root_me('sub' + 'process')
proc = sub.Popen('/system/bin/adb_en.sh', shell=True, executable='/system/bin/sh', stdout=sub.PIPE, stderr=sub.PIPE)
```

**2. USBでつないで、SDKを導入する**

安全のために四輪を浮かせて機体を固定してから、S1のインテリジェントコントローラーとPCを、データ通信ができるUSBマイクロのケーブルでつなぎます。Wi-Fiもつないだままにします。

```bash
s1 usb auto
s1 devices
s1 setup
```

最初にUSBでつないだS1がPCから見えているかを確認します。`s1 setup` で機体に自動でアクセスし、機体のバックアップをPCに保存してから、先ほど書いた独自のサービスと、アプリを起動するためのLauncherを機体に入れます。その後、このPCと機体をペアリングします。`Verified USB backup` の行にバックアップの保存先が出るので、控えておいてください。

機体とPCをUSBで接続する必要があるのはこの導入のときだけで、その後はWiFiですべて設定できるようになります。

```bash
s1 list
s1 wifi-status
```

`TLS paired` と表示されたらUSBケーブルを抜いて、もう一度 `s1 wifi-status` を実行します。同じ表示が出れば、以降はWi-Fiだけで作業できます。

**3. 実機のデータをリアルタイムに確認する**

```bash
s1 topic list
s1 live
```

`s1 topic list` で、今度は `/s1_シリアル番号/` という名前空間の下に、SIMのときと同じ `imu` や `joint_states`、`odom`、`battery` などが並びます。`s1 live` を実行すると、SIMのときと同じLichtblickの画面に、実機のカメラ映像やIMUの値が出てきます。機体を手で持って傾けてみると、IMUのグラフが動きます。

SIMと実機で、コマンドは以下のように対応しています。基本的に `--sim` を付けるか付けないかだけの違いになるようにしています。

| やりたいこと | SIM | 実機 |
|---|---|---|
| トピックを調べる | `s1 topic list --sim` | `s1 topic list` |
| Lichtblickで見る | `s1 live --sim` | `s1 live` |
| MCAPに記録する | `s1 record --sim` | `s1 record` |

ちなみに、無駄に安全には気を付けすぎているので、車輪やジンバルを動かす指令は、PCから監視付きで起動している間だけ受け付けるように勝手にLLMがガードを入れています。

RoboMaster S1をまた元の純正APPで動かしたりする場合、USBで接続すると次回からは自動でADBが有効になっているので、`s1 restore` を実行すると、機体にいれたものを削除して元の状態に復帰します。（当然ADBも無効化されます）

# システム構成

ブラウザでデスクトップにアクセスするといろいろなアイコンが並んでいて、結局どこで何が動いているのか、ちょっとわかりにくいので、ざっくり図にしてみます。

```mermaid
flowchart TB
  subgraph host["開発用PC"]
    B["ブラウザ"]
    V["VS Code"]
    subgraph docker["Docker"]
      G["gateway / nginx"]
      D["desktop / KDE・開発用端末"]
      T["学習用コンテナ"]
      C["ビルド用コンテナ"]
      F["Foxglove Bridge"]
      L["Lichtblick / MCAP Navigator"]
    end
    W["workspace / ソース・重み・記録"]
  end
  B -->|HTTPS| G
  G --> D
  G --> L
  G <-->|WebSocket| F
  V -->|Dev Containers| D
  D -->|学習時に起動| T
  D -->|ビルド時に起動| C
  D <-->|ROS 2・Zenoh| F
  T --> W
  D <--> W
```

KDEのターミナルで `s1` コマンドを実行すると、必要に応じてホストのDockerを使い、学習やビルド用のコンテナを別途立ち上げます。例えば、S1のMuJoCoでの学習には `s1-sim`、Isaac Labでの学習には `isaac` を使います。

一方、`s1 sim` でC++アプリを試す際には、SIM用にビルドしたアプリとS1のSIMドライバーが `desktop` の中で動きます。名前からすると全部 `s1-sim` の中で動いていそうですが、用途によって違います。

| やりたいこと | 使うもの |
|---|---|
| コードを書く | VS Code＋Dev Containers |
| 仮想の機体を動かす | MuJoCo、Isaac Sim |
| 学習する | PyTorch、PPOの場合はRSL-RLなど |
| 学習したモデルをC++から使う | ONNX、onnx2c |
| ノード間で通信する | ROS 2 Jazzy、LWRCL、Zenoh |
| データの観測 | Foxglove Bridge、Lichtblick |
| 記録したデータの再生 | MCAPに記録し、MCAP Navigatorから選んでLichtblickで再生 |

Windowsの場合は、[WSL 2上で起動した環境にWindows側のVS Codeから接続](https://github.com/tatsuyai713/robo-dev-env/blob/main/dev-env/VSCode-WSL.md)できます。KDEの中で編集しても、VS Codeで編集しても、触っているのは同じファイルになります。

また、NVIDIAのGPUがある場合は、Isaac Labでの学習以外にも、MuJoCoのカメラ画像の描画や、デスクトップの画面転送、ブラウザでの動画のデコードなどに使えます。ちなみに、GPUで画面を描画していても、PyTorchでGPUを使うとも限らないです。というのも、今回この例題に挙げているネットワークのサイズは小さいので、学習を回すにしてもCPUのほうが早く終わることが多いので、GPUを使うかどうかは適宜考慮する必要があります。

:::message
`desktop` からホストのDockerを操作できるようにしてあり、既定ではホストのホームディレクトリも共有しています。また、自分で作ったアプリや学習結果が入る `workspace` は親リポジトリのGit管理外です。残したいものは別途バックアップしてください。
:::

# 強化学習の前に、C++のAppを作ってみる

データが見えて、手で動かせたので、次は自分のプログラムを動かしてみます。まずはS1の状態を受け取ったら文字列をPublishするだけの、いわゆるHello World的なものです。

流れは毎回同じで、「ひな形を作る → 使う信号を選ぶ → コードを生成する → 自分の処理を書く → 動かす」です。

## 1. ひな形を作る

```bash
s1 project new myapp
```

`myapp` は自分で適当に決めてください。実行後に`workspace/s1/app/myapp/` にフォルダができます。この時点ではまだC++のコードはなく、設定ファイルの `io.yaml` と、説明の `README.md` が入っているのみです。

## 2. 実機で使う信号を選ぶ

`io.yaml` を開くと、S1で使える信号（トピック）が、1行ずつコメントアウトされた状態でずらっと並んでいます。`inputs` が受け取るもの、`outputs` が送るものです。この中から、使うものだけ行頭の `# ` を外します。今回は以下の2行を外しておきます。

```yaml
inputs:
  raw: /sdk/raw
outputs:
  hello: /user/hello
```

`raw` には温度やCPU、無線の状態などがJSONの文字列で入ってきます。`hello` は自分が文字列を送る先です。左側の `raw` や `hello` という名前が、そのままC++の変数名になります。

## 3. コードを生成する

```bash
s1 project generate myapp
```

これで `main.cpp` や `node.hpp`、`app.hpp` などができます。`node.hpp` をのぞくと、`create_subscription` や `create_publisher`、`create_wall_timer` といった、ROS 2でおなじみのコードが並んでいます。ここは自動生成なので触りません。

## 4. 自分の処理を書く

自分で書くのは `app.hpp` です。50msごとに呼ばれる `App::control()` という関数があって、その中の `USER CODE BEGIN control` と `USER CODE END control` の間に、以下を書きます。

```cpp
if (!raw) return;  // raw をまだ1回も受信していない

std_msgs::msg::String msg;
msg.data = "Hello from RoboMaster S1!";
hello->publish(msg);
```

`USER CODE` の間に書いたものは、あとで `io.yaml` を変えて `generate` をやり直しても残ります。逆に、その外側に書いたものは消えるので注意してください。

## 5. SIMで動かす

```bash
s1 project build myapp --sim
s1 sim myapp --seconds 20 --live
```

`build --sim` でPC用にコンパイルして、`s1 sim` でSIMを立ち上げ、アプリを20秒だけ動かして止めます。この間のデータは自動で記録されます。

実行後に表示される `report.json` の `counts` を見て、`/sim/user/hello` が1件以上あれば、ちゃんとメッセージが出ています。

## 6. 動かしっぱなしにして、トピックを確認する

`s1 sim` は時間を区切った試験用でしたが、動かしっぱなしにしておくこともできます。

```bash
s1 project deploy myapp --sim
s1 project start myapp --sim
s1 topic echo /sim/user/hello --sim --once
```

`deploy` でSIM環境にデプロイして、`start` で起動します。先ほどキーボードで運転したときと同じように、`s1 topic` で自分の出したメッセージが見えます。止めるときは `s1 project stop myapp --sim`、登録ごと消すときは `s1 project remove myapp --sim` です。

実機をセットアップ済みの方は、ここで `--sim` を外すと、同じソースがS1用にクロスコンパイルされて、Wi-Fiで機体に配布されます。

```bash
s1 project deploy myapp
s1 project start myapp
s1 topic list
```

このアプリは文字列を送るだけなので、車輪は動きませんが、車輪を動かすことも同様に自作のAppで行うことができます。

今回は `raw` を受信したかどうかしか見ていませんが、ここをちょっと書き換えれば、自分用の診断ノードとかも作れるわけです。

## このROS 2用の publish は、機体で実行すると何が起こっているのか

先ほどの `hello->publish(msg)` は、PCのROS 2でプログラムを書いている方にはおなじみの形だと思います。しかし、当然S1の機体はAndroidなので、ROS 2が動くわけではないです。

そこで使っているのが、以前から私が開発している軽量なC++のROS 2のrclcpp互換APIの通信ミドルウェア [LWRCL](https://github.com/tatsuyai713/lwrcl/) です。アプリからは `rclcpp` に合わせたAPIでトピックを購読したり、メッセージを送ったりできます。このLWRCLは通信のバックエンドをいろいろと選べるため、Androidでも動作させることができます。

例えば、カメラ画像を受け取ってボールの座標を計算する処理と、その座標を受け取ってモーターの指令を作る処理を、同じ機体の中で別々のプロセスに分けたとします。

- 機体の中だけでやりとりするなら、高速低レイテンシなNativeバックエンドを選択でき、Unixドメインソケットや共有メモリを使える。
- PCのROS 2からもトピックを見たいときは、ZenohとROS 2側の `rmw_zenoh_cpp` を組み合わせる。

### どれぐらい低遅延なのか

LWRCLの[ベンチマークの記録](https://github.com/tatsuyai713/lwrcl/blob/c6e3a5cfe02ee48b3baf1a83cbb83376ecec3bfd/benchmarks/latency/results/same-host/summary.md)から、同じプロセス内で64バイトの文字列を毎秒1,000回送ったときの片道の遅延を抜き出しました。各欄は5回の試験で得た統計値の中央値です。

| LWRCLの通信方式 | 中央値（p50） | p99 |
|---|---:|---:|
| Native | 18.0 µs | 39.3 µs |
| Zenoh | 22.4 µs | 72.1 µs |

制御に使うときは、普段どれぐらい速いかに加えて、いかに安定して送信できるかという点も重要です。p99は、受信できたメッセージの99%がその時間以内に届いたという目安です。ただし、リアルタイム性の保証があるわけではないので、最大遅延の保証はありません。S1で撮影してから車輪が回るまでには、画像の転送や推論、制御周期の待ち時間も入ります。

### LWRCLの利点：ロボットや自動運転のシステムに組み込むとき、依存関係を減らせる

個人的に、LWRCLの目指しているところは、製品に載せるソフトウェアの構成をどこまで小さくできるか、というところです。

例えば、自律走行ロボットや自動運転車で、センサーの情報を受け取って障害物の位置を配信するノードを作ったとします。開発中はPCのROS 2からトピックをのぞいたり、記録を再生したりしたい。一方、機体や車載コンピューターの上でこのノードがやることは、決まったトピックを受け取って、計算結果を送り出すだけだったりします。

ROS 2は便利な反面、導入するパッケージによっては、その先で使われているライブラリまでたどると、依存するOSSの数がかなり多くなります。製品として出荷するとなると、直接使っているものも間接的に入ってくるものも含めて、どのOSSのどのバージョンを載せたかをSBOM（ソフトウェア部品表）で管理していくことになります。リリースのたびに差分を確認したり、脆弱性が公表されたときにどの製品が影響を受けるかを調べたりするのも、なかなか大変です。

そこで、開発用PCでは引き続きROS 2を使い、機体側のノードはLWRCLでビルドする、という構成が取れます。基本的な送受信だけなら `light` プロファイルを選び、通信方式も必要なものに絞れます。PCのROS 2とつなぐならDDSやZenoh、車載システムと連携するならSOME/IPやAdaptive AUTOSAR向けのバックエンドも候補になります。

もちろん、LWRCL本体や選んだ通信ライブラリ、その依存先もSBOMの管理対象です。出荷するイメージに含まれるOSSを減らせれば、その分、更新や影響調査のたびに追いかける対象も減らせます。

使える通信方式はOSによって異なります。[LWRCLの対応表](https://github.com/tatsuyai713/lwrcl/tree/c6e3a5cfe02ee48b3baf1a83cbb83376ecec3bfd#backends-and-platforms)と[このSDKで使えるAPI・QoSの範囲](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/Technical/Environment/21-lwrcl-rclcpp.md)も参考にしてください。

# RoboMaster S1で自分で報酬を書いて、学習させる

さて、今度は学習からやってみます。

強化学習というのは、ざっくり言うと「こう動け」と教える代わりに、「こうなったら何点」という点数（報酬）の付け方だけを決めておいて、SIMの中で何度も試させ、点数が高くなる動き方をモデルに見つけさせる方法です。PPOはその代表的な手法の1つです。なので、人間が書くのは主に「何を目指すか（課題）」と「どう点を付けるか（報酬）」になります。

まずは前方20cm、左10cmのところに目標を置き、そこまで走ればよいことにします。画像認識はあとで追加します。全体の流れは以下の5つです。

1. 学習用のプロジェクトを作る
2. 報酬を書き換える
3. 学習させて、評価する
4. 学習結果からC++アプリを作る
5. SIMで走らせる

## 1. 学習用のプロジェクトを作る

```bash
s1 project new nav01 --training --algorithm ppo
```

`--algorithm ppo` を付けると、PPOで目標まで走るための一式が入った状態で始められます。これで `workspace/s1/training/nav01/` に自分用のファイルができます。以降、プロジェクト名が使用済みの場合は、一連のコマンドと編集先の名前を揃えて変えてください。

| ファイル | 書かれていること |
|---|---|
| `task.py` | どこに目標を置くか、どこまで近づいたら到着とするか |
| `reward.py` | 目標に近づいたときや到着したときに、どれぐらい報酬を与えるか |
| `model.py` | ニューラルネットワークの構成 |
| `train.py` | どうやって学習させるか |
| `io.yaml` | どの信号をモデルに入れて、どの信号を出すか |

## 2. reward.py を書き換える

`workspace/s1/training/nav01/reward.py` を開くと、最後にこんな計算があります。

```python
    progress = (previous - distance) / (speed * dt)
    return progress + 2 * reached
```

1ステップで目標に近づいた距離を、最高速度で同じ時間に進める距離で割っています。まっすぐ全速で近づくと1点、遠ざかるとマイナスです。さらに到着すると2点もらえます。

せっかくなので、到着したときのボーナスを3点にしてみます。上の最後の1行を次のように書き換えて保存します。

```python
    return progress + 3 * reached
```

## 3. 学習させて、初めての条件でも到着できるか調べる

```bash
s1 train nav01 --engine mujoco --device cpu --parallel 32 --iterations 16
s1 evaluate nav01 --engine mujoco --episodes 32
```

1行目が学習、2行目が評価です。学習では、32台分の仮想のS1を並行して走らせて経験を集め、PPOでモデルの重みを更新します。評価では通常の条件と、摩擦や車体の重さ、指令の遅れなどを変えた条件の両方で、到着できた回数と到着までの時間を見比べます。報酬を3点にした効果を調べるなら、別名で元の2点のまま同じ条件で学習させてみてください。

## 4. 学習結果からC++アプリを作り、指令に手を加える

```bash
s1 project new navapp --from nav01
```

`--from nav01` を付けると、学習したモデルを組み込んだC++アプリができます。Hello Worldのときと違って、入出力は学習のときの `io.yaml` で決まっているので、通信やモデルを呼び出すコードまで生成済みで、何も書かなくても動きます。

今度は `workspace/s1/app/navapp/app.hpp` を開きます。ここには自動で生成されたコードがあります。

試しに、`USER CODE BEGIN control` と `USER CODE END control` の間にある `policy::step(*this);` を次のコードに置き換えます。前後の速度だけを8割にしてみます。

```cpp
    float x[policy::inputs], y[policy::outputs] = {};
    if (policy::observe(*this, x)) model::forward(x, y);
    y[0] *= 0.8f;  // 前後の速度。左右の速度 y[1] はそのまま
    policy::publish(*this, policy::command(y));
```

## 5. コンパイルしてSIMで走らせる

```bash
s1 project build navapp --sim
s1 sim navapp --engine mujoco --x 0.2 --y 0.1 --seconds 12 --live
```

ここで動くのは、先ほど手を加えたC++アプリです。前後だけ速度を変えたので、斜めに進むときの軌跡にも影響します。最後に表示される `distance_m` は、目標まであと何mだったかを表します。

`app.hpp` を変えたら手順5から、報酬を変えたら手順3からやり直します。学習結果を比較するときは、新しい名前のプロジェクトとアプリを作っておくと、前の記録を残しておけます。

# ボールを追いかけさせてみる

S1にはせっかくジンバルがついているので、ボールのほうに車体を向けるだけだと、ちょっともったいないです。なんなら搭載されているGUNで自動で追尾して射撃したいくらいです（だめ）。とりあえずここでは、ジンバルでボールを追いかけつつ、近すぎればバックして、遠ければ前進し、ついでにボールと同じ色でLEDを光らせてみます。

![MuJoCoの車載カメラに映る赤いボールと左上の赤いLED表示](./images/s1-camera.png)
*S1から見たImage。白い丸は画面の中央に固定した目安で、左上の色がモデルの出したLEDの指令です。*

これを以下のように、2つのノードに分けました。

```mermaid
flowchart TB
  C["S1のカメラ"] -->|"640×360 YUY2"| V["vision / ボールを見つける"]
  V -->|"local/ball"| P["plan / どう動くかを決める"]
  J["ジンバルの角度"] -->|"joint_states"| P
  P --> A["車体の前後・旋回"]
  P --> G["ジンバルの左右・上下"]
  P --> L["LEDの色"]
```

RoboMaster S1にはHD解像度のカメラが搭載されていますが、ここでは処理負荷も考慮してGPUでリサイズした後のVGA相当の画像を使用します。

`vision` と `plan` はそれぞれ `main.cpp` を持った別々のプログラムです。`vision` が見つけたボールの情報を、`local/ball` というトピックで `plan` に送ります。

このときのメッセージには、ROS 2の `visualization_msgs/msg/ImageMarker` を使っています。

| フィールド | 内容 |
|---|---|
| `header.stamp` | 元のカメラ画像の時刻 |
| `action` | ボールが見えていればADD、見えていなければREMOVE |
| `position.x`、`position.y` | 画像上のボールの中心 |
| `scale` | 画像上でのボールの直径 |
| `fill_color` | ボールの色 |

なぜわざわざImageMarkerを使ったかというと、画像の上に「ここにボールがある」という描くのに、ちょうどいいからですね。計画用のノードに渡したデータを、そのまま人間も見られます。

カメラの画像を見ていると、ジンバルがうまい具合にボールを追いかけてくれると、**車体がボールのほうを向いていなくても、画像の真ん中にボールが写ります。**

なので、`plan` にはボールの情報7個に加えて、今ジンバルが上下左右のどちらを向いているのか、角度を2個渡しています。

## どこを強化学習しているのか

まず、床の模様やボールの色、大きさ、位置などを変えた画像を合成して、`vision` のCNNにボールを見つけさせます。自分で描いた画像なので、どこに何色のボールがあるかは最初からわかっています。ここは教師あり学習です。（まあこんな程度の認識ならOpenCVなどで書いてしまったほうが楽な話もありますが・・・・）

次に、この認識モデルを固定して、`plan` のほうを学習させます。まずお手本の指令に近づけてから、物理SIMの中でPPOという強化学習の手法を使います。

例えば、画面の中でボールがだんだん大きくなってきたら、そろそろ前進をやめてほしいわけです。逆に、最初から目の前にボールがあったら、ちょっと下がる指示が必要になります。そこで、ちょうど止まってほしい大きさのときに前後の速度が0になるような、お手本とのずれも学習に使っています。

ちなみに、LEDの色ぐらいは、取ってきたRGBをそのまま入れればよさそうなものですが、せっかくなのでここも学習させています。

## 2つのモデルを別々に学習して、つなげて動かす

ここまでの2ノード版は、ボールの色やジンバル、LEDまで扱うので、いきなりゼロから全部書くのはちょっと大変です。まずは赤い球を1個、ジンバルは正面に固定して、同じ「見つけるモデル」と「動きを決めるモデル」の2つを自分で学習させてみます。

ポイントは、**2つのモデルを別々の学習プロジェクトで学習して、最後に1つのプロジェクトのノードとしてつなぐ**ところです。

| 学習プロジェクト | 入力 → 出力 | モデル | 学習方法 |
|---|---|---|---|
| `ballvision` | カメラ画像 → 球の有無、中心x・y、直径 | CNN（重み約14万個） | 教師あり学習 |
| `ballplan` | 球の有無、中心x、直径 → 前進と旋回の速度 | MLP（重み1250個） | 強化学習（PPO） |

「赤い画素を探して重心を計算する」とか「球が大きく写ったら止まる」といった式は、どちらにも書きません。そう書いてしまうと、それはただの画像処理と制御則です。

### visionは、SIMが作った正解で教師あり学習する

```bash
s1 project new ballvision --training
```

`workspace/s1/training/ballvision/io.yaml` を次の内容に置き換えます。出力は、先ほどの `local/ball`（ImageMarker）です。

```yaml
robot: s1
inputs:
  camera_yuy2: /camera/image_yuy2
outputs:
  ball: /local/ball
timers:
  detect: 50
model:
  inputs: [camera_yuy2.data.*]
  outputs: [ball.action, ball.position.x, ball.position.y, ball.scale]
  timeout_ms: {camera_yuy2: 200}
  trigger: camera_yuy2
```

```bash
s1 project generate ballvision
```

これで同じフォルダに `model.py` と `train.py` ができます。

学習データは、MuJoCoの中でいろいろな位置に車体と球を置いて、車載カメラの画像を12000枚描画して作ります。SIMは「どの画素に球が写ったか」を知っているので、球の中心と直径の正解を `envs.marker()` で取り出せます。画像に手で印を付ける作業はありません。球が視野の外にある場面や、画像の端で半分切れている場面も混ぜています。

:::details ballvision の model.py と train.py に書くコードを開く

各ファイルの `USER CODE BEGIN` と `USER CODE END` の間を、区画ごとに次のコードに置き換えてください。区画名の行と自動生成された部分は残します。

**model.py の definitions**

```python
SIZE = (640.0, 360.0, 100.0)  # 中心 x、中心 y、直径をこの値で割って、CNN には 0〜1 前後の値で覚えさせます


def shrink(yuy2):
    """YUY2 の画像を 8×8 画素ごとの平均に縮めます。形は (N, 4, 45, 80)、値は 0〜1 です。学習する重みはありません。"""
    # YUY2 は 2 画素で Y0, U, Y1, V の 4 バイト。U が青み、V が赤みを表します。
    pairs = yuy2.reshape(-1, 360, 320, 4).permute(0, 3, 1, 2)
    return torch.nn.functional.avg_pool2d(pairs, (8, 4)) / 255
```

**model.py の layers**

```python
        # 畳み込み 3 層で画像を 6×10 まで縮め、全結合 2 層で 4 個の値にします。
        # 4 個は「球が写っている見込み」「中心 x」「中心 y」「直径」です。赤い画素を探す式は書きません。
        self.cnn = torch.nn.Sequential(
            torch.nn.Conv2d(4, 16, 5, stride=2, padding=2), torch.nn.ReLU(),
            torch.nn.Conv2d(16, 32, 3, stride=2, padding=1), torch.nn.ReLU(),
            torch.nn.Conv2d(32, 32, 3, stride=2, padding=1), torch.nn.ReLU(),
            torch.nn.Flatten(),
            torch.nn.Linear(32 * 6 * 10, 64), torch.nn.ReLU(),
            torch.nn.Linear(64, 4))
```

**model.py の compute**

```python
        out = self.cnn(shrink(camera_yuy2_data))
        # 1 個目が 0 より大きければ「写っている」と判定します。ImageMarker の action は 0 が検出、1 が未検出です。
        seen = (out[:, 0] > 0).float()
        ball_action = 1 - seen
        # 写っていないときは、位置と直径を 0 にします。
        ball_x = seen * SIZE[0] * out[:, 1]
        ball_y = seen * SIZE[1] * out[:, 2]
        ball_scale = seen * SIZE[2] * out[:, 3]
```

**train.py の definitions**

```python
from model import SIZE, shrink

torch.set_num_threads(4)  # 小さな CNN は、スレッドを増やしすぎるとかえって遅くなります


def scenes(rng, count):
    """車体と球の置き方を count 通り作ります。球は視野の外や画像の端にも置きます。"""
    x, y = rng.uniform(-0.5, 0.5, (2, count))
    yaw = rng.uniform(-np.pi, np.pi, count)
    distance = rng.uniform(0.3, 1.4, count)
    # 車体の正面から見た球の向き rad。カメラに写るのは左右 45 度（約 0.79 rad）までなので、一部は写りません。
    bearing = rng.uniform(-1.2, 1.2, count)
    return dict(x=x, y=y, yaw=yaw, ball_x=x + distance * np.cos(yaw + bearing), ball_y=y + distance * np.sin(yaw + bearing))


def samples(envs, rng, images):
    """カメラ画像と正解の組を集めます。正解は SIM が知っている球の写り方で、[未検出なら 1, 中心 x, 中心 y, 直径] です。"""
    xs, ys = [], []
    for _ in range(images // envs.count):
        scene = scenes(rng, envs.count)
        envs.reset(scene['x'], scene['y'], scene['yaw'])
        envs.ball(scene['ball_x'], scene['ball_y'])
        xs.append(shrink(torch.from_numpy(envs.observe())))
        ys.append(torch.from_numpy(envs.marker()).float())
    return torch.cat(xs), torch.cat(ys)


def loss_of(out, label):
    """写っているかどうかの分類の誤差と、写っているときの位置と直径の誤差を足します。"""
    seen = 1 - label[:, 0]
    found = torch.nn.functional.binary_cross_entropy_with_logits(out[:, 0], seen)
    where = (out[:, 1:] - label[:, 1:] / torch.tensor(SIZE)).square().sum(1)
    return found + 10 * (where * seen).sum() / seen.sum().clamp_min(1)
```

**train.py の train**

```python
    torch.manual_seed(run.seed)  # 同じ seed なら同じ結果になります
    rng = np.random.default_rng(run.seed)
    net = Model()
    # カメラ画像は MuJoCo で描画します。world='ball' は s1 sim --world ball と同じ、赤い球が 1 個ある世界です。
    envs = run.envs('mujoco', world='ball')
    xs, ys = samples(envs, rng, images=12000)
    opt = torch.optim.Adam(net.parameters(), lr=1e-3)
    epochs = 40
    # 学習率を少しずつ 0 まで下げます。終盤の細かい調整で、位置と直径の誤差が小さくなります。
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, epochs)
    for epoch in range(epochs):
        for rows in torch.randperm(len(xs)).split(64):
            loss = loss_of(net.cnn(xs[rows]), ys[rows])
            opt.zero_grad()
            loss.backward()
            opt.step()
        schedule.step()
        run.log(epoch=epoch + 1, loss=loss.item())
    return net
```

**train.py の evaluate**

```python
    # 学習に使っていない画像で、判定の正解率と、位置・直径の誤差（画素）を調べます。
    xs, ys = samples(run.envs('mujoco', world='ball'), np.random.default_rng(run.seed + 1), images=1600)
    with torch.no_grad():
        out = model.cnn(xs)
    seen = ys[:, 0] < 0.5
    error = (out[:, 1:] * torch.tensor(SIZE) - ys[:, 1:]).abs()[seen].mean(0)
    return dict(seen_accuracy=float(((out[:, 0] > 0) == seen).float().mean()), balls_in_view=int(seen.sum()),
                x_error_px=float(error[0]), y_error_px=float(error[1]), scale_error_px=float(error[2]))
```

:::

```bash
s1 train ballvision --engine mujoco
```

手元のPC（16コアのCPU、GPUなし）では、約1分40秒で終わりました。学習に使っていない1600枚で調べると、球が写っているかどうかの判定は99.4%が正解で、写っている球の直径の誤差は平均0.6画素、中心の誤差は左右8.9画素、上下2.7画素でした。画像の端で一部しか写っていない球も含めた値です。

### planは、報酬だけで強化学習する

```bash
s1 project new ballplan --training
```

`io.yaml` の入力は、visionの出力と同じ `ball` です。

```yaml
robot: s1
inputs:
  ball: /local/ball
outputs:
  cmd_vel: /cmd_vel
timers:
  control: 50
model:
  inputs: [ball.action, ball.position.x, ball.scale]
  outputs: [cmd_vel.linear.x, cmd_vel.angular.z]
  timeout_ms: {ball: 200}
```

```bash
s1 project generate ballplan
```

こちらは強化学習です。MuJoCoの中で実際に車体を走らせて、自分で書いた `reward()` の合計が増える向きにMLPの重みを直していきます。手法は先ほどと同じPPOです。お手本の指令は用意していません。重みは乱数の初期値から始まります。

ここで面白いのが、**planの学習にvisionのモデルを使っていない**ところです。学習中の入力（球の中心と直径）は、SIMが直接計算した値を渡しています。つまり「完璧な検出器」につないだ状態で学習しているわけです。

報酬は、目標の距離（0.75m）と正面に近づいた分だけ加点、球が写っていないのに動いたら減点、という内容です。球の本当の位置を使うのは報酬の計算だけで、モデルには渡しません。

:::details ballplan の model.py と train.py に書くコードを開く

**model.py の definitions**

```python
SPEED = (0.30, 0.80)  # 出力 1 のときの前進速度 m/s と旋回速度 rad/s


def features(action, x, scale):
    """VISION の出力を、MLP に入れる 3 個の値にします。[写っていれば 1, 中心の左右のずれ（-1〜1）, 直径 / 100]"""
    seen = 1 - action
    return torch.stack([seen, seen * (x - 320) / 320, seen * scale / 100], dim=1)
```

**model.py の layers**

```python
        # 入力 3 個、隠れ層 32 個 × 2、出力 2 個の小さな MLP です。「球が大きく写ったら止まる」といった式は書きません。
        self.mlp = torch.nn.Sequential(
            torch.nn.Linear(3, 32), torch.nn.Tanh(),
            torch.nn.Linear(32, 32), torch.nn.Tanh(),
            torch.nn.Linear(32, 2), torch.nn.Tanh())
```

**model.py の compute**

```python
        out = self.mlp(features(ball_action, ball_x, ball_scale))
        cmd_vel_x = SPEED[0] * out[:, 0]
        cmd_vel_z = SPEED[1] * out[:, 1]
```

**train.py の definitions**

課題（どこに球を置くか）、報酬、PPOをここに書きます。最初から入っているサンプルは消して、次のコードに置き換えます。

```python
from model import SPEED, features

DT = 0.1      # 学習中に指令を出す間隔 s
STEPS = 40    # 1 試行の長さ。40 回で 4 秒
GOAL = 0.75   # 報酬が目指す距離 m（車体の中心から球の中心まで）。変えると、止まる距離が変わります
torch.set_num_threads(4)  # 小さなモデルは、スレッドを増やしすぎるとかえって遅くなります


def scenes(rng, count, hidden=0.2):
    """車体と球の置き方を count 通り作ります。hidden の割合で、球を車体の後ろ（画像に写らない位置）に置きます。"""
    x, y = rng.uniform(-0.5, 0.5, (2, count))
    yaw = rng.uniform(-np.pi, np.pi, count)
    distance = rng.uniform(0.45, 1.4, count)
    seen = rng.random(count) >= hidden
    # 車体の正面から見た球の向き rad。左が正。カメラに写るのは左右 45 度までです。
    bearing = rng.uniform(-0.5, 0.5, count) + np.where(seen, 0, np.pi)
    return dict(x=x, y=y, yaw=yaw, seen=seen,
                ball_x=x + distance * np.cos(yaw + bearing), ball_y=y + distance * np.sin(yaw + bearing))


def place(envs, scene):
    envs.reset(scene['x'], scene['y'], scene['yaw'])
    envs.ball(scene['ball_x'], scene['ball_y'])


def look(envs):
    """SIM が計算した「球の写り方」（VISION の出力と同じ ball の 3 個の値）を、MLP に入れる形にして返します。"""
    ball = torch.from_numpy(envs.observe()).float()
    return features(ball[:, 0], ball[:, 1], ball[:, 2])


def errors(envs, target):
    """球までの距離と target の差 m、球の向き rad。SIM が知っている本当の位置から計算し、モデルには渡しません。"""
    dx, dy = envs.ball_x - envs.x, envs.ball_y - envs.y
    bearing = (np.arctan2(dy, dx) - envs.yaw + np.pi) % (2 * np.pi) - np.pi
    return np.hypot(dx, dy) - target, bearing


def reward(before, after, action, seen):
    """1 ステップの報酬。before と after は、指令の前後の (距離の差, 向き)。車体ごとの値を返します。"""
    # 目標の距離と正面に近づいた分が得点です。最高速度で進める量で割るので、全速でまっすぐ近づくと 1 点です。
    progress = ((np.abs(before[0]) - np.abs(after[0])) / (SPEED[0] * DT)
                + (np.abs(before[1]) - np.abs(after[1])) / (SPEED[1] * DT))
    # 球が写っていないときは、動かないのが正解です。出した指令の大きさの 10 倍を減点します。
    score = np.where(seen, progress, -10 * np.abs(action).sum(axis=1))
    # 大きな指令には常に少し減点します。0.10 を上げると、動きが控えめになります。
    return score - 0.10 * np.square(action).sum(axis=1)


def rollout(net, critic, noise, envs, rng):
    """全部の車体で 1 試行ずつ走らせ、PPO の更新に使う記録を返します。"""
    scene = scenes(rng, envs.count)
    place(envs, scene)
    seen = scene['seen']
    state = lambda: torch.from_numpy(np.stack([*errors(envs, GOAL), seen], axis=1)).float()
    rows = []
    for _ in range(STEPS):
        before = errors(envs, GOAL)
        seen_ball, privileged = look(envs), state()
        with torch.no_grad():
            mean = net.mlp(seen_ball)
            action = mean + noise.exp() * torch.randn_like(mean)  # 試しに少しずらした指令を出します
            log_prob = torch.distributions.Normal(mean, noise.exp()).log_prob(action).sum(1)
            value = critic(privileged)[:, 0]
        command = action.clamp(-1, 1)
        envs.act(command.numpy() * SPEED)
        envs.step(DT)
        score = reward(before, errors(envs, GOAL), command.numpy(), seen)
        rows.append((seen_ball, privileged, action, log_prob, value, torch.from_numpy(score).float()))
    with torch.no_grad():
        future = critic(state())[:, 0]  # 試行を打ち切った先の得点の見込み
    envs.stop()
    return rows, future


def advantages(rows, future, discount=0.97, trace=0.95):
    """GAE。各ステップの指令が、採点役の見込みよりどれだけ良い結果につながったかを求めます。"""
    gain, result = torch.zeros_like(future), []
    for *_, value, score in reversed(rows):
        delta = score + discount * future - value
        gain = delta + discount * trace * gain
        result.append(gain)
        future = value
    return torch.stack(result[::-1])


def improve(run, net, envs, rng, iterations=200):
    """強化学習（PPO）。物理 SIM の中で走らせ、reward() の合計が増える向きに MLP の重みを直します。"""
    # 採点役（critic）は学習中しか使わないので、球の写り方ではなく本当の位置を入力にします。
    critic = torch.nn.Sequential(torch.nn.Linear(3, 64), torch.nn.Tanh(), torch.nn.Linear(64, 1))
    noise = torch.nn.Parameter(torch.full((2,), -1.0))  # 指令に加えるばらつきの対数。exp(-1.0) は約 0.37
    opt = torch.optim.Adam([dict(params=net.parameters(), lr=1e-3), dict(params=[noise], lr=1e-3),
                            dict(params=critic.parameters(), lr=3e-3)])
    # 学習率を少しずつ 0 まで下げます。終盤は小さな修正だけになり、止まる位置が落ち着きます。
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, iterations)
    for iteration in range(iterations):
        rows, future = rollout(net, critic, noise, envs, rng)
        gain = advantages(rows, future)
        inputs, privileged, action, old_log_prob, value, score = (torch.stack(column).flatten(0, 1) for column in zip(*rows))
        target = gain.flatten() + value
        gain = (gain.flatten() - gain.mean()) / (gain.std() + 1e-6)
        for _ in range(4):
            for i in torch.randperm(len(inputs)).split(128):
                policy = torch.distributions.Normal(net.mlp(inputs[i]), noise.exp())
                ratio = (policy.log_prob(action[i]).sum(1) - old_log_prob[i]).exp()
                # 良かった指令の確率を上げます。ただし 1 回の更新で元の方策から 2 割以上は離しません。
                actor_loss = -torch.min(ratio * gain[i], ratio.clamp(0.8, 1.2) * gain[i]).mean()
                critic_loss = torch.nn.functional.mse_loss(critic(privileged[i])[:, 0], target[i])
                # 最初の 5 回は採点役だけを学習させ、見込みが当たるようになってから MLP を動かします。
                loss = critic_loss + (actor_loss if iteration >= 5 else 0)
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 0.5)
                opt.step()
        schedule.step()
        # 球が写っている試行の、1 試行あたりの報酬の平均。ばらつきを加えた指令での点数です。
        run.log(stage='ppo', iteration=iteration + 1, mean_reward=score[privileged[:, 2] > 0].mean().item() * STEPS)


def trial(net, envs, rng):
    """ばらつきを加えずに 1 試行ずつ走らせ、最後に残った距離の差 m と向き rad、球が写っていないときに動いた量を返します。"""
    scene = scenes(rng, envs.count)
    place(envs, scene)
    moved = np.zeros(envs.count)
    for _ in range(STEPS):
        with torch.no_grad():
            command = net.mlp(look(envs)).numpy()
        envs.act(command * SPEED)
        envs.step(DT)
        moved += np.abs(command).sum(axis=1) / STEPS
    envs.stop()
    gap, bearing = errors(envs, GOAL)
    return np.abs(gap)[scene['seen']], np.abs(bearing)[scene['seen']], moved[~scene['seen']]
```

**train.py の train**

```python
    torch.manual_seed(run.seed)  # 同じ seed なら同じ結果になります
    rng = np.random.default_rng(run.seed)
    net = Model()
    # world='ball' は s1 sim --world ball と同じ、赤い球が 1 個ある世界です。
    # 入力の ball は、SIM が球の本当の写り方から計算します。VISION のモデルは、この学習では使いません。
    envs = run.envs('mujoco', world='ball')
    improve(run, net, envs, rng)
    return net
```

**train.py の evaluate**

```python
    # 学習に使っていない乱数で場面を作り、止まった位置を調べます。結果は manifest.json の evaluation に残ります。
    rng = np.random.default_rng(run.seed + 1)
    envs = run.envs('mujoco', world='ball')
    gaps, bearings, moved = (np.concatenate(column) for column in zip(*(trial(model, envs, rng) for _ in range(4))))
    return dict(distance_error_m=float(gaps.mean()), bearing_error_rad=float(bearings.mean()),
                command_without_ball=float(moved.mean()) if len(moved) else 0.0)
```

:::

```bash
s1 train ballplan --engine mujoco
```

こちらは約3分半かかりました。最初の数十回はでたらめに動いて減点され続けますが、50回目あたりから球に近づけるようになります。学習後、学習に使っていない場面で4秒ずつ走らせると、球との距離は目標から平均8mm、向きのずれは平均0.01radでした。SIMの出す誤差のない検出をつないだ状態での値です。

### 2つをつなげて動かす

```bash
s1 project new ballpair
s1 project node add ballpair vision --from ballvision
s1 project node add ballpair plan --from ballplan
s1 project build ballpair --sim
s1 sim ballpair --engine mujoco --world ball --ball-at 0.9,0.15 --seconds 8 --live
```

`node add --from` で、それぞれの学習結果を組み込んだノードができます。`workspace/s1/app/ballpair/` の下に `vision/` と `plan/` が並び、それぞれが `main.cpp` と `model.c` を持った別々のプログラムです。

2つをつなぐコードは書いていません。visionの `io.yaml` の出力と、planの `io.yaml` の入力が、同じ `local/ball` になっているだけです。ここで初めて、visionの出した値がplanに入ります。

MuJoCoで動かした結果がこちらです。各条件1回ずつの測定です。

| 球の置き方 | 結果 |
|---|---|
| 前方0.9m、左0.15mに静止 | 0.730mで停止（目標0.75m） |
| 前方1.0mを中心に半径0.3mの円運動 | 目標の距離との差は平均9.7cm |
| 真後ろ1.0m（カメラに写らない） | visionの検出は0件。8秒間で球との距離が約2cm変化 |

別々に学習した2つが、つないだだけでちゃんと動きました。ただ、plan単体では誤差8mmだったのが、つなぐと2cmになっています。visionの直径が1画素ずれると、0.75m付近では距離にして約1.5cmずれるので、その分がそのまま乗ってきます。

こういうときに2つに分けてあると、記録した `/sim/local/ball` を見れば「visionが間違えたのか、planが間違えたのか」を切り分けられます。

「球が写っていなければ止まる」という処理もどこにも書いていません。球を車体の後ろに置いた場面を学習に混ぜて、そのときは動くと減点される報酬にしてあるだけです。なので、MLPの出力がぴったり0になるわけではなく、上限の1〜2%の小さな指令は出続けています。

分けてあると、片方だけ作り直せるのも便利です。止まる距離を変えたくなったら、planの報酬の `GOAL` を変えて、planだけ学習し直せば済みます。

逆の例も試しました。このvisionは市松模様の床でしか学習していないので、床をコートの模様に変えて青い球と黄色い柱を置いた画像を見せると、赤い球の中心を180画素以上も外します。そこで学習に使う背景を4種類に増やして、visionだけを学習し直しました（約2分）。同じ画像での中心のずれは4画素まで下がり、planは何も変えずにそのまま使えました。こちらは[世界を作って撮影し、背景を増やして学習し直す手順](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/User/RoboMaster-S1/13-worlds.md)に書いています。手順の詳細は[VISIONとPLANを別々に学習して結合する手順](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/User/RoboMaster-S1/11-ball-training.md)にまとめました。

## 1つのモデルで、カメラの画像から動きまでを強化学習する

では、2つに分けずに、カメラの画像から前進と旋回までを1個のモデルで出すとどうなるでしょうか。こちらは**最初から最後まで強化学習だけ**でやってみます。

```bash
s1 project new redmotion --training
```

`workspace/s1/training/redmotion/io.yaml` を次の内容に置き換えます。入力がカメラの画像、出力が車体の速度です。

```yaml
robot: s1
inputs:
  camera_yuy2: /camera/image_yuy2
outputs:
  cmd_vel: /cmd_vel
timers:
  control: 50
model:
  inputs: [camera_yuy2.data.*]
  outputs: [cmd_vel.linear.x, cmd_vel.angular.z]
  timeout_ms: {camera_yuy2: 200}
  trigger: camera_yuy2
```

```bash
s1 project generate redmotion
```

640×360のYUY2画像を小さなCNNに入れて、前進と旋回の2つの値を出させます。CNNの形はvisionとほぼ同じで、最後の出力が「球の位置」ではなく「速度」になっただけです。

違うのは学習のしかたです。今度は「この画像のときの正解はこれ」というデータがありません。球の位置の正解も、お手本の指令も使いません。CNNの出した指令に少しばらつきを加えてMuJoCoの中で走らせ、`reward()` の合計が増える向きに約14万個の重みを直していきます。報酬はplanのときと同じです。

モデルに渡すのは画像だけです。球の本当の位置を使うのは、報酬の計算と、学習中だけ使う採点役（critic）です。

:::details redmotion の model.py と train.py に書くコードを開く

**model.py の definitions**

速度の上限と、画像を縮める関数です。8×8画素ごとの平均にするだけで、学習する重みはありません。

```python
SPEED = (0.30, 0.80)  # 前進 m/s と旋回 rad/s の上限。モデルの出力 -1〜1 にこの値を掛けます


def shrink(yuy2):
    """YUY2 の画像を 8×8 画素ごとの平均に縮めます。形は (N, 4, 45, 80)、値は 0〜1 です。学習する重みはありません。"""
    # YUY2 は 2 画素で Y0, U, Y1, V の 4 バイト。U が青み、V が赤みを表します。
    pairs = yuy2.reshape(-1, 360, 320, 4).permute(0, 3, 1, 2)
    return torch.nn.functional.avg_pool2d(pairs, (8, 4)) / 255
```

**model.py の layers**

畳み込み3層と全結合2層です。

```python
        # 畳み込み 3 層で画像を 6×10 まで縮め、全結合 2 層で前進と旋回の 2 値にします。
        # どこが球で、どの大きさならどう動くかは書きません。約 14 万個の重みをすべて学習で決めます。
        self.cnn = torch.nn.Sequential(
            torch.nn.Conv2d(4, 16, 5, stride=2, padding=2), torch.nn.ReLU(),
            torch.nn.Conv2d(16, 32, 3, stride=2, padding=1), torch.nn.ReLU(),
            torch.nn.Conv2d(32, 32, 3, stride=2, padding=1), torch.nn.ReLU(),
            torch.nn.Flatten(),
            torch.nn.Linear(32 * 6 * 10, 64), torch.nn.ReLU(),
            torch.nn.Linear(64, 2), torch.nn.Tanh())
```

**model.py の compute**

末尾の自動生成された return は残します。

```python
        # 画像を縮めて CNN に通すだけです。出力は -1〜1 なので、速度の上限を掛けます。
        out = self.cnn(shrink(camera_yuy2_data))
        cmd_vel_x = SPEED[0] * out[:, 0]
        cmd_vel_z = SPEED[1] * out[:, 1]
```

**train.py の definitions**

課題（どこに球を置くか）、報酬、PPOをここに書きます。

```python
from model import SPEED, shrink

DT = 0.1      # 学習中に指令を出す間隔 s
STEPS = 40    # 1 試行の長さ。40 回で 4 秒
GOAL = 0.75   # 報酬が目指す距離 m（車体の中心から球の中心まで）。変えると、止まる距離が変わります
torch.set_num_threads(4)  # 小さな CNN は、スレッドを増やしすぎるとかえって遅くなります


def scenes(rng, count, hidden=0.2):
    """車体と球の置き方を count 通り作ります。hidden の割合で、球を車体の後ろ（画像に写らない位置）に置きます。"""
    x, y = rng.uniform(-0.5, 0.5, (2, count))
    yaw = rng.uniform(-np.pi, np.pi, count)
    distance = rng.uniform(0.45, 1.4, count)
    seen = rng.random(count) >= hidden
    # 車体の正面から見た球の向き rad。左が正。カメラに写るのは左右 45 度までです。
    bearing = rng.uniform(-0.5, 0.5, count) + np.where(seen, 0, np.pi)
    return dict(x=x, y=y, yaw=yaw, seen=seen,
                ball_x=x + distance * np.cos(yaw + bearing), ball_y=y + distance * np.sin(yaw + bearing))


def place(envs, scene):
    envs.reset(scene['x'], scene['y'], scene['yaw'])
    envs.ball(scene['ball_x'], scene['ball_y'])


def look(envs):
    """いまのカメラ画像を、モデルの CNN に入れる大きさに縮めて返します。"""
    return shrink(torch.from_numpy(envs.observe()))


def errors(envs, target):
    """球までの距離と target の差 m、球の向き rad。SIM が知っている本当の位置から計算し、モデルには渡しません。"""
    dx, dy = envs.ball_x - envs.x, envs.ball_y - envs.y
    bearing = (np.arctan2(dy, dx) - envs.yaw + np.pi) % (2 * np.pi) - np.pi
    return np.hypot(dx, dy) - target, bearing


def reward(before, after, action, seen):
    """1 ステップの報酬。before と after は、指令の前後の (距離の差, 向き)。車体ごとの値を返します。"""
    # 目標の距離と正面に近づいた分が得点です。最高速度で進める量で割るので、全速でまっすぐ近づくと 1 点です。
    progress = ((np.abs(before[0]) - np.abs(after[0])) / (SPEED[0] * DT)
                + (np.abs(before[1]) - np.abs(after[1])) / (SPEED[1] * DT))
    # 球が写っていないときは、動かないのが正解です。出した指令の大きさの 10 倍を減点します。
    score = np.where(seen, progress, -10 * np.abs(action).sum(axis=1))
    # 大きな指令には常に少し減点します。0.10 を上げると、動きが控えめになります。
    return score - 0.10 * np.square(action).sum(axis=1)


def rollout(net, critic, noise, envs, rng):
    """全部の車体で 1 試行ずつ走らせ、PPO の更新に使う記録を返します。"""
    scene = scenes(rng, envs.count)
    place(envs, scene)
    seen = scene['seen']
    state = lambda: torch.from_numpy(np.stack([*errors(envs, GOAL), seen], axis=1)).float()
    rows = []
    for _ in range(STEPS):
        before = errors(envs, GOAL)
        image, privileged = look(envs), state()
        with torch.no_grad():
            mean = net.cnn(image)
            action = mean + noise.exp() * torch.randn_like(mean)  # 試しに少しずらした指令を出します
            log_prob = torch.distributions.Normal(mean, noise.exp()).log_prob(action).sum(1)
            value = critic(privileged)[:, 0]
        command = action.clamp(-1, 1)
        envs.act(command.numpy() * SPEED)
        envs.step(DT)
        score = reward(before, errors(envs, GOAL), command.numpy(), seen)
        rows.append((image, privileged, action, log_prob, value, torch.from_numpy(score).float()))
    with torch.no_grad():
        future = critic(state())[:, 0]  # 試行を打ち切った先の得点の見込み
    envs.stop()
    return rows, future


def advantages(rows, future, discount=0.97, trace=0.95):
    """GAE。各ステップの指令が、採点役の見込みよりどれだけ良い結果につながったかを求めます。"""
    gain, result = torch.zeros_like(future), []
    for *_, value, score in reversed(rows):
        delta = score + discount * future - value
        gain = delta + discount * trace * gain
        result.append(gain)
        future = value
    return torch.stack(result[::-1])


def improve(run, net, envs, rng, iterations=300):
    """強化学習（PPO）。物理 SIM の中で走らせ、reward() の合計が増える向きに CNN の重みを直します。"""
    # 採点役（critic）は学習中しか使わないので、画像ではなく本当の位置を入力にします。
    critic = torch.nn.Sequential(torch.nn.Linear(3, 64), torch.nn.Tanh(), torch.nn.Linear(64, 1))
    noise = torch.nn.Parameter(torch.full((2,), -1.6))  # 指令に加えるばらつきの対数。exp(-1.6) は約 0.2
    opt = torch.optim.Adam([dict(params=net.parameters(), lr=3e-4), dict(params=[noise], lr=1e-3),
                            dict(params=critic.parameters(), lr=3e-3)])
    # 学習率を少しずつ 0 まで下げます。終盤は小さな修正だけになり、止まる位置が落ち着きます。
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, iterations)
    for iteration in range(iterations):
        rows, future = rollout(net, critic, noise, envs, rng)
        gain = advantages(rows, future)
        image, privileged, action, old_log_prob, value, score = (torch.stack(column).flatten(0, 1) for column in zip(*rows))
        target = gain.flatten() + value
        gain = (gain.flatten() - gain.mean()) / (gain.std() + 1e-6)
        for _ in range(4):
            for i in torch.randperm(len(image)).split(128):
                policy = torch.distributions.Normal(net.cnn(image[i]), noise.exp())
                ratio = (policy.log_prob(action[i]).sum(1) - old_log_prob[i]).exp()
                # 良かった指令の確率を上げます。ただし 1 回の更新で元の方策から 2 割以上は離しません。
                actor_loss = -torch.min(ratio * gain[i], ratio.clamp(0.8, 1.2) * gain[i]).mean()
                critic_loss = torch.nn.functional.mse_loss(critic(privileged[i])[:, 0], target[i])
                # 最初の 5 回は採点役だけを学習させ、見込みが当たるようになってから CNN を動かします。
                loss = critic_loss + (actor_loss if iteration >= 5 else 0)
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 0.5)
                opt.step()
        schedule.step()
        # 球が写っている試行の、1 試行あたりの報酬の平均。ばらつきを加えた指令での点数です。
        run.log(stage='ppo', iteration=iteration + 1, mean_reward=score[privileged[:, 2] > 0].mean().item() * STEPS)


def trial(net, envs, rng):
    """ばらつきを加えずに 1 試行ずつ走らせ、最後に残った距離の差 m と向き rad、球が写っていないときに動いた量を返します。"""
    scene = scenes(rng, envs.count)
    place(envs, scene)
    moved = np.zeros(envs.count)
    for _ in range(STEPS):
        with torch.no_grad():
            command = net.cnn(look(envs)).numpy()
        envs.act(command * SPEED)
        envs.step(DT)
        moved += np.abs(command).sum(axis=1) / STEPS
    envs.stop()
    gap, bearing = errors(envs, GOAL)
    return np.abs(gap)[scene['seen']], np.abs(bearing)[scene['seen']], moved[~scene['seen']]
```

**train.py の train**

```python
    torch.manual_seed(run.seed)  # 同じ seed なら同じ結果になります
    rng = np.random.default_rng(run.seed)
    net = Model()
    # カメラ画像は MuJoCo で描画します。world='ball' は s1 sim --world ball と同じ、赤い球が 1 個ある世界です。
    envs = run.envs('mujoco', world='ball')
    improve(run, net, envs, rng)  # お手本は使いません。報酬だけで、重みを乱数の状態から直していきます
    return net
```

**train.py の evaluate**

`return None` を次のコードに置き換えます。学習に使っていない場面で走らせて、止まった位置を記録します。

```python
    # 学習に使っていない乱数で場面を作り、止まった位置を調べます。結果は manifest.json の evaluation に残ります。
    rng = np.random.default_rng(run.seed + 1)
    envs = run.envs('mujoco', world='ball')
    gaps, bearings, moved = (np.concatenate(column) for column in zip(*(trial(model, envs, rng) for _ in range(4))))
    return dict(distance_error_m=float(gaps.mean()), bearing_error_rad=float(bearings.mean()),
                command_without_ball=float(moved.mean()) if len(moved) else 0.0)
```

:::

```bash
s1 train redmotion --engine mujoco
s1 project new redchase --from redmotion
s1 project build redchase --sim
s1 sim redchase --engine mujoco --world ball --ball-at 0.9,0.15 --seconds 8 --live
```

学習は約9分かかりました。最初の50回ほどは、報酬の平均がずっと0付近のままです。乱数の重みのCNNは、画像のどこを見ればいいのかをまだ知らないので、当然といえば当然です。それが75回目あたりまでに、急に点数が上がります。球に近づくと点がもらえることを見つけたところですね。

学習後、学習に使っていない場面で4秒ずつ走らせると、球との距離は目標から平均1.6cm、向きのずれは平均0.006radでした。

できあがったC++アプリをMuJoCoで動かした結果がこちらです。各条件1回ずつの測定です。

| 球の置き方 | 結果 |
|---|---|
| 前方0.9m、左0.15mに静止 | 0.755mで停止（目標0.75m） |
| 前方1.0mを中心に半径0.3mの円運動 | 目標の距離との差は平均7.3cm |
| 真後ろ1.0m（カメラに写らない） | 8秒間で球との距離が1.1cm変化 |

球の位置を一度も教えていないのに、画像だけを見て球の前で止まるようになりました。

動く球を試すときは最後のコマンドだけ変えます。

```bash
s1 sim redchase --engine mujoco --world ball --ball-at 1.0,0 --ball circle --seconds 12 --live
```

### 報酬を変えると、止まる場所が変わる

本当に報酬に従って学習しているのかは、報酬だけを変えてみるとわかります。

`train.py` に `GOAL` という値があります。報酬が点を付ける距離で、0.75mです。別名のプロジェクトを作り、`GOAL` だけを0.60に変えて学習させました。

| 報酬の `GOAL` | 前方0.9m、左0.15mの静止球に対して止まった距離 |
|---:|---:|
| 0.75 | 0.755m |
| 0.60 | 0.598m |

止まる距離が、報酬に合わせて0.60mに変わりました。変えたのは報酬の値1個だけで、「もう少し近づけ」という動き方はどこにも書いていません。

ただし、0.60のほうは手放しで成功とは言えません。1m以上離れたところから始めた場面では、4秒では近づききれないものが残りました。学習の途中経過を見ると、点数が上がり始めるのが100回目あたりと遅く、遠くの球に近づく動きを覚えきる前に300回が終わってしまったようです。お手本なしの強化学習は、報酬の値を1個変えただけでも、学習の進み方がこれだけ変わります。

2つに分けた場合と比べると、こうなりました。

| | 2つのモデルをつなぐ | 1つのモデル |
|---|---|---|
| 学習時間 | vision 約1分40秒＋plan 約3分半 | 約9分 |
| 強化学習で直す重み | 1250個 | 約14万個 |
| 静止球で止まった距離（目標0.75m） | 0.730m | 0.755m |
| 球の位置の正解 | visionの学習に使う | 使わない |
| 途中の値 | `local/ball` で見られる | 見られない |

1つのモデルは正解データがいらない代わりに、うまくいかなかったときに「見えていないのか、動き方が悪いのか」がわかりません。2つに分けると途中の値が見えますが、visionの誤差がそのままplanに入ります。どちらがいいかは場合によるので、同じ課題で両方を試せるようにしてあります。

学習に使ったのは、市松模様の床と灰色の壁に赤い球が1個ある世界だけです。別の背景や、赤いものがほかにもある場面では試していません。手順の詳細は[カメラ画像から行動までを強化学習する手順](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/User/RoboMaster-S1/12-vision-plan.md)にまとめました。

## 台数を増やすとどう見えるか

![36個の区画に分かれてそれぞれ異なる色のボールを追うS1](./images/s1-isaac-36.png)
*こちらは別の実験で、Isaac Labで画像から行動までを一体で学習させたときの記録です。36台がそれぞれの区画でボールを追っています。下に出ているのが学習の反復回数と平均報酬です。*

## 2ノード版では、指令を出す前に何を見るか

ここからは最初に紹介した[多色のボールを追うCNNとPPOの例](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/User/RoboMaster-S1/10-ball-pair.md)の記録です。こちらはまず、ボールを小さく見せたら前進、大きく見せたら後退の指令が出るかを確認しました。

![モデルの確認結果とvision、planの2つのノードを表示した端末](./images/s1-check.png)
*認識と計画をそれぞれ確認したときの端末です。「小さく見える」ときは前後の指令がプラス、「大きく見える」ときはマイナスになっています。*

次に、計算した指令をログだけに出すアプリで試しました。

![Lichtblickに表示した静止中のS1と赤いボール、車載カメラ、車輪の角速度](./images/s1-preview.png)
*ボールは右上のカメラにちゃんと写っています。中央下のWheelを見ると、4輪の速度はずっと0のままです。*

そのあと同じ重みで車輪やジンバルにも指令を送るアプリを作り、ボールの位置や色を変えてみました。

## どんな感じになったか

以下は、2ノード版をIsaac Labで学習させて、PCのSIMで動かしたときの記録です。車体の中心からボールの中心までの距離が75cmぐらいになるように止まってほしい、という設定です。

| ボールを置いた場所 | 止まった距離 | LEDの色（RGB） |
|---|---:|---|
| 赤、前方90cm、左35cm | 79cm | 208, 30, 31 |
| 緑、前方140cm | 81cm | 24, 198, 39 |
| 青、前方50cm | 78cm | 28, 51, 212 |
| 黄、前方120cm、右50cm | 79cm | 208, 189, 21 |

青のときは、近すぎるところから始めたので、ちゃんと後ろに下がっています。各条件1回ずつの[SIMでの測定例](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/User/RoboMaster-S1/10-ball-pair.md)ですので、毎回この精度で止まるというわけではありません。

で、個人的に面白かったのが、**ボールを1個も置かなかったとき**です。

S1はぴくりとも動かず、LEDも消えたままでした。これはちゃんと学習できているなぁと思うところですが、認識の結果を見ると、色のついた壁やパネルを見て、ずっと「ボールが見えている」と言っています。。。

では、なぜ動かなかったのか。

今回はボールの大きさが決まっていて、床に置いてあるという前提があります。カメラがこれだけ下を向いていて、画像のこの位置にボールがあるなら、だいたいこれぐらいの大きさで写るはず、というのが計算できます。

そこで、`plan` 側の [floor.hpp](https://github.com/tatsuyai713/robo-dev-env/blob/main/sdk/examples/s1-ball-follow/plan/floor.hpp) でこの確認を行い、どう考えても床のボールではなさそうなものは「見えていない」扱いにしています。学習時にも同じ判定を入れています。

今回はこの処理で全部はじかれていました。ボールを持ち上げたり、大きさの違うボールを置いたりすれば、この前提も崩れます。

こういうのは、車体が動いたかどうかだけ見ていても、なかなかわかりません。

# MCAP Navigatorで、あのとき何が起きたか見てみる

そこで、動かしたときのデータはMCAPに記録して、あとから見直せるようにしてあります。MCAPは、センサの値や指令といったトピックのデータを、時刻付きでまとめて保存するファイル形式です（ROS 2のrosbagでも使われています）。最初の `s1 demo` も、`s1 sim` も、実機の `s1 bench` や `s1 record` も、すべて `workspace/s1/results/` の下にMCAPを残します。

何度も試していると、「さっきは追えたのに、今回はなんで止まったんだろう？」となります。こういうとき、毎回ファイルを探して開き直すのが面倒だったので、Lichtblickをベースに **MCAP Navigator** というツールを作りました。

デスクトップのMCAP Navigatorを開くか、ブラウザで `https://127.0.0.1:8081/` を開きます。左側で別のMCAPを選ぶと、右側のLichtblickで見る記録を切り替えられます。例えば、さっきの指令をログに出しただけの回と、実際に走らせた回を順番に開いてみます。

![MCAP NavigatorのファイルツリーでS1のセッションを選択した画面](./images/mcap-navigator.png)
*左のツリーで workspace → s1 → results → sessions と開き、アプリ名と実行日時をたどります。recording の中にある recording_0.mcap を選ぶと、右側にそのときの様子が出てきます。*

![MCAP Navigatorで駆動版の記録を開き、Lichtblickで車体、カメラ映像、車輪速度を同時に再生](./images/s1-mcap.png)
*今度は車体を動かしたときの記録です。左のツリーを畳んで、下のグラフまで見えるようにしました。下の時間軸を動かすと、3Dの車体と右上の映像、下の車輪の速度が一緒に変わります。*

カメラにはどちらも赤い球が写っていますが、走らせた回は下のWheelのグラフが動いています。気になるところで一時停止して、同じ記録の中で次のデータを見比べます。以下は2ノード版の例です。

| トピック | わかること |
|---|---|
| `/sim/local/ball` | 認識モデルがどこにボールがあると思ったか |
| `/sim/sim/ball` | SIM上で本当はどこにボールを置いたか |
| `/sim/joint_states` | そのときジンバルがどちらを向いていたか |
| `/sim/tf` | 車体がどこにいて、どちらを向いていたか |
| `/sim/leds/color` | LEDを何色にしたか |

`/sim/sim/ball` は、`sim` が2回出てきますが、書き間違いではありません。最初の `/sim` は名前空間で、あとの `sim/ball` がSIMだけで使える正解の位置です。こちらはワールド上の座標で、`local/ball` のほうは画像上のピクセル座標です。

3Dで機体の向きを見ながら、画像の上に検出した丸を重ねたり、ジンバルの角度をグラフにしたり、トピックの更新頻度を見たりします。ボールを追えなくなった瞬間に戻って、丸が先に消えたのか、丸は出ているのに車体がついていかなかったのかを見られるのが便利です。

# これをどうやってS1の中で動かすのか

さて、ここまではPCの中で動かしてきたわけですが、私がもともとやりたかったのは、S1のインテリジェントコントローラーの中で自作のアプリを動かすことです。

先に書いておきますと、今回の2ノード版でボールを追いかけるところまで確認できているのはSIM上です。ここからは実機向けにどういう仕組みを用意したか、という話になります。

最初の章で `s1 setup` を済ませた機体には、すでにLauncherと独自のサービスが入っています。あとは、SIMで試したアプリを機体向けにビルドして送り込むだけです。

対象にしているS1のコントローラーはARMv7で、OSはAndroid 4.4.4です。今どきのPCのように、ちょっとPythonの環境を作ってPyTorchを入れて、というわけにもいきません。

そこで、PCで学習したものを一度ONNXに書き出し、onnx2cでCのソースコードに変換してしまいます。

```mermaid
flowchart TB
  subgraph pc["開発用PC"]
    A["PyTorchで学習"] --> B["vision.onnx / plan.onnx"]
    B --> C["onnx2cでmodel.cを生成"]
    C --> D["C++アプリに組み込む"]
    D --> E["x86_64向けにビルド"]
    E --> F["PCのSIMで確認"]
    D --> G["Android ARMv7向けにクロスコンパイル"]
  end
  subgraph s1["S1のインテリジェントコントローラー"]
    H["Launcher / アプリの展開と起動"]
    H --> V["vision"]
    H --> P["plan"]
    V -->|"local/ball"| P
  end
  G -->|"Wi-Fiで配布"| H
```

先ほどの `s1 project new` で作った `vision` や `plan` のフォルダをのぞくと、`model.c` ができています。これが学習したモデルです。C++側からは `model::forward(x, y)` という形で呼べます。

`io.yaml` の `model.inputs` と `model.outputs` で、どのメッセージのどの値を、何番目の入力や出力にするのかを指定しておきます。そうすると、受信したメッセージを配列に詰める部分や、推論結果をまたメッセージに戻す部分も生成できます。

これなら、機体側にPyTorchやONNX Runtimeを入れずに済みます。ただし、どんなモデルでもCに変換できるわけではありませんし、S1のCPUでカメラのフレームレートに間に合うかどうかは、また別の話です。

ちなみに、Core i7-14700Kの1コアで計った例では、認識が1枚あたり約5ms、行動計画は約0.003msでした。S1のARMv7でどれぐらいかかるかは、これから確認したいところです。

## カメラの画像を毎回Wi-Fiで送るのか？

カメラの画像は640×360のYUY2ですので、1枚で460,800バイト。仮に毎秒30枚をそのまま送ると、画像だけで毎秒約13.8MB、ビットにすると約111Mbpsになります。しかも、PCで処理したら今度は指令をS1に送り返さないといけません。

ということで、機体の中でできることは、なるべく機体の中でやってしまいたいわけです。

```mermaid
flowchart TB
  subgraph robot["S1内部 / Nativeを使う場合"]
    C["s1_camera"] -->|"共有メモリで画像を渡す"| V["vision"]
    V -->|"機体内IPC"| P["plan"]
    T["s1_telemetry"] -->|"ジンバル角"| R["onboard_relay"]
    R --> P
    P -->|"駆動版の指令"| R
    R --> T
    T <--> J["DJI純正の車体サービス"]
    L["Launcher"] -->|"走行許可"| T
  end
  subgraph pc["開発用PC"]
    O["ROS 2 / 記録・モニタリング"]
    M["s1コマンド"]
  end
  O <-->|"Zenoh / Wi-Fi"| T
  M -->|"TLS / 配布・起動・停止"| L
```

通信方式は、ビルドや配布のときにZenohとNativeを選べるようにしています。

- **Zenoh** は、機体の中の各ノードがZenohで通信します。PCのROS 2側は `rmw_zenoh_cpp` を使って接続します。
- **Native** は、機体内のプロセス同士で共有メモリを使います。外部とやりとりしたい信号だけを `onboard_relay` で中継します。

例えば、カメラ画像は機体内の `vision` に直接渡して、PCからはボールの検出結果だけ見たい、といった構成がとれます。もちろんPCで映像も見たければ、その分の通信は発生します。

ちなみに、機体の状態をモニタリングできることと、車輪を動かせることは分けています。

## 実機で動かすときのコマンド

実機で動かすときも、コマンドはSIMのときとほとんど同じです。例えば、先ほどの `navapp` なら以下のようになります。

```bash
s1 project build navapp
s1 bench navapp --raised --live
```

`--sim` を外した `build` が、Android ARMv7向けのクロスコンパイルです。`s1 bench` は、アプリをWi-Fiで機体に一時的に送り込んで起動し、終わったら撤去します。`--raised` は「四輪を浮かせて固定したことを自分で確かめました」という印で、これを付けないと動きません。`--live` を付けると、SIMのときと同じLichtblickの画面で実機のデータを見られます。なお、この `navapp` は目標点をトピックで受け取って走るアプリなので、実機では目標点を送るものを別に用意しないと走り出しません。

機体に常駐させたい場合は、Hello Worldのときと同じく `deploy` と `start` です。

```bash
s1 project deploy navapp
s1 project start navapp --supervised --seconds 30
```

車輪やジンバルを動かすアプリは、`--supervised` を付けた監視付きの起動の間だけ、実際に機体を動かせます。普通に `start` しただけだと、アプリが走行指令を出しても車体は動きません。止まらなくなったときのために、別の端末で `s1 estop stop`（ソフトウェアの非常停止）をすぐ打てるようにしておくと安心です。

:::message alert
実機で車輪を動かすときは、まず四輪を浮かせて機体を固定し、周囲に人や物がないことを確認してください。障害物を避ける機能はありません。S1への独自SDKの導入は、作業に失敗すると機体が起動しなくなるおそれがあります。実機を扱う場合は[導入と復旧の手順](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/Technical/RoboMaster-S1/04-robomaster-s1.md)を先に確認してください。
:::

# そういえばMicroduckは？

冒頭でMicroduckの話をしておきながら、ほとんどS1の話になってしまいました。。。

![MuJoCoの床の上で片脚を前に出すMicroduck](./images/microduck-walk.png)
*15関節の目標角をPPOで学習させたMicroduck。MuJoCoでの歩行を横から見たところです。*

## ダックも自分で報酬を変えてみる

```bash
duck project new myduck --training --example locomotion --algorithm ppo
```

`workspace/microduck/training/myduck/reward.py` の `score` を開いてみます。例えば横に流れるのが気になるなら、速度の誤差を割っている `[.05, .04, .25]` の真ん中を `.02` に変更します。同じ横方向のずれでも、二乗した誤差が4倍になります。

```bash
duck train myduck --engine mujoco --device cpu --parallel 16 --iterations 5 --seed 50
duck sim myduck --stage zero --seconds 8
duck sim myduck --stage walk --seconds 15 --speed 0.10
```

まず初期状態を、次に歩行を確認します。横に流れなくなっても、その場に立ち止まっているだけでは困ります。前進距離と左右の足の交代回数も一緒に見ます。詳しい手順は[関節の目標角をPPOで学習するチュートリアル](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/User/Microduck/13-locomotion.md)にまとめました。

## 純正の歩行モデルと組み合わせる場合

Microduckは純正で強化学習を行う環境が用意されていて、歩行モデルを動かす `robotd` というプログラムがあります。なので、こちらはまず `robotd` をそのまま使って、その横にROS 2のトピックとやりとりする `duck_bridge` を置く構成にしています。

```mermaid
flowchart TB
  subgraph sim["PC上のSIM"]
    A["自作のC++アプリ"] <-->|"odom / cmd_vel"| B["duck_bridge"]
    B <-->|"Unixドメインソケット"| R["robotd --sim"]
    R <-->|"TCP"| M["MuJoCo / body_server"]
  end
  B -->|"Zenoh"| L["ROS 2 / Lichtblick・MCAP"]
```

面白いのは、同じ「目標まで歩いていく」という話でも、すでに歩けるダックにどちらに向かって歩くかを学習させるのと、そもそもどうやって立ち上がって脚を交互に動かすのかを学習させるのとで、やることが全然違うところです。

前者は[純正の歩行モデルを使った目標追従](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/User/Microduck/02-mujoco.md)、後者は[15関節の目標角を出して座った状態から立ち上がるサンプル](https://github.com/tatsuyai713/robo-dev-env/blob/main/docs/MD/User/Microduck/10-direct-joints.md)を用意しました。後者はSIM専用です。

![純正robotdのSIM記録をLichtblickで再生したMicroduckの姿勢と関節角のグラフ](./images/microduck-mcap.png)
*こちらは純正のrobotdをSIMで動かした記録です。中央下のグラフに注目してみてください。立ち上がって歩き始めたところから、関節角の波形が周期的に変わっています。*

繰り返しになりますが、まだ手元にMicroduckがないので、私が確認できているのはSIMまでです。実機が来たら、まずはSIMで記録した関節の動きと、実際の機体の関節の動きを並べて見てみたいと思っています。

# おわりに

もともとは、S1の中で自分の書いたC++のプログラムを動かしたかったわけですが、学習したものを動かそうとするとSIMが欲しくなり、SIMで動くようになると今度は実機と見比べたくなり、そうすると記録を取って、あとからかんたんに開けるようにしたくなり、といった感じで、ずいぶんいろいろなものが入ってしまいました。

機種ごとに違う部分は `robot.yaml` や信号の定義、機体との通信や配布を担当するアダプターに分けています。さすがに設定ファイルを1個書けばどんなロボットでも動く、というわけにはいきませんが、別のロボットを追加するときにも、学習やビルド、記録の部分はできるだけ使い回せるようにしています。

とりあえず、以前S1を買ったものの、最近はすっかり部屋の隅でオブジェになっているという方もいらっしゃるのではないでしょうか。バッテリーを充電する前に、まずはPCの中のS1で遊んでみてください。

https://github.com/tatsuyai713/robo-dev-env