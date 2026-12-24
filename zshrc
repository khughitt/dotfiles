#
# Z shell settings
#
# start profiling zshrc
# zmodload zsh/zprof

#
# Bootstrap
#

ZINIT_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}/zinit/zinit.git"
if [[ ! -r "${ZINIT_HOME}/zinit.zsh" ]]; then
    print -u2 "zinit is not installed at ${ZINIT_HOME}; run setup.sh"
    return 1
fi
source "${ZINIT_HOME}/zinit.zsh"

if [[ -r "${HOME}/.zsh_local_early" ]]; then
   source "${HOME}/.zsh_local_early"
fi

source "${HOME}/.shell/tmux"

#
# History
#

source "${DOTFILES}/shell/history"

#
# Shell behavior
#

unsetopt correct_all          # disable auto correction
setopt extended_glob          # extended globstring support
setopt interactivecomments    # recognize comments

[ -x /usr/bin/lesspipe ] && eval "$(SHELL=/bin/sh lesspipe)"

# less page colors to use for man pages
export LESS_TERMCAP_mb=$'\E[01;31m'
export LESS_TERMCAP_md=$'\E[01;34m'
export LESS_TERMCAP_me=$'\E[0m'
export LESS_TERMCAP_se=$'\E[0m'
export LESS_TERMCAP_so=$'\E[35m'
export LESS_TERMCAP_ue=$'\E[0m'
export LESS_TERMCAP_us=$'\E[01;32m'

[[ -t 0 ]] && stty -ixon

#
# Zinit plugins
#

zinit ice wait lucid
zinit light lukechilds/zsh-nvm

zinit snippet OMZ::lib/completion.zsh
zinit snippet OMZ::lib/directories.zsh
zinit snippet OMZ::lib/git.zsh
zinit snippet OMZ::plugins/git/git.plugin.zsh
zinit snippet OMZ::plugins/pip

[[ "$OSTYPE" != darwin* ]] && zinit snippet OMZ::plugins/systemd/systemd.plugin.zsh

zinit snippet OMZ::lib/key-bindings.zsh

#
# Keybindings
#
#
bindkey '^G' edit-command-line
bindkey '^[[1;3D' backward-word  # Alt-Left
bindkey '^[[1;3C' forward-word   # Alt-Right

zinit ice pick"async.zsh" src"pure.zsh"
zinit light sindresorhus/pure

# Inside tmux, mark prompts and command output the way kitty does outside it; tmux's
# Alt-y binding (tmux.conf) copies by these marks. Must come after the prompt is set up.
_ksi=${KITTY_INSTALLATION_DIR:-/usr/lib/kitty}/shell-integration/zsh/kitty-integration
if [[ -n $TMUX && -r $_ksi ]]; then
    # Read, then unset, by the integration at the first prompt: not just while sourcing.
    KITTY_SHELL_INTEGRATION="no-cursor no-title no-cwd no-sudo"
    # A function, not a script: sourced, its `emulate -L` would reset this shell's options.
    autoload -Uz -- $_ksi
    kitty-integration
    unfunction kitty-integration
fi
unset _ksi

zinit light "djui/alias-tips"
zinit light "mdumitru/fancy-ctrl-z"

zinit ice blockf
zinit light zsh-users/zsh-completions

fpath=("${XDG_DATA_HOME:-${HOME}/.local/share}/zsh/site-functions" $fpath)

autoload -Uz compinit && compinit
zinit cdreplay -q

# zinit wait lucid for \
#     Aloxaf/fzf-tab
#     zsh-users/zsh-autosuggestions

compdef _gnu_generic snakemake
compdef _icat icat  # defined with icat in shell/functions.d/media.zsh
compdef _glow_markdown glow  # defined in shell/functions.d/media.zsh; wraps glow's _glow

# tasks: dynamic completion for subcommands, flags, and task ids. The stub calls the
# binary back on each TAB, so it must come after compinit, and it is regenerated at every
# shell start -- re-source it (or open a new shell) after upgrading tasks.
command -v tasks &>/dev/null && source <(TASKS_COMPLETE=zsh tasks)

if [[ -r "${DOTFILES}/shell/local/${HOST}.zsh" ]]; then
    source "${DOTFILES}/shell/local/${HOST}.zsh"
fi

zinit wait lucid for \
    atload"fast-theme q-jmnemonic &>/dev/null" \
    zdharma-continuum/fast-syntax-highlighting

[[ -f /usr/bin/aws_zsh_completer.sh ]] && sched +0 source /usr/bin/aws_zsh_completer.sh

#
# Environment managers
#

export MAMBA_EXE="$HOME/.local/bin/micromamba"
export MAMBA_ROOT_PREFIX="$HOME/micromamba"

if [[ -x "$MAMBA_EXE" ]]; then
    # dev.zsh aliases mamba; when this file is sourced again, that alias would be
    # expanded inside the hook's own `mamba()` definition.
    unalias mamba 2>/dev/null
    __mamba_setup="$("$MAMBA_EXE" shell hook --shell zsh --root-prefix "$MAMBA_ROOT_PREFIX")" || return 1
    eval "$__mamba_setup"
    unset __mamba_setup
fi

#
# Dotfile fragments
#

shell_fragments=(aliases audio functions fzf macos ubuntu vconsole zoxide)
for file in "${shell_fragments[@]}"; do
    [[ -r "${HOME}/.shell/${file}" ]] && source "${HOME}/.shell/${file}"
done
unset file shell_fragments

# Setup links Wali's helpers from its registered checkout.
_wali_shell="${XDG_CONFIG_HOME:-$HOME/.config}/dotfiles/wali.zsh"
[[ -r "$_wali_shell" ]] && source "$_wali_shell"
unset _wali_shell

if [[ -d "${HOME}/.shell/private" ]]; then
    for file in "${HOME}/.shell/private"/*; do
        [[ -r "$file" ]] && source "$file"
    done
    unset file
fi

if [[ -r "${HOME}/.zsh_local_late" ]]; then
   source "${HOME}/.zsh_local_late"
fi

#
# Greeting
#

# if [[ -t 1 && "$vconsole" = false ]] && (( $+commands[figlet] )) && (( $+commands[lolcat] )); then
#     hostname | cut -d'.' -f1 | figlet | lolcat -S 33
# fi

# stop profiling zshrc
# zprof

# vi:filetype=zsh


# Added by Antigravity CLI installer
export PATH="/home/keith/.local/bin:$PATH"
