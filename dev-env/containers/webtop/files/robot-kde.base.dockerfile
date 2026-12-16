# syntax=docker/dockerfile:1

# Base image must be provided via --build-arg BASE_IMAGE=<image>
ARG BASE_IMAGE=scratch
FROM ros:jazzy-ros-base AS ros-apt-source
FROM robot-dev-lwrcl:jazzy AS lwrcl
FROM robot-dev-android:ndk-r28c AS android
FROM ${BASE_IMAGE} AS desktop-tools

USER root
RUN set -eux; \
    UBUNTU_VERSION="$(. /etc/os-release && echo ${VERSION_ID})"; \
    if dpkg --compare-versions "$UBUNTU_VERSION" ge "26.04"; then \
      # Ubuntu 26.04+ (Plasma 6): use fcitx5
      apt-get update && \
      DEBIAN_FRONTEND=noninteractive apt-get install --no-install-recommends -y \
        language-pack-ja-base language-pack-ja im-config \
        fonts-noto-cjk fonts-noto-color-emoji \
        fcitx5 fcitx5-anthy fcitx5-config-qt kde-config-fcitx5 \
        fcitx5-frontend-gtk3 fcitx5-frontend-gtk4 fcitx5-frontend-qt5 fcitx5-frontend-qt6 && \
      locale-gen ja_JP.UTF-8 && \
      update-locale LANG=ja_JP.UTF-8 LANGUAGE=ja_JP:ja LC_ALL=ja_JP.UTF-8 && \
      apt-get clean && rm -rf /var/lib/apt/lists/*; \
      echo "ja_JP.UTF-8 UTF-8" > /etc/locale.gen || true; \
      echo 'LANG=ja_JP.UTF-8' > /etc/default/locale; \
      echo 'LANGUAGE=ja_JP:ja' >> /etc/default/locale; \
      echo 'LC_ALL=ja_JP.UTF-8' >> /etc/default/locale; \
      rm -f /etc/localtime; \
      ln -snf /usr/share/zoneinfo/Asia/Tokyo /etc/localtime; \
      echo "Asia/Tokyo" > /etc/timezone; \
    else \
      # Ubuntu 22.04/24.04: use fcitx4
      apt-get update && \
      DEBIAN_FRONTEND=noninteractive apt-get install --no-install-recommends -y \
        language-pack-ja-base language-pack-ja im-config \
        fonts-noto-cjk fonts-noto-color-emoji \
        fcitx fcitx-bin fcitx-data fcitx-table-all \
        fcitx-anthy fcitx-config-gtk \
        fcitx-frontend-gtk2 fcitx-frontend-gtk3 fcitx-frontend-qt5 \
        fcitx-module-dbus fcitx-module-kimpanel fcitx-module-x11 fcitx-module-lua fcitx-ui-classic \
        kde-config-fcitx && \
      locale-gen ja_JP.UTF-8 && \
      update-locale LANG=ja_JP.UTF-8 LANGUAGE=ja_JP:ja LC_ALL=ja_JP.UTF-8 && \
      apt-get clean && rm -rf /var/lib/apt/lists/*; \
      echo "ja_JP.UTF-8 UTF-8" > /etc/locale.gen || true; \
      echo 'LANG=ja_JP.UTF-8' > /etc/default/locale; \
      echo 'LANGUAGE=ja_JP:ja' >> /etc/default/locale; \
      echo 'LC_ALL=ja_JP.UTF-8' >> /etc/default/locale; \
      rm -f /etc/localtime; \
      ln -snf /usr/share/zoneinfo/Asia/Tokyo /etc/localtime; \
      echo "Asia/Tokyo" > /etc/timezone; \
    fi

# USB device permission fix for WSL and container environments (amd64 only)
# In WSL (usbipd) and some Docker setups, USB devices appear as root:root 0600.
# udev rules apply only where udevd runs, which this environment does not rely on;
# the svc-usb-perms daemon handles hot-plugged devices when udev is unavailable.
RUN set -eux; \
  ARCH="$(dpkg --print-architecture)"; \
  if [ "${ARCH}" = "amd64" ]; then \
    # udev rules for USB devices and USB serial adapters
    mkdir -p /etc/udev/rules.d; \
    printf '%s\n' \
      '# USB devices (debug probes, DFU targets, ...)' \
      'SUBSYSTEM=="usb", MODE="0666", GROUP="plugdev"' \
      '# Generic USB serial adapters' \
      'KERNEL=="ttyACM[0-9]*", MODE="0666", GROUP="dialout"' \
      'KERNEL=="ttyUSB[0-9]*", MODE="0666", GROUP="dialout"' \
      > /etc/udev/rules.d/99-usb-dev.rules; \
  fi

# USB permission fix script (amd64 only, for environments without working udevd)
RUN <<'FIXUSB_EOF'
#!/bin/bash
set -eux
ARCH="$(dpkg --print-architecture)"
if [ "${ARCH}" = "amd64" ]; then
cat > /usr/local/bin/fix-usb-perms.sh <<'SCRIPT_EOF'
#!/bin/bash
# Fix USB device permissions in container environments (WSL, Docker)
# where udev rules may not trigger and devices are root-owned.
#
# Docker copies the device nodes only when the container starts. A device
# attached later (for example with "usbipd attach --wsl") is listed by lsusb,
# which reads /sys, but has no node in /dev, so libusb tools
# (OpenOCD, flashing tools) and serial terminals cannot open it.
# sync_nodes creates the missing nodes of /dev/bus/usb and of the USB serial
# ports from /sys and removes the nodes of devices that are gone. mknod needs
# device cgroup access to USB (189), ACM (166) and USB serial (188) character
# devices. compose.yaml grants it with device_cgroup_rules, without privileged mode.

# make_node <node> <major:minor>: create the character device if it is missing
# or has another device number
make_node() {
  local node="$1" major="${2%:*}" minor="${2#*:}"
  if [ -c "$node" ] && [ "$(stat -c '%t:%T' "$node")" = "$(printf '%x:%x' "$major" "$minor")" ]; then
    return 0
  fi
  mkdir -p "${node%/*}"
  rm -f "$node"
  mknod "$node" c "$major" "$minor" && \
    echo "[fix-usb-perms] Created $node ($major:$minor)"
}

sync_nodes() {
  local d node keep=" "
  for d in /sys/bus/usb/devices/*; do
    [ -f "$d/dev" ] && [ -f "$d/busnum" ] && [ -f "$d/devnum" ] || continue
    node=$(printf '/dev/bus/usb/%03d/%03d' "$(cat "$d/busnum")" "$(cat "$d/devnum")")
    make_node "$node" "$(cat "$d/dev")" || continue
    keep="$keep$node "
  done
  for node in /dev/bus/usb/*/*; do
    [ -c "$node" ] || continue
    case "$keep" in
      *" $node "*) ;;
      *) rm -f "$node" && echo "[fix-usb-perms] Removed $node" ;;
    esac
  done
  rmdir /dev/bus/usb/* 2>/dev/null || true

  for d in /sys/class/tty/ttyACM* /sys/class/tty/ttyUSB*; do
    [ -f "$d/dev" ] || continue
    make_node "/dev/${d##*/}" "$(cat "$d/dev")" || true
  done
  for node in /dev/ttyACM* /dev/ttyUSB*; do
    [ -c "$node" ] || continue
    [ -e "/sys/class/tty/${node##*/}" ] || { rm -f "$node" && echo "[fix-usb-perms] Removed $node"; }
  done
}

