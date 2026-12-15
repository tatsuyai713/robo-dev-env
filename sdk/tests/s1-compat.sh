#!/usr/bin/env bash
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/sdk" "$tmp/dev-env/scripts"
cp "$root/sdk/s1" "$tmp/sdk/"
cat > "$tmp/dev-env/scripts/workspace" <<'MOCK'
#!/usr/bin/env bash
case "$*" in
  up*) ;;
  *get-state) echo device ;;
  *ro.build.version.sdk) echo "$API" ;;
  *ro.product.cpu.abilist) echo "$LIST" ;;
  *ro.product.cpu.abi) echo armeabi-v7a ;;
  *'shell id') echo 'uid=2000(shell)' ;;
  *'file -b '*) echo "$*" >> "$LOG"; exit 1 ;;
  *) exit 2 ;;
esac
MOCK
chmod +x "$tmp/dev-env/scripts/workspace"
export LOG=$tmp/log
for api in 16 19 20 21 31; do
    abi=armeabi-v7a
    if (( api < 21 )); then abi=legacy; fi
    if (( api == 31 )); then abi=arm64-v8a; fi
    list=
    if (( api == 31 )); then list=arm64-v8a,armeabi-v7a; fi
    API=$api LIST=$list "$tmp/sdk/s1" probe test | grep -F "variant: $abi" >/dev/null
    API=$api LIST=$list "$tmp/sdk/s1" deploy test || :
    grep -q "/apps/$abi/s1_node" "$LOG"
    : > "$LOG"
done
for api in 15 16 18; do
    if API=$api LIST='' "$tmp/sdk/s1" deploy test s1_lwrcl; then exit 1; fi
    [[ ! -s $LOG ]]
done
API=19 LIST=armeabi-v7a "$tmp/sdk/s1" deploy test s1_lwrcl || :
grep -q "/apps/lwrcl32/s1_lwrcl" "$LOG"
for abi in arm64-v8a armeabi-v7a; do
    : > "$LOG"
    API=31 LIST=arm64-v8a,armeabi-v7a S1_LWRCL_BACKEND=native S1_LWRCL_ABI=$abi "$tmp/sdk/s1" deploy test status || :
    grep -q "/apps/native-$abi/status" "$LOG"
done
echo "S1 API / ABI selection passed"
