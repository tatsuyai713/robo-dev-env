# Run on Android via adb shell. Arguments supplied by sdk/s1.
set -eu
node=$1
mode=$2
dest=$3
[ -c "$node" ] || { echo "No capture device: $node"; exit 1; }
app=/data/local/tmp/robot-sdk/s1_snapshot
[ -x "$app" ] || exit 1
umask 077
[ "$mode" = normal ] || exit 2
[ "$(getprop init.svc.dji_camera)" = stopped ] || {
    echo "Stock camera in use. Snapshot skipped."
    exit 1
}
"$app" "$node" > "$dest"
echo SNAPSHOT_OK