fix_perms() {
  sync_nodes
  # Fix /dev/bus/usb devices
  if [ -d /dev/bus/usb ]; then
    find /dev/bus/usb -type c 2>/dev/null | while read -r dev; do
      cur_mode=$(stat -c '%a' "$dev" 2>/dev/null)
      if [ "$cur_mode" != "666" ]; then
        chmod 0666 "$dev" 2>/dev/null && \
          echo "[fix-usb-perms] Fixed $dev (was $cur_mode)"
      fi
    done
  fi
  # Fix serial devices (ttyACM*, ttyUSB*)
  for dev in /dev/ttyACM* /dev/ttyUSB*; do
    [ -e "$dev" ] || continue
    cur_mode=$(stat -c '%a' "$dev" 2>/dev/null)
    if [ "$cur_mode" != "666" ]; then
      chmod 0666 "$dev" 2>/dev/null && \
        echo "[fix-usb-perms] Fixed $dev (was $cur_mode)"
    fi
  done
}

# Daemon mode: poll periodically for hot-plugged devices
# (run by the s6 service svc-usb-perms; the desktop icon "Enable USB Devices"
# runs one pass at once through container-usb.sh)
if [ "${1:-}" = "--daemon" ]; then
  INTERVAL="${2:-2}"
  echo "[fix-usb-perms] Starting USB permission daemon (interval: ${INTERVAL}s)"
  while true; do
    fix_perms
    sleep "$INTERVAL"
  done
