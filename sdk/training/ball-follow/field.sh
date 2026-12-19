#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../../.." && pwd)
if [[ $root == / ]]; then root=/robo-dev-env; fi
cd "$root"
usage() { echo "usage: $0 NAME [--preview]" >&2; }
[[ ${1:-} =~ ^[a-z][a-z0-9_-]{0,30}$ ]] || { usage; exit 2; }
name=$1
shift
dir=workspace/s1/results/ball-follow/$name
[[ $# == 0 || ( $# == 1 && $1 == --preview ) ]] || { usage; exit 2; }
python=dev-env/artifacts/field-venv/bin/python
if [[ ! -x $python ]]; then python=python3; fi
"$python" "$here/field.py" "$dir" "$@"
echo "$dir/field.$([[ $# == 1 ]] && echo png || echo mp4)"
