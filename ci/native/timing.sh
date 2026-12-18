#!/usr/bin/env bash
set -euo pipefail
/out/sil/timing --echo >/tmp/ready &
echo_pid=$!
trap 'kill -INT "$echo_pid" 2>/dev/null || :; wait "$echo_pid" || :' EXIT
for ((attempt=0;attempt<100;attempt++)); do
    if grep -qx ready /tmp/ready; then break; fi
    sleep .05
done
grep -qx ready /tmp/ready
timeout -k 1 20 /out/sil/timing >/out/native.csv
