# A throwaway stand-in for a Microduck board, used by `duck stock fake-robot` and the SDK tests.
# Debian 13 like the board, user microduck in group robot, sshd, and the upstream robotd and
# robotctl binaries from robot-dev-robotd:local. robotd runs with --sim against a MuJoCo body
# served from a second container, so `robotctl policy load` exercises the real daemon gate.
# It has no motor bus, no updaterd and no configd: it is not a substitute for a board.
FROM robot-dev-robotd:local AS daemon
RUN cp /opt/sim/lib/python*/site-packages/onnxruntime/capi/libonnxruntime.so.* /tmp/

FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends openssh-server sudo ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system robot && useradd --system --gid robot --home-dir /var/lib/robot robot \
    && useradd --create-home --shell /bin/bash --groups robot microduck \
    && passwd -d microduck && chmod 755 /home/microduck \
    && echo 'microduck ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/microduck \
    && echo 'Not a Microduck: duck stock fake-robot' > /etc/duck-fake-robot \
    && mkdir -p /etc/robot /run/sshd /opt/robot/policies /var/lib/robot && chown robot:robot /var/lib/robot
COPY --from=daemon /usr/local/bin/robotd /usr/local/bin/robotctl /usr/local/bin/
COPY --from=daemon /tmp/libonnxruntime.so.* /usr/local/lib/
RUN ldconfig && printf '%s\n' 'PasswordAuthentication no' 'PermitRootLogin no' 'AllowUsers microduck' 'PerSourcePenalties no' \
    > /etc/ssh/sshd_config.d/fake-robot.conf
COPY --chmod=755 <<'EOF' /usr/local/bin/fake-robot
#!/bin/sh
# Start robotd like the board's unit (user robot, /run/robotd.sock, /etc/robot/robotd.toml), then sshd.
set -eu
install -m 600 -o microduck -g microduck /keys/authorized_keys -D /home/microduck/.ssh/authorized_keys
chown -R microduck:microduck /home/microduck/.ssh
cp /keys/ssh_host_ed25519_key /etc/ssh/ && chmod 600 /etc/ssh/ssh_host_ed25519_key
[ -f /etc/robot/robotd.toml ] || cp /keys/robotd.toml /etc/robot/robotd.toml
mkdir -p /run/robotd
ort=$(ls /usr/local/lib/libonnxruntime.so.* | head -n1)
# The board's unit: User=root, Group=robot, RuntimeDirectory=robotd.
( cd /var/lib/robot && exec setpriv --regid robot --clear-groups env RUST_LOG=info ORT_DYLIB_PATH="$ort" \
    DUCK_RUNTIME_DIR=/run/robotd DUCK_IDENTITY=duck-fake \
    robotd --sim "${BODY:-127.0.0.1:7801}" --params /etc/robot/robotd.toml --socket /run/robotd.sock \
    > /var/log/robotd.log 2>&1 ) &
exec /usr/sbin/sshd -D -e -h /etc/ssh/ssh_host_ed25519_key
EOF
EXPOSE 22
ENTRYPOINT ["/usr/local/bin/fake-robot"]
