#!/usr/bin/env bash
# Arrays are consumed by both check commands.
# shellcheck disable=SC2034
# Shared source inventories for the syntax and ShellCheck gates.
bash_files=(
    bashrc
    bash_profile
    setup.sh
    bin/dotfiles-check
    scripts/check-hygiene
    scripts/check-code
    scripts/test-one
    scripts/render-kernel-gate-config
    .githooks/pre-commit
    .githooks/pre-push
    lib/dotfiles-check-data.bash
    bin/dotfiles-health
    bin/dotfiles-layout-check
    bin/dotfiles-secrets-check
    bin/kernel-gate
    bin/install-capture-sudoers
    lib/dotfiles-setup-data.bash
    niri/host_specific.sh
    niri/scripts/monitor-handler.sh
    nvim/tests/noctalia/run.sh
)

zsh_files=(
    zshrc
    zshenv
    shell/aliases
    shell/audio
    shell/functions
    shell/fzf
    shell/history
    shell/macos
    shell/tmux
    shell/ubuntu
    shell/vconsole
    shell/zoxide
)

while IFS= read -r file; do
    zsh_files+=("$file")
done < <(find tests -maxdepth 1 -type f -name '*.zsh' -print | LC_ALL=C sort)

while IFS= read -r file; do
    zsh_files+=("$file")
done < <(find shell -path 'shell/private' -prune -o -path 'shell/local' -prune -o -type f -name '*.zsh' -print | LC_ALL=C sort)
