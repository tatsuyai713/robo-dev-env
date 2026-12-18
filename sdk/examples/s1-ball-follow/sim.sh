#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
if [[ $root == / ]]; then root=/robo-dev-env; fi
cd "$root"
usage() { echo "usage: $0 train|train-vision|train-plan|play NAME --engine mujoco|isaac [options]" >&2; }
case ${1:-} in train|train-vision|train-plan|play) op=$1; shift ;; *) usage; exit 2 ;; esac
[[ ${1:-} =~ ^[a-z][a-z0-9_-]{0,30}$ ]] || { usage; exit 2; }
name=$1
[[ $name != all ]] || { echo "all は予約語です" >&2; exit 2; }
shift
dir=workspace/s1/results/ball-follow/$name
[[ ${1:-} == --engine && ${2:-} =~ ^(mujoco|isaac)$ ]] || { usage; exit 2; }
engine=$2
shift 2
opts=()
while (( $# )); do
    [[ $1 =~ ^--(parallel|iterations|seed)$ && ${2:-} =~ ^[0-9]+$ ]] || { usage; exit 2; }
    opts+=("$1" "$2")
    shift 2
done
if [[ $engine == isaac && ${ACCEPT_EULA:-N} != Y ]]; then
    echo 'NVIDIA 利用条件に同意した場合のみ ACCEPT_EULA=Y を指定してください' >&2
    exit 2
fi
if [[ $op == train || $op == train-vision ]]; then
    mkdir -p "$(dirname "$dir")"
    mkdir "$dir"
elif [[ $op == train-plan ]]; then
    test -s "$dir/vision.json" && test ! -e "$dir/plan.json" || { echo "Need vision.json and a new plan" >&2; exit 2; }
else
    test -s "$dir/visual.json"
fi
if [[ $op == play ]]; then rm -f "$dir/play-$engine.npz"; fi
if [[ $engine == isaac ]]; then
    host=${ROBOT_HOST_WORKSPACE:-$root/dev-env}
    work=${ROBOT_USER_WORKSPACE:-$host/../workspace}
    dev-env/scripts/workspace run --rm -T --no-deps --pull never \
        -v "$host/../sdk:/sdk:ro" -v "$work/${dir#workspace/}:/result" \
        isaac ./isaaclab.sh -p /sdk/examples/s1-ball-follow/visual.py "$op" /result \
        --engine isaac "${opts[@]}"
else
    python3 "$here/visual.py" "$op" "$dir" --engine mujoco "${opts[@]}"
fi
if [[ $op == train-vision ]]; then test -s "$dir/vision.json"; else test -s "$dir/visual.json"; fi
if [[ $op == play ]]; then python3 "$here/replay.py" "$dir/play-$engine"; fi
