# An arm64 Debian 13 stand-in with systemd, for `duck project deploy APP HOST` and `duck bridge deploy HOST`.
# Built and run for linux/arm64 (under qemu-user on an x86_64 PC). systemd is PID 1 and the user microduck
# has a lingering systemd user manager, so microduck-bridge.service and microduck-node-*.service run as
# they do on a stock Debian board. robotd is not in this image: the SDK test runs the x86_64 robotd of
# robot-dev-duck-fake-robot:trixie in a second container and shares its socket as /run/robotd.sock.
# It has no motor bus and no updaterd: it is not a substitute for a board.
FROM --platform=linux/arm64 debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends systemd systemd-sysv dbus \
        libpam-systemd openssh-server sudo ca-certificates procps iproute2 \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system robot \
    && useradd --create-home --shell /bin/bash microduck \
    && passwd -d microduck && chmod 755 /home/microduck \
    && echo 'microduck ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/microduck \
    && echo 'Not a Microduck: arm64 systemd stand-in' > /etc/duck-fake-robot \
    && mkdir -p /var/lib/systemd/linger && touch /var/lib/systemd/linger/microduck \
    && printf '%s\n' 'PasswordAuthentication no' 'PermitRootLogin no' 'AllowUsers microduck' 'PerSourcePenalties no' \
        'HostKey /etc/ssh/ssh_host_ed25519_key' > /etc/ssh/sshd_config.d/fake-robot.conf \
    && systemctl enable ssh \
    && systemctl mask getty@tty1.service console-getty.service systemd-firstboot.service
# qemu-user cannot set up the namespaces and seccomp filters of systemd's sandboxing (status 226/NAMESPACE):
# turn the sandboxing off for every system and user service of this emulated stand-in.
COPY <<'EOF' /etc/systemd/system/service.d/90-no-sandbox.conf
[Service]
PrivateTmp=no
PrivateDevices=no
PrivateNetwork=no
PrivateUsers=no
PrivateMounts=no
ProtectSystem=no
ProtectHome=no
ProtectKernelTunables=no
ProtectKernelModules=no
ProtectKernelLogs=no
ProtectControlGroups=no
ProtectClock=no
ProtectHostname=no
ProtectProc=default
RestrictNamespaces=no
RestrictAddressFamilies=
RestrictRealtime=no
RestrictSUIDSGID=no
MemoryDenyWriteExecute=no
LockPersonality=no
SystemCallFilter=
SystemCallArchitectures=
NoNewPrivileges=no
ReadWritePaths=
ReadOnlyPaths=
InaccessiblePaths=
ImportCredential=
LoadCredential=
EOF
# Emulated, the user manager starts in minutes, not seconds: give it time, and skip the user units of
# ssh-agent and D-Bus whose start hooks call back into the still-starting manager.
RUN mkdir -p /etc/systemd/user/service.d /etc/systemd/system/user@.service.d \
    && cp /etc/systemd/system/service.d/90-no-sandbox.conf /etc/systemd/user/service.d/ \
    && printf '[Service]\nTimeoutStartSec=900\n' > /etc/systemd/system/user@.service.d/90-emulated.conf \
    && systemctl --global mask ssh-agent.socket ssh-agent.service dbus.socket dbus.service
# microduck is not in group robot (the shared socket is mode 666 instead): with a supplementary group, every
# sd-bus client (systemctl --user, the user manager's own hooks) spins forever in qemu-user 10.2.3 on
# getsockopt(SO_PEERGROUPS) = -ERANGE, measured with QEMU_STRACE=1. A board has no such loop.
# Keys and the robotd socket come from the test: /keys (authorized_keys, host key) and /shared/robotd.sock.
COPY --chmod=755 <<'EOF' /usr/local/sbin/fake-robot-keys
#!/bin/sh
set -eu
install -m 600 -o microduck -g microduck /keys/authorized_keys -D /home/microduck/.ssh/authorized_keys
chown -R microduck:microduck /home/microduck/.ssh
install -m 600 /keys/ssh_host_ed25519_key /etc/ssh/ssh_host_ed25519_key
ln -sfn /shared/robotd.sock /run/robotd.sock
EOF
COPY <<'EOF' /etc/systemd/system/fake-robot-keys.service
[Unit]
Description=Install the test's SSH keys and the shared robotd socket
Before=ssh.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/fake-robot-keys
[Install]
WantedBy=multi-user.target
EOF
RUN systemctl enable fake-robot-keys.service
STOPSIGNAL SIGRTMIN+3
ENTRYPOINT ["/sbin/init"]
