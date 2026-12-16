#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
list=host-extensions.txt
id_pattern='^[a-zA-Z0-9][a-zA-Z0-9_-]*\.[a-zA-Z0-9_-]+$'

find_server() {
  local root=${VSCODE_AGENT_FOLDER:-$HOME/.vscode-server} server latest=
  for server in "$root"/bin/*/bin/code-server "$root"/cli/servers/Stable-*/server/bin/code-server; do
    if [[ -x $server && ( -z $latest || $server -nt $latest ) ]]; then latest=$server; fi
  done
  [[ -n $latest ]] || return 1
  printf '%s\n' "$latest"
}

host_extensions() {
  local cli ids profile
  if command -v code >/dev/null && ids=$(code --list-extensions); then
    printf '%s\n' "$ids"
    return 0
  fi
  if cli=$(find_server) && ids=$("$cli" --list-extensions); then
    echo 'VS Code Server から拡張機能を取得しました。' >&2
    printf '%s\n' "$ids"
    return 0
  fi
  # Plain WSL shells may omit both the remote CLI and the Windows PATH.
  [[ -n ${WSL_DISTRO_NAME:-} || -n ${WSL_INTEROP:-} ]] || return 1
  local -a candidates=()
  if [[ -x /mnt/c/Windows/System32/cmd.exe ]] && command -v wslpath >/dev/null &&
     profile=$(cd /mnt/c && /mnt/c/Windows/System32/cmd.exe /d /c 'echo %LOCALAPPDATA%') &&
     profile=$(wslpath -u "${profile%$'\r'}"); then
    candidates+=("$profile/Programs/Microsoft VS Code/bin/code")
  fi
  candidates+=("/mnt/c/Program Files/Microsoft VS Code/bin/code")
  for cli in "${candidates[@]}"; do
    if [[ -x $cli ]] && ids=$("$cli" --list-extensions); then
      echo 'Windows の VS Code ランチャーから拡張機能を取得しました。' >&2
      printf '%s\n' "$ids"
      return 0
    fi
  done
  return 1
}

configure() {
  [[ -t 0 ]] || return 0
  local answer ids
  while true; do
    read -r -p 'ホストの VS Code 拡張機能を Dev Container 接続時に自動導入しますか？ [y/N] ' answer || return 0
    case ${answer,,} in
      y|yes) break ;;
      n|no|'') rm -f "$list"; return 0 ;;
    esac
  done
  if ! ids=$(host_extensions); then
    echo '拡張機能を取得できません。前回の設定を維持して GUI を起動します。VS Code でフォルダーを開き、統合ターミナルから再実行できます。' >&2
    return 0
  fi
  umask 077
  tmp=$(mktemp "$list.XXXXXX")
  trap 'rm -f "$tmp"' EXIT
  while IFS= read -r id; do
    id=${id%$'\r'}
    if [[ $id =~ $id_pattern ]]; then echo "${id,,}"; fi
  done <<< "$ids" | sort -u > "$tmp"
  mv "$tmp" "$list"
  echo "拡張機能 $(wc -l < "$list") 件を登録しました。次回の Dev Container 接続時に反映します。"
}

install_missing() {
  [[ -s $list ]] || return 0
  # A lifecycle command may run before the integrated terminal's code CLI is ready.
  local cli=code installed id
  local -a args=()
  if [[ -z ${VSCODE_IPC_HOOK_CLI:-} ]] || ! command -v code >/dev/null; then
    cli=$(find_server) || { echo 'VS Code Server が見つかりません。' >&2; return 0; }
  fi
  if ! installed=$("$cli" --list-extensions); then
    echo 'コンテナの拡張機能を確認できませんでした。' >&2
    return 0
  fi
  while IFS= read -r id; do
    [[ $id =~ $id_pattern ]] || continue
    case ${id,,} in ms-vscode-remote.*|ms-vscode.remote-explorer) continue ;; esac
    if ! grep -Fqix -- "$id" <<< "$installed"; then args+=(--install-extension "$id"); fi
  done < "$list"
  if (( ${#args[@]} )); then
    "$cli" "${args[@]}" || echo '導入できなかった拡張機能があります。次回接続時に再試行します。' >&2
  fi
}

case ${1:-} in
  configure) configure ;;
  install) install_missing ;;
  *) exit 2 ;;
esac
