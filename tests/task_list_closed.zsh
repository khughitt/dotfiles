#!/usr/bin/env zsh
set -e

repo_root=${0:A:h:h}

source "$repo_root/shell/aliases.d/dev.zsh"

# Replace t after sourcing so the test never queries the terminal palette.
t() { print -r -- "$*"; }

[[ $(tl) == 'list' ]]
[[ $(tl --sort updated) == 'list --sort updated' ]]
[[ $(tl --status done --sort created) == 'list --status done --sort created' ]]

all='--status idea --status todo --status doing --status blocked --status shelved --status done --status dropped --status moved'
[[ $(tl -c) == "list $all" ]]
[[ $(tl --closed --tag cli) == "list --tag cli $all" ]]

if tl -c --status done >/dev/null 2>&1; then
  print -u2 'tl --closed should reject an explicit --status'
  exit 1
fi
if tl --closed --status=done >/dev/null 2>&1; then
  print -u2 'tl --closed should reject --status=VALUE'
  exit 1
fi
