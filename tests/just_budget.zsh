#!/usr/bin/env zsh
# `just build` and its like run under host-budget where the host asks for it; everything
# else reaches just untouched.
set -euo pipefail

repo_root=${0:A:h:h}
source "${0:A:h}/tmp_cleanup.zsh"

tmp=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-just-budget.XXXXXX")
register_tmp_cleanup "$tmp"

for tool in just host-budget; do
  {
    print -r -- '#!/bin/sh'
    print -r -- "printf '%s' $tool"
    print -r -- "printf ' <%s>' \"\$@\""
    print -r -- 'exit "${STUB_STATUS:-0}"'
  } >"$tmp/$tool"
  chmod +x "$tmp/$tool"
done

# run_just SETTINGS... -- ARGS...: call the function in a clean zsh with those settings.
run_just() {
  local -a settings=()
  while [[ $1 != -- ]]; do settings+=("$1"); shift; done
  shift
  env -i PATH="$tmp:/usr/bin:/bin" HOME="$tmp" "${settings[@]}" \
    zsh -f -c 'source "$1"; shift; just "$@"' zsh "$repo_root/shell/functions.d/dev.zsh" "$@"
}

expect() {
  local wanted=$1 got
  shift
  got=$(run_just "$@")
  [[ $got == "$wanted" ]] || { print -u2 -r -- "FAIL: $*: wanted: $wanted; got: $got"; exit 1; }
}

on=HOSTKIT_BUILD_CPUS=16
budget='host-budget <run> <--cpus> <16> <--> <just>'

for recipe in build install check-code; do
  expect "$budget <$recipe>" $on -- $recipe
done
expect "$budget <jobs=4> <build>" $on -- jobs=4 build
expect "$budget <build> <a b> <>" $on -- build 'a b' ''

# Other recipes, and names that only contain a budgeted one.
expect 'just <test>' $on -- test
expect 'just <build-docs>' $on -- build-docs
expect 'just <>' $on -- ''

# A host that asks for nothing, and a count that is already chosen.
expect 'just <build>' -- build
expect 'just <build>' HOSTKIT_BUILD_CPUS= -- build
expect 'just <build>' $on OPS_WORKERS=2 -- build

# just's own completion calls the function on every TAB.
expect 'just <--> <just> <build>' $on JUST_COMPLETE=zsh -- -- just build

# Without the setting there is no function, so `time just` keeps working. An agent shell
# can inherit the function without the setting: that must reach just as well.
source_dev='source "$1"'
kind=$(env -i PATH="$tmp:/usr/bin:/bin" HOME="$tmp" \
  zsh -f -c "$source_dev; whence -w just" zsh "$repo_root/shell/functions.d/dev.zsh")
[[ $kind == 'just: command' ]] || { print -u2 -r -- "FAIL: unset host: $kind"; exit 1; }
got=$(env -i PATH="$tmp:/usr/bin:/bin" HOME="$tmp" $on \
  zsh -f -c "$source_dev; unset HOSTKIT_BUILD_CPUS; just build" zsh "$repo_root/shell/functions.d/dev.zsh")
[[ $got == 'just <build>' ]] || { print -u2 -r -- "FAIL: inherited function: $got"; exit 1; }

# The exit status is the build's own, on both routes.
for recipe in build test; do
  rc=0
  run_just $on STUB_STATUS=7 -- $recipe >/dev/null || rc=$?
  (( rc == 7 )) || { print -u2 "FAIL: $recipe returned $rc, not 7"; exit 1; }
done
