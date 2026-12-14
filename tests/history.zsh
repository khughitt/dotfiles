#!/usr/bin/env zsh
set -euo pipefail

repo_root=${0:A:h:h}
source "${0:A:h}/tmp_cleanup.zsh"

fail() {
  print -u2 -- "FAIL: $*"
  exit 1
}

tmp=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-history.XXXXXX")
register_tmp_cleanup "$tmp"
export HOME="$tmp"

source "${repo_root}/shell/history"

[[ ! -o hist_ignore_space ]] || fail 'HIST_IGNORE_SPACE should be disabled'

set +e
zshaddhistory $'echo visible\n'
normal_status=$?
set -e
(( normal_status == 0 )) || fail 'history hook should let zsh save the entry itself'

[[ -f "${HOME}/.zsh_history_ext" ]] || fail 'normal command should create extended history'
rg -q '^echo visible\|' "${HOME}/.zsh_history_ext" || \
  fail 'normal command missing from extended history'
[[ "$(stat -c '%a' "${HOME}/.zsh_history_ext")" == 600 ]] || \
  fail 'new extended history should use mode 600'

zshaddhistory $'   echo  spaced\n'
rg -q '^echo  spaced\|' "${HOME}/.zsh_history_ext" || \
  fail 'extended history should trim only leading whitespace'

# Two interactive shells share one history file. While shell A runs a command, shell B
# records others; A's next command must land above B's lines, not beneath them. The
# sleeps keep the shells' timestamps a second apart: zsh matches its place in a shared
# file by timestamp, and lines from one second make it re-read the whole file.
shared="${tmp}/shared"
mkdir -p "$shared"
shell_env=(env -i "PATH=${PATH}" "HOME=${shared}" "HISTFILE=${shared}/.zsh_history")

{
  print -r -- "source ${(q)repo_root}/shell/history"
  print -r -- 'sleep 1'
  for i in {1..18}; do print -r -- "echo other${i}"; done
} > "${shared}/other.zsh"

{
  print -r -- "source ${(q)repo_root}/shell/history"
  print -r -- 'echo before'
  print -r -- 'sleep 1'
  print -r -- "${(j: :)${(@q)shell_env}} zsh -fi < ${(q)shared}/other.zsh >/dev/null 2>&1"
  print -r -- '   echo  target'
  print -r -- "fc -ln 1 > ${(q)shared}/listing"
} > "${shared}/main.zsh"

"${shell_env[@]}" zsh -fi < "${shared}/main.zsh" >/dev/null 2>&1

listing=("${(@f)$(<"${shared}/listing")}")
other_at=${listing[(I)echo other18]}
target_at=${listing[(I)echo target]}
(( other_at > 0 )) || fail "shared history did not import the other shell: ${(j:, :)listing}"
(( target_at > other_at )) || \
  fail "own command buried beneath the other shell's: ${(j:, :)listing}"

print -- 'history tests passed'
