#!/usr/bin/env bash
# Ball-follow training (sdk/training/ball-follow/visual.py) on MuJoCo (CPU) or Isaac Lab (GPU, isaac container).
#   train        recognition (train-vision), then planning (train-plan): vision.json, plan.json
#   train-vision / train-plan   the same two stages as separate commands (10-ball-pair)
#   play         run a result in the SIM, write play-ENGINE.{json,mp4}, then the export checks of run (--check)
# Reproducible only on the same machine with the same torch build and thread count (visual.py deterministic
# sets 4): there the same command (same name aside, engine, --parallel, --iterations, --seed) gives the same
# weights on MuJoCo (CPU). Another CPU, torch version or thread count may give other weights. On Isaac the
# learning asks for deterministic CUDA kernels (an operation without one only warns), and PhysX on the GPU is
# not guaranteed to be bit-identical between runs.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
if [[ $root == / ]]; then root=/robo-dev-env; fi
cd "$root"
EX=/robo-dev-env/sdk/training/ball-follow
usage() { echo "usage: $0 train|train-vision|train-plan|play NAME --engine mujoco|isaac [--parallel N] [--iterations N] [--seed N]" >&2; }
case ${1:-} in train|train-vision|train-plan|play) op=$1; shift ;; *) usage; exit 2 ;; esac
[[ ${1:-} =~ ^[a-z][a-z0-9_-]{0,30}$ ]] || { usage; exit 2; }
name=$1
[[ $name != all ]] || { echo "all は予約語です" >&2; exit 2; }
shift
dir=workspace/s1/results/ball-follow/$name
[[ ${1:-} == --engine && ${2:-} =~ ^(mujoco|isaac)$ ]] || { usage; exit 2; }
engine=$2
shift 2
# Defaults of the guide (00 04/05, 10): measured to pass run (see the Technical guide 15).
# play: 16 environments (the earlier default of visual.py).
if [[ $op == play ]]; then parallel=16; elif [[ $engine == isaac ]]; then parallel=36; else parallel=12; fi
iterations=48
seed=43
while (( $# )); do
    [[ $1 =~ ^--(parallel|iterations|seed)$ && ${2:-} =~ ^[0-9]+$ ]] || { usage; exit 2; }
    printf -v "${1#--}" '%s' "$((10#$2))"
    shift 2
done
opts=(--parallel "$parallel" --iterations "$iterations" --seed "$seed")
if [[ $engine == isaac && ${ACCEPT_EULA:-N} != Y ]]; then
    echo 'NVIDIA 利用条件に同意した場合のみ ACCEPT_EULA=Y を指定してください' >&2
    exit 2
fi
if [[ $op == train || $op == train-vision ]]; then
    mkdir -p "$(dirname "$dir")"
    mkdir "$dir" 2>/dev/null || { echo "学習名 $name は使用済みです（$dir）。新しい学習名を指定してください。" >&2; exit 2; }
elif [[ $op == train-plan ]]; then
    test -s "$dir/vision.json" && test ! -e "$dir/plan.json" || { echo "train-plan には vision.json があり plan.json がない学習名が必要です（先に train-vision）: $dir" >&2; exit 2; }
else
    test -s "$dir/plan.json" || { echo "学習結果がありません: $dir/plan.json（学習名を確かめてください）" >&2; exit 2; }
fi
case $op in
    train) echo "[学習] $name を学習します: 認識（CNN）→ 計画（PPO）。エンジン $engine、並列 $parallel、反復 $iterations、シード $seed" ;;
    train-vision) echo "[学習] $name の認識（CNN）を学習します。シード $seed（並列と反復は使いません）" ;;
    train-plan) echo "[学習] $name の $op を実行します。エンジン $engine、並列 $parallel、反復 $iterations、シード $seed" ;;
    play) echo "[SIM] $name を $engine で動かして評価します（16 環境、6 秒）" ;;
esac
if [[ $op == play ]]; then rm -f "$dir/play-$engine.npz" "$dir/play-$engine-ball.npz"; fi
if [[ $engine == isaac ]]; then
    echo "[学習] Isaac Lab のコンテナを起動します（起動に 30 秒ほどかかります。Isaac のログも表示されます）"
    host=${ROBOT_HOST_WORKSPACE:-$root/dev-env}
    work=${ROBOT_USER_WORKSPACE:-$host/../workspace}
    dev-env/scripts/workspace run --rm -T --no-deps --pull never \
        -v "$host/../sdk:/sdk:ro" -v "$work/${dir#workspace/}:/result" \
        isaac ./isaaclab.sh -p /sdk/training/ball-follow/visual.py "$op" /result \
        --engine isaac "${opts[@]}"
else
    python3 "$here/visual.py" "$op" "$dir" --engine mujoco "${opts[@]}"
fi
took=$(printf '%d:%02d' $((SECONDS/60)) $((SECONDS%60)))
eula=''
[[ $engine == isaac ]] && eula='ACCEPT_EULA=Y '
case $op in
    train-vision)
        test -s "$dir/vision.json"
        echo "認識の学習が終わりました（所要 $took）: $dir/vision.json"
        echo "次のコマンド: ${eula}bash $EX/sim.sh train-plan $name --engine $engine" ;;
    train|train-plan)
        test -s "$dir/plan.json"
        echo "学習が終わりました（所要 $took）: $dir/vision.json と $dir/plan.json"
        echo "次のコマンド: ${eula}bash $EX/sim.sh play $name --engine $engine（SIM で動かす）、$EX/run $name（確認と書き出し）" ;;
    play)
        echo "色付きの図形がある背景（従来の評価）"
        python3 "$here/replay.py" "$dir/play-$engine"
        echo "床と無地の壁（アプリの --world ball に近い条件）"
        python3 "$here/replay.py" "$dir/play-$engine-ball"
        echo "SIM での評価が終わりました（所要 $took）: $dir/play-$engine と $dir/play-$engine-ball（各 .json と .mp4）"
        echo "続けて、書き出し前の確認（$EX/run $name）を、何も書き出さずに行います。"
        if "$here/run" "$name" --check; then
            echo "確認に通ります。次のコマンド: $EX/run $name"
        else
            echo "確認に通りません（上の「NG」の行と「次に試すこと」）。この学習結果からはプロジェクトを作れません。"
        fi ;;
esac
