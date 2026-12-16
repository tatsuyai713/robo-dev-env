#!/usr/bin/env bash
# Offline checks. Neither help nor shortcut installation should require Docker.
set -euo pipefail
root=$(cd "$(dirname "$0")/../../dev-env" && pwd)
tmp=$(mktemp -d)
export HOME="$tmp"
trap 'rm -rf -- "$tmp"' EXIT
export ROBOT_DESKTOP_SOURCE="$root/containers/webtop/files"
for file in "$root"/scripts/* "$root"/scripts/pdf/*.py; do
  [[ -f $file ]] || continue
  case "$file" in
    *.py|*/desktop-color-scheme) help=$(python3 -B "$file" --help) ;;
    *) bash -n "$file"; help=$(bash "$file" --help) ;;
  esac
  [[ -n $help ]] || { echo "Missing help: $file"; exit 1; }
done
for cmd in setup gui start status urls doctor stop microduck duck robotd robotd-live s1 s1-sim lwrcl-yocto shell; do
  "$root/scripts/run-dev" "$cmd" --help >/dev/null
done
desktop="$HOME/Desktop"
mkdir "$desktop"
cp "$ROBOT_DESKTOP_SOURCE/robot-microduck.desktop" "$desktop/"
echo custom > "$desktop/robot-isaac.desktop"
cp "$ROBOT_DESKTOP_SOURCE/container-actions/container-stop.desktop" "$desktop/"
echo custom > "$desktop/container-commit.desktop"
for pass in 1 2; do
  "$root/scripts/desktop-shortcuts"
  [[ ! -e "$desktop/robot-microduck.desktop" ]]
  grep -qx custom "$desktop/robot-isaac.desktop"
  grep -qx custom "$desktop/container-commit.desktop"
  [[ ! -e "$desktop/container-stop.desktop" ]]
  for tool in commit flatten stop usb; do
    [[ -x "$desktop/Container Tools/container-$tool.desktop" ]]
  done
  grep -Fxq 'Exec=dolphin /robo-dev-env/workspace' "$desktop/robot-workspace-folder.desktop"
  grep -Fxq 'Exec=dolphin /robo-dev-env/dev-env/artifacts' "$desktop/robot-artifacts.desktop"
  for robot in Microduck 'RoboMaster S1'; do
    entries=("$desktop/$robot/"*.robot)
    [[ ${#entries[@]} == 5 ]]
    for launcher in "${entries[@]}"; do
      [[ -f $launcher && ! -x $launcher ]]
      source_file="$ROBOT_DESKTOP_SOURCE/$(cat "$launcher")"
      grep -Fxq "Name=$(basename "$launcher" .robot)" "$source_file"
    done
  done
done
echo "CLI help and desktop migration OK"
