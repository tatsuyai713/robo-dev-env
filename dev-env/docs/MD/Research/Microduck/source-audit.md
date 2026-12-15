# Microduck 純正 OS と robotd の調査範囲

2026-12-12 調査。[公式 OS の構成][os] と [公開アプリケーションのソース][app] を別々に確認した。以下の既定値はリンク先の版に基づく。個別の出荷機に搭載されたソフトウェアの版、追加パッケージ、実測周期は未確認。

| 調査対象 | 照合した項目 | 適用上の注意 |
|---|---|---|
| OS の構成 | Linux の起動とサービス配置 | 出荷イメージとの一致は未確認 |
| robotd のソース | 起動、20 ms 周期の処理、推論と関節指令 | 設定周期と実測周期は異なる |
| SDK との対応 | 状態通知、ブリッジと SIL | 実機の配線とファームウェアに依存 |

参照した版は OS が fca0be14a95c、アプリケーションが 0a42f5e62858 です。差分を調べる場合はサービス設定と制御ループを別々に照合してください。

[現行の技術解説](../../Technical/Microduck/02-microduck-internals.md) ｜ [robotd 通信仕様](../../Technical/Microduck/03-robotd-internals.md)

[os]: https://github.com/pollen-robotics/microduck_yocto/blob/fca0be14a95cfc06c7be5176aaa860ce2fceef04/README.md#L1-L44
[app]: https://github.com/pollen-robotics/microduck/blob/0a42f5e62858fe7d13b7fad3398ff2d6ede2fafa/README.md
