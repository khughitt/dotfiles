#!/usr/bin/env zsh
set -e

repo_root=${0:A:h:h}

tasks() {
  [[ "$1 $3" == 'show --json' ]] || return 42
  case $2 in
    with-files)
      print -r -- '{"files":[{"name":"a.md","path":"/records/files/x/a.md"},{"name":"b.md","path":"/records/files/x/b.md"}]}' ;;
    no-files)
      print -r -- '{"files":[]}' ;;
    *)
      print -u2 'task not found'
      return 1 ;;
  esac
}
fzf() {
  print -r -- "$(cat)" >"$picker_input"
  print -r -- b.md
}
glow() { print -r -- "glow $*"; }

picker_input=$(mktemp)
trap 'rm -f "$picker_input"' EXIT

source "$repo_root/shell/functions.d/dev.zsh"

output=$(tdoc with-files)
[[ $(<"$picker_input") == $'a.md\nb.md' ]]
[[ $output == $'opening /records/files/x/b.md..\nglow /records/files/x/b.md' ]]

if tdoc no-files >/dev/null 2>&1; then
  print -u2 'tdoc should fail for a task with no attachments'
  exit 1
fi

if tdoc missing >/dev/null 2>&1; then
  print -u2 'tdoc should fail for an unknown task'
  exit 1
fi

if tdoc >/dev/null 2>&1; then
  print -u2 'tdoc should require a task id'
  exit 1
fi
