echo "--- Android ---"
id
for key in ro.build.version.release ro.build.version.sdk ro.product.cpu.abi ro.product.cpu.abilist; do
    echo "$key=$(getprop "$key")"
done
echo "--- running processes ---"
(ps -A 2>/dev/null | grep -q dji_ && ps -A || ps) | grep -E 'dji_|camera|media(server|codec)|wpa_supplicant|netd|adbd'
echo "--- init states ---"
getprop | grep -E '^\[init.svc\..*(dji|camera|media|netd|adbd|wpa)'
echo "--- service name -> executable (no arguments) ---"
for f in /init*.rc /system/etc/init/*.rc /vendor/etc/init/*.rc /odm/etc/init/*.rc; do
    [ -r "$f" ] || continue
    while read -r keyword name path rest; do
        [ "$keyword" = service ] || continue
        case "$path" in
          *dji*|*camera*|*netd|*adbd|*wpa_supplicant) echo "$f $name $path" ;;
        esac
    done < "$f"
done
echo "--- capture nodes and owners ---"
ls -l /dev/video* /dev/media* 2>/dev/null
for p in /proc/[0-9]*; do
    read -r task < "$p/comm" 2>/dev/null || continue
    case "$task" in
        dji_*|*camera*|mediaserver)
            ls -l "$p/fd/" 2>/dev/null | grep -E '/dev/(video|media|v4l)' | while read -r line; do
                echo "$task $p $line"
            done ;;
    esac
done
echo "--- network interfaces ---"
ls /sys/class/net
echo "--- DJI init declarations and triggers (names only) ---"
section=
while read -r op arg value rest; do
    case "$op" in
        on) section=event; event=$arg ;;
        service)
            section=
            case "$arg" in
                dji_*|start_dji_system) section=service; name=$arg ;;
            esac ;;
        disabled|oneshot)
            [ "$section" != service ] || echo "$name $op" ;;
        start)
            case "$arg" in
                dji_*|start_dji_system) [ "$section" != event ] || echo "$event -> $arg" ;;
            esac ;;
    esac
done < /init.rc
echo "--- DJI startup requests (source order, includes conditional branches) ---"
if [ -r /system/bin/start_dji_system.sh ]; then
    while read -r op key value rest; do
        [ "$op" = setprop ] || continue
        case "$key:$value" in
            dji.*_service:[01]|dji.hdvt_cls:[01]) echo "$key=$value" ;;
        esac
    done < /system/bin/start_dji_system.sh
fi
