# Isaac Sim 5.1 の RTX カメラを確認する

RoboMaster S1 と Microduck は標準の `robot-dev-isaac:2.3.1` を使います。既存のイメージをそのまま使用する場合は、リポジトリ直下で次を一度実行します。新規セットアップの `./dev-env/scripts/isaac build` ではこの手順も実行されます。

```bash
./dev-env/scripts/isaac prepare-rtx
```

BuildKit の local 出力で `dev-env/artifacts/isaac-rtx/` に共有ライブラリと登録用 JSON を保存します。専用の Docker イメージは作成しません。Compose がこのディレクトリを読み取り専用でマウントし、コンテナの起動時に Vulkan レイヤーを登録します。ホストの Vulkan 設定は変更しません。

[NVIDIA の利用条件](https://www.nvidia.com/en-us/agreements/enterprise-software/nvidia-isaac-sim/) に同意した場合だけ次を実行します。

```bash
ACCEPT_EULA=Y ./dev-env/scripts/isaac check-rtx
```

機体や学習データは不要です。Isaac Lab のカメラを原点に置いて 1 m 先の赤い箱を撮影し、160 × 90 の画像の中央で赤が緑・青より強く、箱の前面までの深度が 0.75 m（許容差 1 cm）になったときに `RTX OK` と RGB 値が表示されます。初回はシェーダーのコンパイルに数分かかる場合があります。キャッシュを Docker ボリューム `isaac-shaders` と `isaac-kit-shaders` に保存します。

## 対策の適用範囲

Isaac Sim 5.1 と Linux 版 NVIDIA 615.71.09 で、空のシーンでも RTX の `librtx.scenedb.plugin.so` 初期化時に異常終了しました。[同じ組み合わせの障害報告](https://github.com/isaac-sim/IsaacSim/issues/912)があります。

この環境では Vulkan の[単一メモリ割り当ての上限](https://docs.vulkan.org/refpages/latest/refpages/source/VkPhysicalDeviceMaintenance3Properties.html)が 64 ビット符号なし整数の最大値でした。SDK の Isaac コンテナで NVIDIA デバイスがこの値を返す場合だけ、Vulkan レイヤーがアプリに 2 GiB と通知します。GPU メモリの総量や CUDA の割り当ては変更しません。単一の割り当てが 2 GiB を超えるシーンには注意してください。

適用時は `[Isaac RTX] Vulkan maxMemoryAllocationSize UINT64_MAX -> 2 GiB` と表示されます。新しいドライバーで比較する場合は `ROBO_DISABLE_KIT51_RTX=1` をコマンドの前に指定すると無効になります。影響のある環境で無効にすると再び異常終了するため、学習や記録の途中では変更しないでください。

## CPU とメモリの制限

同じ開発環境の Isaac は一度に 1 件だけ起動します。学習、再生、診断が重なると後から起動したコンテナは終了コード 75 で停止します。ロックはコンテナが終了すると解除されます。`.kit.lock` ファイルは削除しないでください。

CPU 使用量の既定上限は 6 コア相当、ホストメモリは 16 GiB、追加のスワップ領域は 0 です。VRAM の総使用量は制限していません。並列台数が多いときはまず `--parallel` を減らしてください。上限を変更する場合は `ROBO_ISAAC_CPUS` と `ROBO_ISAAC_MEMORY` を使います。たとえば `ROBO_ISAAC_CPUS=4 ROBO_ISAAC_MEMORY=12g ACCEPT_EULA=Y ./dev-env/scripts/isaac check-rtx` でより小さい上限を試せます。

## 検証記録

Linux 版 615.71.09、RTX A2000 Laptop GPU、Isaac Sim 5.1 で同じ箱を撮影しました。上限の報告値が元のままでは起動時に異常終了し、4 GiB のときは背景色だけが映り、深度が無限大でした。2 GiB にすると箱の前面が 0.750 m、中央部の平均 RGB は (242.1, 96.2, 96.1) になりました。この互換処理は SDK 側で適用しており、NVIDIA のドライバーやプラグイン本体は変更していません。
