#!/usr/bin/env zsh
# Drives the real tmux.conf on a private tmux server, with the prompt-mark block from
# zshrc under a prompt drawn the way Pure draws it, and checks what Alt-y copies.
set -euo pipefail

repo_root=${0:A:h:h}
source "${0:A:h}/tmp_cleanup.zsh"

fail() {
  print -u2 -- "FAIL: $*"
  exit 1
}

if (( ! $+commands[tmux] )) ||
  [[ ! -r /usr/lib/kitty/shell-integration/zsh/kitty-integration ]]; then
  print -- 'SKIP tmux copy output: tmux or kitty shell integration is not installed'
  exit 0
fi

tmp=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-tmux-copy.XXXXXX")
register_tmp_cleanup "$tmp"
home="$tmp/home"

# tmux.conf ends by running the plugin manager; stub it, so no plugin code runs.
mkdir -p "$home/.tmux/plugins/tpm" "$tmp/sockets"
print -- '#!/bin/sh' >"$home/.tmux/plugins/tpm/tpm"
chmod +x "$home/.tmux/plugins/tpm/tpm"

# Like Pure: no PROMPT_CR, a blank line from precmd, and a two-line prompt. The
# prompt numbers itself, so a test can wait for the one that follows a command.
{
  print -r -- 'setopt no_prompt_cr no_prompt_sp prompt_subst extended_glob auto_cd'
  print -r -- 'typeset -i n=0; precmd() { print; (( ++n )) }'
  print -r -- "PROMPT=\$'path\\n\$n> '"
} >"$home/.zshrc"
cp "$home/.zshrc" "$tmp/unmarked.zshrc"
{
  print -r -- 'setopt > ~/options.before'
  sed -n '/^_ksi=/,/^unset _ksi$/p' "$repo_root/zshrc"
  print -r -- 'setopt > ~/options.after'
} >>"$home/.zshrc"

tmux_env=(env -i PATH="$PATH" HOME="$home" SHELL="${commands[zsh]}" LANG=C.UTF-8
  TERM=xterm-256color TMUX_TMPDIR="$tmp/sockets")
tm() { "${tmux_env[@]}" tmux -f "$repo_root/tmux.conf" "$@"; }

zmodload zsh/zpty
trap 'tm kill-server 2>/dev/null || true; zpty -d client 2>/dev/null || true' EXIT

# Keeps the attached client's pty drained; its output accumulates in $seen.
drain() {
  local chunk
  while zpty -r -t client chunk 2>/dev/null; do seen+=$chunk; done
}

# Waits up to ~10 s for the numbered prompt to be the last line on screen.
await_prompt() {
  local -i tries=0
  local screen
  while (( tries++ < 100 )); do
    drain
    screen=$(tm capture-pane -p)
    [[ ${${(f)screen}[-1]} == "$1>"* ]] && return 0
    sleep 0.1
  done
  fail "timed out waiting for prompt $1; screen: ${(qqqq)screen}"
}

open_pane() {
  tm kill-server 2>/dev/null || true
  zpty -d client 2>/dev/null || true
  seen=''
  tm new-session -d -s test -x 80 -y 24
  zpty -b client "${(@q)tmux_env}" tmux attach-session -t test
  local -i tries=0
  until client=$(tm list-clients -F '#{client_name}') && [[ -n $client ]]; do
    (( tries++ < 100 )) || fail 'no client attached'
    sleep 0.1
  done
  prompt=1
  await_prompt 1
}

press() {
  seen=''
  tm set-buffer untouched
  tm send-keys -K -c "$client" M-y
  sleep 0.5
  drain
}

run() {
  tm send-keys "$1" Enter
  await_prompt $(( ++prompt ))
}

# Presses Alt-y and checks the paste buffer and the OSC 52 sequence the client's
# terminal received.
check_press() {
  local label=$1 want=$2 got encoded
  press
  got=$(tm show-buffer; print x)
  [[ ${got%x} == "$want" ]] ||
    fail "$label: copied ${(qqqq)got%x}, expected ${(qqqq)want}"
  encoded=$(print -rn -- "$want" | base64 -w0)
  [[ $seen == *"]52;"*";$encoded"* ]] || fail "$label: did not reach the clipboard"
}

check_copy() {
  run "$1"
  check_press "$1" "$2"
}

# Presses Alt-y where there is nothing to copy: the newest buffer must survive.
check_refused() {
  press
  [[ $(tm show-buffer) == untouched ]] ||
    fail "$1: copied $(tm show-buffer)"
  [[ $(tm display-message -p '#{pane_in_mode}') == 0 ]] || fail "$1: left in copy mode"
}

open_pane
check_refused 'fresh shell'

# Kitty's integration sets its own options; none of them may reach the user's shell.
option_changes=$(diff "$home/options.before" "$home/options.after") ||
  fail "the prompt-mark block changed shell options: $option_changes"

check_copy 'echo one' 'one'
check_copy "printf 'a\\n\\nb  b\\n'" $'a\n\nb  b'
check_copy "printf 'no newline'" 'no newline'
check_copy 'seq 1 200' "$(seq 1 200)"
check_copy "printf '%0250d\\n' 7" "$(printf '%0250d' 7)"

# Already in copy mode: scrolled back past the last output, then entered mid-command.
run 'echo last'
tm copy-mode \; send-keys -X -N 30 scroll-up
check_press 'scrolled back' 'last'
tm send-keys 'echo A1; sleep 1; echo A2' Enter
sleep 0.5
tm copy-mode
sleep 1.5
check_press 'copy mode entered mid-command' $'A1\nA2'
(( ++prompt ))

run true
check_refused 'command without output'
run clear
check_refused 'cleared screen'

# The marks are all that is enabled: kitty's cursor, title and cwd features stay off.
[[ $(tm display-message -p '#{cursor_shape}') == default ]] || fail 'cursor shape changed'
[[ -z $(tm display-message -p '#{pane_path}') ]] || fail 'cwd reporting enabled'

tm send-keys 'echo started; sleep 2' Enter
sleep 0.7
check_refused 'running command'
await_prompt $(( ++prompt ))

# A shell without prompt marks, such as one opened before they were enabled.
mv "$tmp/unmarked.zshrc" "$home/.zshrc"
open_pane
tm send-keys 'echo one' Enter
await_prompt 2
check_refused 'unmarked shell'

print -- 'tmux copy output tests passed'
