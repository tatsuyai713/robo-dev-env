#!/bin/sh
set -eu
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cd "$tmp"
sed -e 's@/init\*\.rc .*; do@./init.rc; do@' -e 's@^app=.*@app=./capture@' /sdk/tools/s1-camera.sh > camera
printf '#!/bin/sh\nexit "$STATUS"\n' > capture
chmod +x capture
cat > mock <<'MOCK'
id(){ echo 0; }
getprop(){ cat state; }
setprop(){
    echo "$1" >> calls
    case "$1" in ctl.start) echo running > state;; ctl.stop) echo stopped > state;; esac
}
. ./camera
MOCK
echo running > state
echo 'service dji_camera /system/bin/dji_camera' > init.rc
for STATUS in 0 1; do
    export STATUS
    : > calls
    rc=0
    sh mock /dev/null --pause-stock out || rc=$?
    test "$rc" = "$STATUS"
    test "$(cat state)" = running
    test "$(cat calls)" = "$(printf 'ctl.stop\nctl.start')"
done
: > calls
echo 'service dji_camera /system/bin/other' > init.rc
if sh mock /dev/null --pause-stock out; then exit 1; fi
test ! -s calls
