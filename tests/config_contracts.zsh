#!/usr/bin/env zsh
set -euo pipefail

repo_root=${0:A:h:h}
source "${0:A:h}/suite/zsh_runner.zsh"

test_tmp_cleanup_is_centralized() {
  local output exit_status

  set +e
  output=$(
    rg -n '^[[:space:]]*trap([[:space:]]|$)' \
      "${repo_root}/tests/suite/zsh_runner.zsh" \
      "${repo_root}/tests/setup_and_health.zsh" \
      "${repo_root}/tests/dropbox_ignore_flux.zsh" \
      "${repo_root}/tests/config_contracts.zsh" \
      "${repo_root}/tests/noctalia_config.zsh" 2>&1
  )
  exit_status=$?
  set -e

  if (( exit_status == 0 )); then
    fail "test harnesses should not install traps:
${output}"
  fi
  (( exit_status == 1 )) || fail "failed to scan test harness traps: ${output}"
}

test_tmp_cleanup_runs_only_at_process_exit() {
  local tmp output exit_status
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home"

  set +e
  output=$(
    env -i PATH=/usr/bin:/bin HOME="${tmp}/home" USER=dotfiles-test \
      zsh -fc '
      set -euo pipefail
      source "$1"

      exercise_cleanup() {
        local tmp="$1"
        register_tmp_cleanup "$tmp"
        [[ -d "$tmp" ]] || {
          print -u2 -- "temporary directory removed during registration"
          exit 91
        }
        print -- registered > "${tmp}/after-register"
        exit 17
      }

      exercise_cleanup "$2"
    ' zsh "${repo_root}/tests/tmp_cleanup.zsh" "$tmp" 2>&1
  )
  exit_status=$?
  set -e

  [[ "$exit_status" -eq 17 ]] || \
    fail "cleanup subprocess should preserve status 17, got ${exit_status}: ${output}"
  [[ ! -e "$tmp" ]] || fail "cleanup subprocess should remove its registered directory"
  [[ "$output" != *"parameter not set"* ]] || \
    fail "cleanup subprocess referenced an expired local variable: ${output}"
  [[ -z "$output" ]] || fail "cleanup subprocess wrote unexpected output: ${output}"
}

