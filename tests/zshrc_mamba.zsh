#!/usr/bin/env zsh
# Sourcing zshrc again must stay silent: the micromamba hook defines functions, and a
# `mamba` alias left by the first pass would be expanded inside those definitions.
set -euo pipefail

repo_root=${0:A:h:h}

fail() {
  print -u2 -- "FAIL: $*"
  exit 1
}

tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
mkdir -p "$tmp/home/.local/bin"

block=$(sed -n '/^export MAMBA_EXE=/,/^fi$/p' "$repo_root/zshrc")
[[ "$block" == *'shell hook'* ]] || fail "zshrc no longer has the micromamba hook block"
alias_line=$(grep -E "^alias mamba=" "$repo_root/shell/aliases.d/dev.zsh") || \
  fail "dev.zsh no longer defines the mamba alias"

# The real hook writes both definitions into one case statement.
cat > "$tmp/home/.local/bin/micromamba" <<'STUB'
#!/bin/sh
[ "$1 $2" = "shell hook" ] || exit 9
cat <<'HOOK'
case micromamba in
    micromamba)
        micromamba() {
            print -r -- "wrapped $*"
        }
        ;;
    mamba)
        mamba() {
            print -r -- "wrapped $*"
        }
        ;;
esac
HOOK
STUB
chmod +x "$tmp/home/.local/bin/micromamba"

{ print -r -- "$block"; print -r -- "$alias_line"; } > "$tmp/fragment.zsh"
cat > "$tmp/run.zsh" <<'EOS'
setopt aliases
source "$1"
source "$1"
eval 'mamba list'
EOS
output=$(env -i HOME="$tmp/home" PATH=/usr/bin:/bin zsh -f "$tmp/run.zsh" "$tmp/fragment.zsh" 2>&1) || \
  fail "sourcing the micromamba block twice failed: ${output}"
[[ "$output" == "wrapped list" ]] || \
  fail "sourcing the micromamba block twice should print nothing and keep mamba working, got: ${output}"

print -- "zshrc mamba tests passed"
