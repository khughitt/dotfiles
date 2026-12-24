#!/usr/bin/env zsh
# Shared Zsh test-suite environment isolation, temporary directory helpers, and
# source-order test_* dispatch with live symbol-table and duplicate checks.

unset WORKTREE_SCAN_ROOT
for _git_var in "${(@k)parameters[(I)GIT_*]}"; do
  unset "$_git_var"
done
unset _git_var

source "${${(%):-%x}:A:h:h}/tmp_cleanup.zsh"

fail() {
  print -u2 -- "FAIL: $*"
  exit 1
}

make_tmpdir() {
  mktemp -d "${TMPDIR:-/tmp}/dotfiles-setup.XXXXXX"
}

collect_default_test_cases() {
  local script_path="$1" line fn_name
  local -a ordered missing duplicates
  local -A seen live dup_seen
  for fn_name in "${(@ok)functions[(I)test_*]}"; do
    live[$fn_name]=1
  done
  while IFS= read -r line; do
    if [[ "$line" =~ '^(function[[:space:]]+)?(test_[A-Za-z0-9_]+)[[:space:]]*(\(\))?[[:space:]]*[{]' ]]; then
      fn_name="${match[2]}"
      if (( ${+live[$fn_name]} )); then
        if (( ${+seen[$fn_name]} )); then
          if (( ! ${+dup_seen[$fn_name]} )); then
            duplicates+=("$fn_name")
            dup_seen[$fn_name]=1
          fi
        else
          ordered+=("$fn_name")
          seen[$fn_name]=1
        fi
      fi
    fi
  done < "$script_path"
  (( ${#duplicates} == 0 )) || \
    fail "duplicate test_* function definitions in ${script_path}: ${(j:, :)duplicates}"
  for fn_name in "${(@ok)live}"; do
    (( ${+seen[$fn_name]} )) || missing+=("$fn_name")
  done
  (( ${#missing} == 0 )) || \
    fail "defined test_* functions missing from default dispatch in ${script_path}: ${(j:, :)missing}"
  (( ${#ordered} > 0 )) || fail "no test_* functions found in ${script_path}"
  reply=("${ordered[@]}")
}

# Keep the default integration set; explicit names exercise one receiver without
# unrelated shell/desktop prerequisites. Arguments name functions, never shell text.
run_suite_cases() {
  local script_path="$1" suite_label="$2" test_case
  shift 2
  if (( $# )); then
    for test_case in "$@"; do
      [[ "$test_case" == test_* ]] && (( ${+functions[$test_case]} )) || \
        fail "unknown test case: $test_case"
      "$test_case"
    done
    print -- "${suite_label} passed ($# selected cases)"
    return 0
  fi

  local -a reply default_cases
  collect_default_test_cases "$script_path"
  default_cases=("${reply[@]}")
  for test_case in "${default_cases[@]}"; do
    "$test_case"
  done
  print -- "${suite_label} passed (${#default_cases} cases)"
}
