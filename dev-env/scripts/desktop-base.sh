# Shared by setup-desktop and standalone desktop builds.
local_base=robot-dev-desktop-base:local
published_base=ghcr.io/tatsuyai713/robot-kde-base:1.0.0
base_image=${ROBOT_DESKTOP_BASE_IMAGE:-}
if [[ -n $base_image ]]; then
  docker image inspect "$base_image" >/dev/null 2>&1 || docker pull --platform linux/amd64 "$base_image"
elif docker image inspect "$local_base" >/dev/null 2>&1; then
  base_image=$local_base
elif docker image inspect "$published_base" >/dev/null 2>&1; then
  base_image=$published_base
elif [[ ${1:-} == --cached-only ]]; then
  return 0
elif docker pull --platform linux/amd64 "$published_base"; then
  base_image=$published_base
else
  echo "共通イメージを取得できなかったため、ローカルで構築します。" >&2
  scripts/build-desktop-base </dev/null
  base_image=$local_base
fi
echo "KDE 共通イメージ: $base_image" >&2
[[ $(docker image inspect --format '{{index .Config.Labels "io.robot-dev.desktop.role"}}' "$base_image") == base ]] ||
  { echo "Robot KDE 共通イメージを指定してください: $base_image" >&2; exit 2; }
