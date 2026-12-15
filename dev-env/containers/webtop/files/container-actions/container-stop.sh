#!/usr/bin/env bash
set -euo pipefail
source /usr/local/lib/desktop-target.sh
if kdialog --warningcontinuecancel "Stop the KDE desktop and disconnect this session? Save your work first. The container will be retained." --continue-label Stop --title "Stop Desktop"; then
    "${DOCKER_CMD[@]}" stop "$REAL_CONTAINER_NAME" || desktop_failure "Desktop stop failed."
fi
