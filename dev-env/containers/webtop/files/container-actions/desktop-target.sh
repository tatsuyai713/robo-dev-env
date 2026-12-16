# Resolve only this Compose desktop. Hostnames are shared with other projects.
HOST_DOCKER=/var/run/docker.sock
DOCKER_CMD=(docker -H "unix://$HOST_DOCKER")
FLATTEN_LIB=/usr/local/lib/docker-flatten-lib.sh
desktop_failure() {
    echo "$1" >&2
    kdialog --error "$1" --title "Desktop container" || true
    exit 1
}
[[ -S "$HOST_DOCKER" ]] || desktop_failure "Host Docker socket unavailable."
REAL_CONTAINER_NAME=$(/robo-dev-env/dev-env/scripts/workspace ps -q desktop) ||
    desktop_failure "Cannot query the Compose desktop."
[[ "$REAL_CONTAINER_NAME" =~ ^[a-f0-9]{12,64}$ ]] ||
    desktop_failure "Expected one running desktop in this project."
# Prove the candidate shares this PID namespace, even during a Compose restart.
target_ns=$("${DOCKER_CMD[@]}" exec "$REAL_CONTAINER_NAME" readlink /proc/self/ns/pid) ||
    desktop_failure "Cannot verify the running desktop."
[[ "$target_ns" == "$(readlink /proc/self/ns/pid)" ]] ||
    desktop_failure "Container identity changed. The operation was cancelled."
