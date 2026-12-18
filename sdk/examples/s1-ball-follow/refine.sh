#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
if [[ $root == / ]]; then root=/robo-dev-env; fi
cd "$root"
usage() { echo "usage: $0 NAME NEW_NAME [--gpu]" >&2; }
[[ ${1:-} =~ ^[a-z][a-z0-9_-]{0,30}$ ]] || { usage; exit 2; }
name=$1
shift
dir=workspace/s1/results/ball-follow/$name
[[ ( $# == 1 || ( $# == 2 && $2 == --gpu ) ) && $1 =~ ^[a-z][a-z0-9_-]{0,30}$ ]] || { usage; exit 2; }
test -s "$dir/visual.json"
dst=workspace/s1/results/ball-follow/$1
if [[ ${2:-} == --gpu && ${ACCEPT_EULA:-N} != Y ]]; then
    echo 'NVIDIA 利用条件に同意した場合のみ ACCEPT_EULA=Y を指定してください' >&2
    exit 2
fi
mkdir "$dst"
if [[ ${2:-} == --gpu ]]; then
    host=${ROBOT_HOST_WORKSPACE:-$root/dev-env}
    work=${ROBOT_USER_WORKSPACE:-$host/../workspace}
    dev-env/scripts/workspace run --rm -T --no-deps --pull never \
        -v "$host/../sdk:/sdk:ro" -v "$work/${dir#workspace/}:/source:ro" \
        -v "$work/${dst#workspace/}:/result" \
        isaac ./isaaclab.sh -p /sdk/examples/s1-ball-follow/refine.py /source /result
else
    python3 "$here/refine.py" "$dir" "$dst"
fi
test -s "$dst/visual.json"