test_bash_config_is_native_and_minimal() {
  local tmp
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home"

  if ! env -i \
      HOME="${tmp}/home" \
      HISTFILE="${tmp}/home/.bash_history" \
      PATH=/usr/bin:/bin \
      TERM=xterm-256color \
      bash --noprofile --rcfile "${repo_root}/bashrc" -i -c '
        set -euo pipefail

        [[ "$PATH" == "$HOME/bin:$HOME/.local/bin:$HOME/.cargo/bin:$HOME/go/bin:/usr/bin:/bin" ]]
        [[ "$EDITOR" == nvim ]]
        [[ "$PAGER" == "less -R" ]]
        [[ "$HISTCONTROL" == ignoreboth:erasedups ]]
        [[ "$HISTSIZE" == 10000 ]]
        [[ "$HISTFILESIZE" == 100000 ]]
        [[ "$PROMPT_COMMAND" == __bash_sync_history ]]
        shopt -q histappend
        shopt -q checkwinsize
        [[ "$PS1" == "$1" ]]

        backward=$(bind -q history-search-backward)
        forward=$(bind -q history-search-forward)
        [[ "$backward" == *"$2"* && "$backward" == *"$3"* ]]
        [[ "$forward" == *"$4"* && "$forward" == *"$5"* ]]
      ' bash '\[\e[35m\]bash \[\e[36m\]\w\[\e[33m\]\$\[\e[0m\] ' '\eOA' '\e[A' '\eOB' '\e[B' \
      2>/dev/null; then
    fail "bashrc should configure the native interactive environment"
  fi

  if ! env -i HOME="${tmp}/home" PATH=/usr/bin:/bin \
      bash --noprofile --norc -c '
        source "$1"
        [[ "$PATH" == /usr/bin:/bin ]]
        [[ -z "${EDITOR+x}" ]]
        [[ -z "${PAGER+x}" ]]
      ' bash "${repo_root}/bashrc"; then
    fail "bashrc should leave non-interactive shells unchanged"
  fi

  rm -rf "$tmp"
}

test_zsh_pager_is_ansi_aware() {
  env -i \
    HOME=/tmp \
    HOSTNAME=dotfiles-test \
    PATH=/usr/bin:/bin \
    zsh -f -c 'source "$1"; [[ "$PAGER" == "less -R" ]]' \
    zsh "${repo_root}/zshenv" || fail "zsh should configure an ANSI-aware pager"
}

test_fzf_bindings_need_a_release_with_zsh_integration() {
  local tmp output supported
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/bin"
  cat > "${tmp}/bin/fzf" <<'EOF'
#!/bin/sh
if [ "$1" = --zsh ] && [ "$FZF_SUPPORTED" = true ]; then
  printf '# bindings\nfzf_probe=loaded\nbindkey "^I" fzf-completion\n'
  exit 0
fi
echo "unknown option: $1" >&2
exit 2
EOF
  chmod +x "${tmp}/bin/fzf"
  cat > "${tmp}/probe.zsh" <<'EOF'
source "$FZF_FILE"
print "rc=$? probe=${fzf_probe-none}"
bindkey "^I"
EOF

  # shell/fzf loads its bindings only on a terminal, which script(1) supplies.
  for supported in true false; do
    output=$(env -i HOME="$tmp" PATH="${tmp}/bin:/usr/bin:/bin" TERM=xterm \
      FZF_SUPPORTED="$supported" FZF_FILE="${repo_root}/shell/fzf" \
      script -qec "zsh -fi '${tmp}/probe.zsh'" /dev/null </dev/null)
    [[ "$output" != *"unknown option"* && "$output" == *"rc=0"* ]] || \
      fail "shell/fzf reported an error (fzf --zsh supported: ${supported}): ${output}"
    if [[ "$supported" == true ]]; then
      [[ "$output" == *"probe=loaded"* && "$output" == *"expand-or-complete"* ]] || \
        fail "shell/fzf did not load the bindings and restore Tab: ${output}"
    else
      [[ "$output" == *"probe=none"* ]] || \
        fail "shell/fzf loaded bindings from an fzf without --zsh: ${output}"
    fi
  done
}

test_zoxide_fragment_loads_only_with_zoxide_installed() {
  local tmp output zsh_path
  zsh_path=$(command -v zsh)
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/empty" "${tmp}/bin"
  printf '#!/bin/sh\necho zoxide_probe=loaded\n' > "${tmp}/bin/zoxide"
  chmod +x "${tmp}/bin/zoxide"

  output=$(env -i HOME="$tmp" PATH="${tmp}/empty" "$zsh_path" -fc \
    'source "$1"; print "j=${+aliases[j]} v=${+aliases[v]}"' zsh "${repo_root}/shell/zoxide" 2>&1)
  [[ "$output" == "j=0 v=1" ]] || \
    fail "shell/zoxide without zoxide should define only v, silently: ${output}"

  output=$(env -i HOME="$tmp" PATH="${tmp}/bin:/bin" "$zsh_path" -fc \
    'source "$1"; print "probe=$zoxide_probe j=${+aliases[j]}"' zsh "${repo_root}/shell/zoxide" 2>&1)
  [[ "$output" == "probe=loaded j=1" ]] || fail "shell/zoxide did not load zoxide: ${output}"
}

# zsh reads zshenv on every start, so an isolated root a caller exports (a scratch
# tasks registry under XDG_CONFIG_HOME=$(mktemp -d)) must survive it.
test_zshenv_keeps_inherited_xdg_roots() {
  local output
  output=$(env -i \
    HOME=/tmp \
    HOSTNAME=dotfiles-test \
    PATH=/usr/bin:/bin \
    XDG_CONFIG_HOME=/isolated/config \
    XDG_STATE_HOME=/isolated/state \
    XDG_CACHE_HOME=/isolated/cache \
    zsh -f -c 'source "$1"; print -r -- "$XDG_CONFIG_HOME|$XDG_STATE_HOME|$XDG_CACHE_HOME"' \
    zsh "${repo_root}/zshenv")
  [[ "$output" == "/isolated/config|/isolated/state|/isolated/cache" ]] || \
    fail "zshenv replaced inherited XDG roots: ${output}"
}

test_zshenv_defaults_unset_xdg_roots() {
  local output
  output=$(env -i \
    HOME=/tmp/xdg-home \
    HOSTNAME=dotfiles-test \
    PATH=/usr/bin:/bin \
    zsh -f -c 'source "$1"; print -r -- "$XDG_CONFIG_HOME|$XDG_STATE_HOME|$XDG_CACHE_HOME"' \
    zsh "${repo_root}/zshenv")
  [[ "$output" == "/tmp/xdg-home/.config|/tmp/xdg-home/.local/state|/tmp/xdg-home/.cache" ]] || \
    fail "zshenv did not default unset XDG roots: ${output}"
}

test_familiar_attention_unit_is_supervised_and_started_by_niri() {
  local unit="${repo_root}/systemd/user/familiar-attention.service"
  local niri="${repo_root}/niri/config.kdl"
  [[ -f "$unit" ]] || fail "missing familiar-attention unit"
  python3 - "$unit" <<'PY2'
import configparser, sys
cp = configparser.ConfigParser(strict=True, interpolation=None)
cp.optionxform = str
cp.read(sys.argv[1])
unit, service = dict(cp["Unit"]), dict(cp["Service"])
assert unit["PartOf"] == "graphical-session.target", unit
assert unit["After"] == "graphical-session.target", unit
assert unit["StartLimitIntervalSec"] == "60", unit
assert unit["StartLimitBurst"] == "5", unit
assert service["Type"] == "exec", service
assert service["ExecStart"] == "%E/dotfiles/familiar/bin/familiar-niri watch", service
assert service["Restart"] == "on-failure", service
assert service["RestartSec"] == "2", service
assert "Install" not in cp, "niri starts the unit; it must not be enabled"
PY2
  rg -q -F 'spawn-at-startup "systemctl" "--user" "start" "familiar-attention.service"' "$niri" || \
    fail "niri does not start the supervised familiar-attention unit"
  ! rg -q '^\s*spawn.*familiar-niri' "$niri" || \
    fail "niri still starts an unsupervised familiar-niri watcher"
  rg -q -F 'familiar/integrations/niri-desktop' "$niri" || \
    fail "niri no longer starts the familiar popup renderer"
}

# A worktree or scratch checkout of dotfiles has no sibling prism directory;
# the launcher must reach prism through `~/d`, not through its own location.
test_prism_launcher_survives_relocated_dotfiles_checkout() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/worktrees/dotfiles/bin" "${tmp}/home/d/prism/bin"
  cp -P "${repo_root}/bin/prism" "${tmp}/worktrees/dotfiles/bin/prism"
  print -r -- '#!/usr/bin/env bash
echo "prism ran: $*"' > "${tmp}/home/d/prism/bin/prism"
  chmod +x "${tmp}/home/d/prism/bin/prism"

  output=$(env -i PATH=/usr/bin:/bin HOME="${tmp}/home" USER=dotfiles-test \
    XDG_CONFIG_HOME="${tmp}/config" \
    WORKTREE_SCAN_ROOT="${tmp}/home/d" \
    "${tmp}/worktrees/dotfiles/bin/prism" doctor) || \
    fail "Prism launcher failed from a relocated dotfiles checkout"
  [[ "$output" == "prism ran: doctor" ]] || \
    fail "Prism launcher did not reach ~/d/prism: $output"

  rm -rf "$tmp"
}

test_kitty_os_overrides_are_selected_per_host() {
  # kitty.conf includes ${HOSTNAME}.conf, and that file is where a machine
  # picks its OS override. A symlink chosen by OS inside the shared tree would
  # be flipped by whichever machine ran setup last.
  local host_conf os_includes
  ! rg -q 'os-local\.conf' "${repo_root}/kitty/kitty.conf" || \
    fail "kitty.conf still includes an in-tree OS selection link"
  [[ ! -e "${repo_root}/kitty/os-local.conf" && ! -L "${repo_root}/kitty/os-local.conf" ]] || \
    fail "kitty/os-local.conf is still in the tree"
  rg -q '^include \$\{HOSTNAME\}\.conf$' "${repo_root}/kitty/kitty.conf" || \
    fail "kitty.conf no longer includes the per-host file"
  for host_conf in "${repo_root}"/kitty/*.conf(N); do
    case "${host_conf:t}" in
      kitty.conf|os-*.conf|noctalia-selection-fallback.conf|prism-generated.conf) continue ;;
    esac
    os_includes=$(rg -c '^include os-(linux|macos)\.conf$' "$host_conf" 2>/dev/null || print 0)
    [[ "$os_includes" == 1 ]] || \
      fail "${host_conf:t} must include exactly one of os-linux.conf/os-macos.conf (found ${os_includes})"
  done
  rg -q '^include os-macos\.conf$' "${repo_root}/kitty/Keiths-MacBook-Air.local.conf" || \
    fail "the macOS host does not select os-macos.conf"
  rg -q '^include os-linux\.conf$' "${repo_root}/kitty/titan.conf" || \
    fail "titan does not select os-linux.conf"
}

test_niri_spawns_new_ohai_without_old_spawns() {
  local niri="${repo_root}/niri/config.kdl"
  local tmp output

  ! rg -q 'ohai/shell\.qml' "$niri" || \
    fail "niri/config.kdl still spawns retired ohai/shell.qml"
  ! rg -q 'ohai-mcp' "$niri" || \
    fail "niri/config.kdl still spawns retired bin/ohai-mcp"
  ! rg -q 'ohai/toasts' "$niri" || \
    fail "niri/config.kdl still spawns retired ohai/toasts"
  rg -q -F 'exec qs -d -p \"$ohai/src/shell.qml\"' "$niri" || \
    fail "niri/config.kdl no longer spawns ohai/src/shell.qml"
  rg -q -F 'match namespace="^ohai-toasts$"' "$niri" || \
    fail "niri/config.kdl no longer keeps the ^ohai-toasts$ layer rule"

  if command -v niri >/dev/null 2>&1; then
    tmp=$(make_tmpdir)
    register_tmp_cleanup "$tmp"
    mkdir -p "${tmp}/niri" "${tmp}/home/.local/state/niri"
    cp "$niri" "${tmp}/niri/config.kdl"
    : > "${tmp}/niri/prism.kdl"
    : > "${tmp}/niri/noctalia.kdl"
    : > "${tmp}/home/.local/state/niri/host.kdl"
    output=$(env -i HOME="${tmp}/home" PATH=/usr/bin:/bin \
      niri validate -c "${tmp}/niri/config.kdl" 2>&1) || \
      fail "niri validate failed on tracked niri/config.kdl: ${output}"
  fi
}

test_zshenv_omits_retired_rofi_proj_dir() {
  local zshenv="${repo_root}/zshenv"
  local tmp output

  ! rg -q 'ROFI_PROJ_DIR' "$zshenv" || \
    fail "zshenv still exports retired ROFI_PROJ_DIR"

  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home"
  output=$(env -i HOME="${tmp}/home" USER=dotfiles-test PATH=/usr/bin:/bin \
    DOTFILES="$repo_root" \
    zsh -fc 'source "$1" && [[ -z "${ROFI_PROJ_DIR+x}" ]]' zsh "$zshenv" 2>&1) || \
    fail "sourcing zshenv failed or defined retired ROFI_PROJ_DIR: ${output}"
}

test_niri_config_omits_retired_fcitx_env() {
  local niri="${repo_root}/niri/config.kdl"

  ! rg -qi 'GTK_IM_MODULE|QT_IM_MODULE|XMODIFIERS|fcitx' "$niri" || \
    fail "niri/config.kdl still sets retired fcitx input-method variables"
}

test_niri_prism_include_follows_catchall_background_effect() {
  local niri="${repo_root}/niri/config.kdl"
  local prism_lines prism_line blur_line

  prism_lines=$(rg -n -F 'include "./prism.kdl"' "$niri" | cut -d: -f1)
  [[ "$(printf '%s\n' "$prism_lines" | wc -l)" -eq 1 ]] || \
    fail "expected exactly one include \"./prism.kdl\" in niri/config.kdl"
  prism_line="$prism_lines"

  blur_line=$(rg -n '^\s*blur true\b' "$niri" | tail -n 1 | cut -d: -f1)
  [[ -n "$blur_line" ]] || fail "expected catch-all blur true rule in niri/config.kdl"
  (( prism_line > blur_line )) || \
    fail "include \"./prism.kdl\" (line ${prism_line}) must follow blur true (line ${blur_line}) so Prism's terminal blur false wins"
}

# Sessions started from the desktop never have the idle host; a TTY login handed the
# host does. So only niri's own environment may say so, not a shell or user manager one.
test_tasks_without_quiet_is_set_by_niri_alone() {
  local niri="${repo_root}/niri/config.kdl" output
  output=$(sed -n '/^environment {/,/^}/p' "$niri" | rg '^\s*TASKS_WITHOUT\b') || \
    fail "niri's environment block does not set TASKS_WITHOUT"
  [[ "${output//[[:space:]]/}" == 'TASKS_WITHOUT"quiet"' ]] || \
    fail "niri sets TASKS_WITHOUT to something other than quiet: ${output}"

  output=$(git -C "$repo_root" grep -l 'TASKS_WITHOUT' -- ':!niri/config.kdl' ':!tests' ':!docs' || true)
  [[ -z "$output" ]] || fail "TASKS_WITHOUT is also set outside niri: ${output}"
}

run_suite_cases "${0:A}" "config contract tests" "$@"
