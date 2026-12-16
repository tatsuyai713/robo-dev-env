#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
list=host-extensions.txt
id_pattern='^[a-zA-Z0-9][a-zA-Z0-9_-]*\.[a-zA-Z0-9_-]+$'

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
  if ! ids=$(code --list-extensions); then
    echo 'ホストの code --list-extensions に失敗しました。前回の設定を維持します。' >&2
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
  local cli=code server installed id
  local -a args=()
  if [[ -z ${VSCODE_IPC_HOOK_CLI:-} ]] || ! command -v code >/dev/null; then
    for server in "${VSCODE_AGENT_FOLDER:-$HOME/.vscode-server}"/bin/*/bin/code-server; do
      if [[ -x $server && ( $cli == code || $server -nt $cli ) ]]; then cli=$server; fi
    done
    if [[ $cli == code ]]; then echo 'VS Code Server が見つかりません。' >&2; return 0; fi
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
