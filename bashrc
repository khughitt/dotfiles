# shellcheck shell=bash

[[ $- == *i* ]] || return

export PATH="$HOME/bin:$HOME/.local/bin:$HOME/.cargo/bin:$HOME/go/bin:$PATH"
export EDITOR=nvim
export PAGER='less -R'

HISTCONTROL=ignoreboth:erasedups
HISTSIZE=10000
HISTFILESIZE=100000
shopt -s histappend checkwinsize

# Each prompt saves this shell's commands, then reloads the file to pick up those of
# other shells. After a failed save Bash counts the lines as saved, so any later
# reload would drop them: that shell stops sharing and keeps what it has. With no
# history file set, none there yet, or /dev/null as the file, nothing is shared.
__bash_sync_history() {
  [[ -z ${__bash_history_unsaved-} ]] || return 0
  [[ -n ${HISTFILE-} ]] || return 0
  if ! history -a; then
    __bash_history_unsaved=1
    printf 'bash: history not saved; this shell keeps its own and stops sharing\n' >&2 || :
    return
  fi
  [[ -s ${HISTFILE-} ]] || return 0
  history -c
  history -r || printf 'bash: history not reloaded; it is still in %s\n' "$HISTFILE" >&2 || :
}
PROMPT_COMMAND=__bash_sync_history

# A failing command under `set -e` ends this shell; say so instead of leaving
# the caller's prompt to look like this one.
__bash_exit_notice() {
  local status=$?
  if ((status)); then
    printf 'bash: this shell ended with status %d\n' "$status" >&2 || :
  fi
}
trap __bash_exit_notice EXIT

bind '"\e[A": history-search-backward'
bind '"\eOA": history-search-backward'
bind '"\e[B": history-search-forward'
bind '"\eOB": history-search-forward'

# ctrl-g -> edit command
bind '"\C-g": edit-and-execute-command'

[[ -t 0 ]] && stty -ixon

PS1='\[\e[35m\]bash \[\e[36m\]\w\[\e[33m\]\$\[\e[0m\] '
