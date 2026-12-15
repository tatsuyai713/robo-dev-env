#!/system/bin/sh
# Check phone connectivity prerequisites without changing init.
[ "$(getprop ro.product.model)" = L1860 ] || exit 2
[ "$(getprop ro.build.version.sdk)" = 19 ] || exit 2
i=0
while [ "$i" -lt 25 ]; do
    [ ! -e /data/sdk.disabled ] || exit 0
    ready=1
    for svc in dji_camera dji_vision dji_sw_uav dji_network dji_hdvt_uav dji_sys dji_monitor; do
        if [ "$(getprop init.svc.$svc)" != running ]; then
            ready=0
            break
        fi
    done
    if [ "$ready" = 1 ]; then
        echo "SDK profile ready"
        exit 0
    fi
    i=$((i+1))
    sleep 1
done
echo "SDK unavailable: $svc is not running"
exit 1