else
  fix_perms
fi
SCRIPT_EOF
chmod 755 /usr/local/bin/fix-usb-perms.sh
fi
FIXUSB_EOF

# s6-rc longrun service for USB permission daemon (amd64 only)
RUN set -eux; \
  ARCH="$(dpkg --print-architecture)"; \
  if [ "${ARCH}" = "amd64" ]; then \
    mkdir -p /etc/s6-overlay/s6-rc.d/svc-usb-perms/dependencies.d; \
    echo "longrun" > /etc/s6-overlay/s6-rc.d/svc-usb-perms/type; \
    printf '%s\n' \
      '#!/usr/bin/with-contenv bash' \
      'exec /usr/local/bin/fix-usb-perms.sh --daemon 2' \
      > /etc/s6-overlay/s6-rc.d/svc-usb-perms/run; \
    chmod +x /etc/s6-overlay/s6-rc.d/svc-usb-perms/run; \
    touch /etc/s6-overlay/s6-rc.d/svc-usb-perms/dependencies.d/init-services; \
    touch /etc/s6-overlay/s6-rc.d/user/contents.d/svc-usb-perms; \
  fi

# Robot development tools and KDE launcher.
USER root
COPY --from=ros-apt-source /usr/share/ros-apt-source/ros2.sources /etc/apt/sources.list.d/ros2.sources
COPY --from=ros-apt-source /usr/share/keyrings/ros2-archive-keyring.gpg /usr/share/keyrings/
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential cmake ninja-build git python3-venv python3-colcon-common-extensions libglfw3 libegl1 \
    ros-jazzy-ros-base ros-jazzy-xacro socat ros-jazzy-rmw-zenoh-cpp ros-jazzy-ffmpeg-image-transport \
    ros-jazzy-rosbag2-storage-mcap ros-jazzy-rviz2 ros-jazzy-robot-state-publisher \
    && rm -rf /var/lib/apt/lists/*
COPY --from=lwrcl /opt/zenoh /opt/zenoh
COPY --from=lwrcl /opt/zenoh-libs /opt/zenoh-libs
COPY --from=android /opt/android-ndk /opt/android-ndk
COPY --from=android /opt/android/zenoh /opt/android/zenoh
RUN printf '%s\n' /opt/zenoh/lib /opt/zenoh-libs/lib > /etc/ld.so.conf.d/robot-lwrcl.conf && ldconfig

COPY config/simulation.requirements.txt config/microduck.requirements.txt /tmp/robot-requirements/
RUN /usr/bin/python3 -m venv --system-site-packages /opt/sim \
    && /opt/sim/bin/pip install --no-cache-dir torch==2.9.1 --index-url https://download.pytorch.org/whl/cpu \
    && /opt/sim/bin/pip install --no-cache-dir -r /tmp/robot-requirements/simulation.requirements.txt \
    -r /tmp/robot-requirements/microduck.requirements.txt \
    && rm -rf /tmp/robot-requirements

COPY scripts/ros-entrypoint /usr/local/bin/robot-entrypoint
ENV ANDROID_NDK_HOME=/opt/android-ndk ROBOT_PYTHON=/opt/sim/bin/python
RUN /usr/bin/python3 -c "from PyQt5 import QtWidgets"
LABEL io.robot-dev.desktop.role="base"

# Backport the connection lifetime fix when building on a pre-fix Webtop base.
RUN --mount=type=bind,source=containers/webtop/files/selkies-monitor-lifetime.py,target=/tmp/selkies-monitor-lifetime.py \
    /opt/selkies-env/bin/python3 /tmp/selkies-monitor-lifetime.py /opt/selkies-env/lib/python*/site-packages/selkies/selkies.py
ENV SELKIES_GPU_STATS=false
LABEL io.webtop.selkies.monitors="connection"
