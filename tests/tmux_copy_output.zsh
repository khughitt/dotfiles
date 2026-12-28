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
  print -r -- 'redraw_prompt() { zle reset-prompt }; zle -N redraw_prompt; bindkey "^T" redraw_prompt'
  print -r -- "grow_prompt() { PROMPT=\$'path\\nmore\\n\$n> '; zle reset-prompt }; zle -N grow_prompt; bindkey '^G' grow_prompt"
  print -r -- "shrink_prompt() { PROMPT=\$'path\\n\$n> '; zle reset-prompt }; zle -N shrink_prompt; bindkey '^B' shrink_prompt"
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
  local -a lines
  while (( tries++ < 100 )); do
    drain
    screen=$(tm capture-pane -p)
    lines=("${(@f)screen}")
    [[ ${lines[-1]} == "$1>"* ]] && return 0
    sleep 0.1
  done
  fail "timed out waiting for prompt $1; screen: ${(qqqq)screen}"
}

open_pane() {
  # A new server cannot start on the socket until the old one has gone.
  local server=$(tm display-message -p '#{pid}' 2>/dev/null)
  tm kill-server 2>/dev/null || true
  while [[ -n $server ]] && kill -0 $server 2>/dev/null; do sleep 0.05; done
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

# Presses Alt-y where there is nothing to copy: the newest buffer and clipboard must survive.
check_refused() {
  local label=$1 expect_msg=${2:-0}
  press
  [[ $(tm show-buffer) == untouched ]] ||
    fail "$label: copied $(tm show-buffer)"
  [[ $seen != *"]52;"* ]] || fail "$label: wrote to the clipboard"
  [[ $(tm display-message -p '#{pane_in_mode}') == 0 ]] || fail "$label: left in copy mode"
  if (( expect_msg )); then
    [[ $seen == *"no finished command output to copy"* ]] ||
      fail "$label: missing refusal message; client saw: ${(qqqq)seen}"
  fi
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
check_refused 'cleared screen' 1

# Partial clear keeping scrollback: must refuse with the message instead of copying older output.
run 'echo old_before_clear_x'
run 'clear -x'
check_refused 'clear -x with earlier output in scrollback' 1

# Extra prompt redraws after clear -x must still refuse (in-place zle reset-prompt, Ctrl-L, PS2).
tm send-keys C-t
sleep 0.2
check_refused 'clear -x then zle reset-prompt' 1
tm send-keys C-l
sleep 0.2
check_refused 'clear -x then Ctrl-L' 1
tm send-keys 'echo x \' Enter
sleep 0.2
check_refused 'clear -x then PS2' 1
tm send-keys C-c
await_prompt $(( ++prompt ))

# A redraw that moves the cursor row is still the same prompt: a taller prompt, a resize.
run 'echo old_before_redraws'
run 'clear -x'
tm send-keys C-g
sleep 0.2
check_refused 'clear -x then a taller prompt' 1
tm send-keys C-b
sleep 0.2
check_refused 'clear -x then a shorter prompt' 1
run "printf '%0300d\\n' 7" # wraps differently at each width, moving every row below it
run 'echo old_before_resize'
run 'clear -x'
for size in 80x12 80x24 50x24 120x24 80x24; do
  tm resize-window -x ${size%x*} -y ${size#*x}
  sleep 0.3
  check_refused "clear -x then resize to $size" 1
done
tm send-keys C-t
sleep 0.2
check_refused 'clear -x, resizes, then zle reset-prompt' 1

# Scrolled-back copy mode after clear -x must still refuse without overwriting buffer or clipboard.
tm copy-mode \; send-keys -X -N 5 scroll-up
check_refused 'scrolled back after clear -x' 1

# Recovery: a normal command after clear -x copies cleanly.
check_copy 'echo after_clear_x' 'after_clear_x'

# Ordinary interactive states without a new command must keep copying the last output (F1).
tm send-keys C-t
sleep 0.2
check_press 'zle reset-prompt redraw' 'after_clear_x'
tm send-keys 'echo hi \' Enter
sleep 0.2
check_press 'PS2 multiline continuation' 'after_clear_x'
tm send-keys C-c
await_prompt $(( ++prompt ))
check_press 'Ctrl-C at prompt' 'after_clear_x'
tm send-keys C-l
sleep 0.2
check_press 'Ctrl-L screen clear at prompt' 'after_clear_x'
tm send-keys Enter
await_prompt $(( ++prompt ))
check_press 'bare Enter at empty prompt' 'after_clear_x'

# So must redraws and resizes that move the prompt, and a command typed before its prompt.
tm send-keys C-g
sleep 0.2
check_press 'taller prompt' 'after_clear_x'
tm send-keys C-b
sleep 0.2
for size in 80x12 80x24 50x24 120x24 80x24; do
  tm resize-window -x ${size%x*} -y ${size#*x}
  sleep 0.3
  check_press "resize to $size" 'after_clear_x'
done
tm send-keys 'sleep 0.5' Enter 'echo typed_ahead' Enter
await_prompt $(( prompt += 2 ))
check_press 'type-ahead' 'typed_ahead'
run 'echo after_clear_x'

# Ctrl-L puts the prompt on the top row, where the redraw after a width change scrolls the
# old prompt into the history instead of erasing it. Clearing the history loses no output
# that is still on screen.
for width in 90 70; do
  run "echo top_row_$width"
  tm send-keys C-l
  sleep 0.2
  tm resize-window -x $width
  sleep 0.3
  check_press "Ctrl-L then resize to $width" "top_row_$width"
  tm send-keys Enter
  await_prompt $(( ++prompt ))
  check_press "Ctrl-L, resize to $width, then bare Enter" "top_row_$width"
done
# A resize while a command runs redraws no prompt: the next prompt is a real one, also
# when the screen has room for it and nothing scrolls. The loop above left 70 columns.
tm send-keys C-l
sleep 0.2
tm send-keys 'sleep 1; echo resized_while_running' Enter
sleep 0.4
tm resize-window -x 60
await_prompt $(( ++prompt ))
check_press 'resize while running' 'resized_while_running'
tm send-keys Enter
await_prompt $(( ++prompt ))
check_press 'resize while running, then bare Enter' 'resized_while_running'
tm resize-window -x 80
sleep 0.3

# Widening rewraps long output into fewer rows, so the next command starts higher up.
run "printf '%02400d\\n' 7"
tm resize-window -x 160
sleep 0.3
check_copy 'echo after_widening' 'after_widening'
tm resize-window -x 80
sleep 0.3
run 'echo kept_on_screen'
tm clear-history
tm send-keys Enter
await_prompt $(( ++prompt ))
check_press 'clear-history then bare Enter' 'kept_on_screen'

# A redraw while several lines are being typed leaves the cursor below the row the next
# command is entered at.
run 'echo prior'
tm send-keys 'echo a' C-v C-j 'echo b' C-v C-j 'echo c'
sleep 0.2
tm send-keys C-l
sleep 0.2
tm send-keys C-u C-u C-u C-u C-u
sleep 0.2
check_copy 'seq 3' $'1\n2\n3'
run 'echo after_clear_x'

# Background command in another pane must not disturb the active pane's prompt counter.
bg_pane=$(tm split-window -d -P -F '#{pane_id}')
sleep 0.5
tm send-keys -t "$bg_pane" 'echo bg_other' Enter
sleep 0.4
check_press 'after background pane command' 'after_clear_x'
tm kill-pane -t "$bg_pane"

# Direct ESC[2J ESC[H (without ESC[3J) with earlier output in scrollback.
run "printf '\\033[2J\\033[H'"
check_refused 'ESC[2J ESC[H with earlier output in scrollback' 1

# Earlier output already scrolled into history (multi-screen) before clear -x.
run 'seq 1 30'
run 'clear -x'
check_refused 'clear -x with multi-screen scrollback' 1

# Screen erased in place after multi-screen output: nothing scrolls into history, so the
# command's own marks are gone and only the older output's remain.
for erase in '\n\033[1J' '\n\033[1J\033[H' '\033[2;1H\033[J'; do
  run 'seq 1 25'
  run "printf '$erase'"
  check_refused "in-place erase $erase" 1
done
check_copy 'echo after_erase' 'after_erase'

# Long wrapped live input scrolling the live prompt into history must still copy (F2).
run 'seq 1 200'
tm send-keys -l "$(printf '%02000d' 0)"
sleep 0.3
check_press 'wrapped live input scrolling live prompt into history' "$(seq 1 200)"
tm send-keys C-c
await_prompt $(( ++prompt ))

# The marks are all that is enabled: kitty's cursor, title and cwd features stay off.
[[ $(tm display-message -p '#{cursor_shape}') == default ]] || fail 'cursor shape changed'
[[ -z $(tm display-message -p '#{pane_path}') ]] || fail 'cwd reporting enabled'

tm send-keys 'echo started; sleep 2' Enter
sleep 0.7
check_refused 'running command' 1
await_prompt $(( ++prompt ))

# Single-line prompt without precmd blank line: normal copy works, true and clear -x refuse.
{
  print -r -- 'setopt no_prompt_cr no_prompt_sp prompt_subst'
  print -r -- 'typeset -i n=0; precmd() { (( ++n )) }'
  print -r -- "PROMPT='\$n> '"
  sed -n '/^_ksi=/,/^unset _ksi$/p' "$repo_root/zshrc"
} >"$home/.zshrc"
open_pane
check_copy 'echo single_ok' 'single_ok'
run true
check_refused 'single-line prompt command without output' 1
run 'echo single_before_clear_x'
run 'clear -x'
check_refused 'single-line prompt clear -x' 1

# How tmux splits a typed-ahead command from its prompt varies, so write the bursts here:
# each argument is read on its own, and the pane has no shell of its own.
bursts() {
  local burst
  for burst in "$@"; do
    print -rn -- ${(g::)burst} >"$pane_tty"
    sleep 0.1
  done
}
A='\e]133;A\a' C='\e]133;C\a' D='\e]133;D;0\a'
tm respawn-pane -k 'exec cat >/dev/null'
sleep 0.3
pane_tty=$(tm display-message -p '#{pane_tty}')
bursts "${A}1> " 'one\n' "${C}out one\n" "${D}${A}2> "
check_press 'separate bursts' 'out one'
bursts "typed\n${C}" "out two\n${D}${A}3> three\n" "${C}out three\n" "${D}${A}4> "
check_press 'typed ahead, entered with its prompt' 'out three'
bursts "\n${C}out four\n${D}${A}5> five\n${C}out five\n${D}${A}6> "
check_press 'typed ahead, all in one burst' 'out five'
bursts "\n${C}out six\n${D}${A}7> clear\n${C}" "\e[H\e[2J${D}${A}8> "
check_refused 'typed-ahead clear' 1
bursts "\n${C}out nine\n${D}"
check_refused 'finished, next prompt not drawn yet' 1

# A shell without prompt marks, such as one opened before they were enabled.
mv "$tmp/unmarked.zshrc" "$home/.zshrc"
open_pane
tm send-keys 'echo one' Enter
await_prompt 2
check_refused 'unmarked shell' 1

print -- 'tmux copy output tests passed'
