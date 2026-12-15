#!/usr/bin/env bash
set -euo pipefail
source /usr/local/lib/desktop-target.sh
close_progress_dialog() {
    local handle="$1"
    local service object_path dbus_command

    read -r service object_path <<< "${handle}"
    [[ -n "${service}" && -n "${object_path}" ]] || return 0
    for dbus_command in qdbus6 qdbus-qt6 qdbus qdbus-qt5; do
        if command -v "${dbus_command}" >/dev/null 2>&1; then
            "${dbus_command}" "${service}" "${object_path}" close >/dev/null 2>&1 || true
            return 0
        fi
    done
}
# Get current image info for naming
CURRENT_IMAGE=$(docker -H "unix://${HOST_DOCKER}" inspect --format '{{.Config.Image}}' "${REAL_CONTAINER_NAME}" 2>/dev/null || echo "")
if [ -n "${CURRENT_IMAGE}" ]; then
    DEFAULT_IMAGE="${CURRENT_IMAGE}"
else
    DEFAULT_IMAGE="webtop-kde-${USER_NAME:-user}:latest"
fi

# Yes preserves the current image history. No merges only the immediately
# previous container commit with the current changes. Cancel changes nothing.
set +e
kdialog --warningyesnocancel \
    "Keep the previous Docker commit as a separate layer?\n\nContainer: ${REAL_CONTAINER_NAME}\nImage: ${DEFAULT_IMAGE}\n\nYes: Keep history and add a normal commit layer.\nNo: Merge only the previous commit and the current changes into one layer. Older base-image history is retained.\nCancel: Do nothing." \
    --yes-label "Yes - Keep History" \
    --no-label "No - Merge Previous" \
    --cancel-label "Cancel" \
    --title "Container Commit" 2>/dev/null
dialog_result=$?
set -e

case "${dialog_result}" in
    0) commit_mode=history ;;
    1) commit_mode=merge_previous ;;
    *) exit 0 ;;
esac

# Show progress
kdialog_progress=$(kdialog --progressbar "Saving container image..." 0 2>/dev/null || true)

# Execute a normal layered commit or merge only the newest two commit layers.
if [[ "${commit_mode}" == "history" ]]; then
    set +e
    save_output=$("${DOCKER_CMD[@]}" commit --message "Container Commit" \
        "${REAL_CONTAINER_NAME}" "${DEFAULT_IMAGE}" 2>&1)
    save_status=$?
    set -e
else
    if [[ ! -r "${FLATTEN_LIB}" ]]; then
        save_output="Container image helper is missing: ${FLATTEN_LIB}"
        save_status=1
    else
        # shellcheck source=/dev/null
        source "${FLATTEN_LIB}"
        set +e
        export DOCKER_HOST="unix://${HOST_DOCKER}"
        save_output=$(docker_merge_previous_commit "${REAL_CONTAINER_NAME}" "${DEFAULT_IMAGE}" 2>&1)
        save_status=$?
        set -e
    fi
fi

if [[ "${save_status}" -eq 0 ]]; then
    if [ -n "${kdialog_progress}" ]; then
        close_progress_dialog "${kdialog_progress}"
    fi
    if [[ "${commit_mode}" == "merge_previous" ]]; then
        success_message="Container committed successfully.\n\nImage: ${DEFAULT_IMAGE}\nOnly the previous container commit and the current changes were merged. Older base-image history was retained.\n\nThe running container still references the old image. Remove it when finished, then prune dangling images to reclaim disk space."
    else
        success_message="Container committed successfully.\n\nImage: ${DEFAULT_IMAGE}\nPrevious image history was preserved."
    fi
    kdialog --msgbox "${success_message}" \
        --title "Container Commit" 2>/dev/null
else
    if [ -n "${kdialog_progress}" ]; then
        close_progress_dialog "${kdialog_progress}"
    fi
    kdialog --detailederror "Failed to save the container image." "${save_output}" \
        --title "Container Commit" 2>/dev/null
    exit 1
fi
