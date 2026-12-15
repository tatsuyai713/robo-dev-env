#!/usr/bin/env bash
set -euo pipefail
source /usr/local/lib/desktop-target.sh
kdialog --warningcontinuecancel "Enable host USB and serial devices for this desktop session?" --title "USB Devices" || exit 0
if ! ERR=$(docker -H "unix://${HOST_DOCKER}" exec -u root "${REAL_CONTAINER_NAME}" \
        bash -ec 'touch /run/robot-usb-enabled; /usr/local/bin/fix-usb-perms.sh' 2>&1); then
    kdialog --error "Could not create the USB device nodes:\n${ERR}" --title "USB Devices" 2>/dev/null || \
        echo "ERROR: Could not create the USB device nodes: ${ERR}" >&2
    exit 1
fi

if [[ "$ERR" == *"Operation not permitted"* || "$ERR" == *"Permission denied"* ]]; then
    desktop_failure "USB access was denied: $ERR"
fi
DEVICES=$(lsusb 2>/dev/null | grep -v "Linux Foundation" || true)
SERIAL=$(ls /dev/ttyACM* /dev/ttyUSB* 2>/dev/null | tr '\n' ' ' || true)
MESSAGE="USB devices usable in this container:\n\n${DEVICES:-(no USB device attached)}\n\nSerial ports: ${SERIAL:-(none)}\n\nDevices attached later (usbipd attach --wsl) are added automatically within a few seconds."
kdialog --msgbox "${MESSAGE}" --title "USB Devices" 2>/dev/null || echo -e "${MESSAGE}"
