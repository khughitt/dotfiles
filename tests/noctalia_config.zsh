#!/usr/bin/env zsh
set -euo pipefail

repo_root=${0:A:h:h}
source "${0:A:h}/suite/zsh_runner.zsh"

# The Noctalia CLI migrates the settings.toml under XDG_STATE_HOME as a side
# effect, so every run outside a fixture gets a session tree of its own.
noctalia_in() {
  local root=$1
  shift
  mkdir -p "${root}/home" "${root}/config" "${root}/cache" "${root}/state"
  env -i PATH=/usr/bin:/bin HOME="${root}/home" USER=dotfiles-test \
    XDG_CONFIG_HOME="${root}/config" \
    XDG_CACHE_HOME="${root}/cache" XDG_STATE_HOME="${root}/state" \
    noctalia "$@"
}

test_glow_theme_renders_color() {
  local tmp theme output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  theme="${tmp}/glow.json"

  noctalia_in "${tmp}/session" theme \
    --theme-json "${repo_root}/noctalia/palettes/Glow.json" --dark \
    -r "${repo_root}/noctalia/templates/glow.json:${theme}" >/dev/null 2>&1 || \
    fail "Noctalia should render the Glow stylesheet"
  output=$(print -- '# Heading' | env -i PATH=/usr/bin:/bin HOME="${tmp}/home" \
    USER=dotfiles-test TERM=xterm-256color CLICOLOR_FORCE=1 \
    glow --config /dev/null --style "$theme" - 2>&1) || \
    fail "Glow should load the Noctalia stylesheet: ${output}"
  [[ "$output" == *$'\e['* ]] || fail "Noctalia stylesheet should render ANSI color"

  rm -rf "$tmp"
}

test_noctalia_lsd_theme_is_consumed() {
  local tmp output
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/config/lsd"

  noctalia_in "${tmp}/session" theme \
    --theme-json "${repo_root}/noctalia/palettes/Glow.json" --dark \
    -r "${repo_root}/noctalia/templates/lsd.yaml:${tmp}/config/lsd/colors.yaml" \
    >/dev/null 2>&1 || fail "Noctalia should render the LSD theme"

  output=$(env -i PATH=/usr/bin:/bin HOME="${tmp}/home" USER=dotfiles-test \
    XDG_CONFIG_HOME="${tmp}/config" LS_COLORS= TERM=xterm-256color \
    lsd --config-file "${repo_root}/lsd/config.yaml" --color always --long \
    "${tmp}/config/lsd/colors.yaml" 2>&1) || \
    fail "LSD should load the rendered Noctalia theme: ${output}"
  [[ "$output" != *Warning* ]] || fail "LSD emitted a theme warning: ${output}"
  [[ "$output" == *$'\e[38;2;21;230;207m'* ]] || \
    fail "LSD did not use the rendered primary color"

  rm -rf "$tmp"
}

test_noctalia_theme_tests_leave_the_live_state_alone() {
  local tmp live settings before
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  live="${tmp}/live"
  settings="${live}/state/noctalia/settings.toml"
  mkdir -p "${live}/home" "${live}/config" "${live}/cache" "${settings:h}"
  # an older schema than the installed CLI writes: any run against this
  # state migrates it, as one did to the live shell's state on 2026-10-28
  print -r -- 'config_version = 12' > "$settings"
  before=$(sha256sum < "$settings")

  # the subshell sees the sentinel tree as the live session would; reset the
  # inherited cleanup list so its EXIT trap removes only what it registers
  (
    _tmp_cleanup_paths=()
    export HOME="${live}/home" XDG_CONFIG_HOME="${live}/config" \
      XDG_CACHE_HOME="${live}/cache" XDG_STATE_HOME="${live}/state"
    test_glow_theme_renders_color
    test_noctalia_lsd_theme_is_consumed
  )

  [[ "$(sha256sum < "$settings")" == "$before" ]] || \
    fail "a Noctalia theme test rewrote the session's settings.toml: $(<"$settings")"
}

test_noctalia_v5_config_contract() {
  local tmp output templates
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  mkdir -p "${tmp}/home" "${tmp}/config/noctalia" \
    "${tmp}/cache" "${tmp}/state"
  ln -s "${repo_root}/noctalia/config.toml" \
    "${tmp}/config/noctalia/config.toml"
  ln -s "${repo_root}/noctalia/templates.toml" \
    "${tmp}/config/noctalia/templates.toml"
  ln -s "${repo_root}/noctalia/templates" \
    "${tmp}/config/noctalia/templates"

  output=$(env -i PATH=/usr/bin:/bin HOME="${tmp}/home" USER=dotfiles-test \
    XDG_CONFIG_HOME="${tmp}/config" \
    XDG_CACHE_HOME="${tmp}/cache" XDG_STATE_HOME="${tmp}/state" \
    noctalia config validate "${tmp}/config/noctalia" 2>&1) || \
    fail "tracked Noctalia v5 config should validate: ${output}"
  [[ "$output" != *WARN* && "$output" != *ERROR* ]] || \
    fail "tracked Noctalia config emitted a warning or error: ${output}"

  templates=$(env -i PATH=/usr/bin:/bin HOME="${tmp}/home" USER=dotfiles-test \
    XDG_CONFIG_HOME="${tmp}/config" \
    XDG_CACHE_HOME="${tmp}/cache" \
    XDG_STATE_HOME="${tmp}/state" \
    noctalia theme --list-templates 2>/dev/null) || \
    fail "Noctalia should list the tracked template registry"
  for id in glow nvim claude codex lsd fzf fastfetch prism; do
    print -r -- "$templates" | \
      rg -q "^[[:space:]]+${id}[[:space:]]+user([[:space:]]|$)" || \
      fail "missing user template: ${id}"
  done
  for retired in ohai ohai_toasts; do
    ! print -r -- "$templates" | \
      rg -q "^[[:space:]]+${retired}[[:space:]]+user([[:space:]]|$)" || \
      fail "retired ${retired} user template must not be registered"
  done

  python3 - "${repo_root}/noctalia/config.toml" \
    "${repo_root}/noctalia/templates.toml" <<'PY'
import sys, tomllib

config = tomllib.load(open(sys.argv[1], "rb"))
templates = tomllib.load(open(sys.argv[2], "rb"))["theme"]["templates"]
assert config["accessibility"]["ui_scale"] == 1.05
assert "ui_scale" not in config["shell"]
assert config["theme"] == {
    "mode": "dark", "source": "wallpaper", "wallpaper_scheme": "m3-tonal-spot"
}
assert config["wallpaper"]["automation"] == {"enabled": False}
assert config["hooks"]["wallpaper_changed"] == [
    '~/bin/prism context wallpaper "$NOCTALIA_WALLPAPER_PATH"',
    "~/bin/walictl observe",
]
assert config["bar"]["default"]["start"] == ["khughitt/familiar:workspaces", "cpu", "ram"]
assert config["bar"]["default"]["center"] == ["active_window"]
assert config["bar"]["default"]["end"] == [
    "tray", "battery", "notifications", "output_volume",
    "khughitt/prism:widget", "khughitt/wali-panel:widget", "clock",
]
assert "plugins" not in config
assert config["widget"]["tray"] == {"colorize_icons": True}
assert not any(name.startswith("khughitt/") for name in config.get("widget", {}))
assert templates["builtin_ids"] == [
    "gtk3", "gtk4", "qt", "niri", "ghostty", "kitty", "btop"
]
assert templates["community_ids"] == ["zathura", "bat", "yazi"]
assert set(templates["user"]) == {
    "glow", "nvim", "claude", "codex", "lsd", "fzf", "fastfetch", "prism"
}, f"unexpected Noctalia user templates: {sorted(templates['user'])}"
assert "ohai" not in templates["user"]
assert "ohai_toasts" not in templates["user"]
assert templates["user"]["lsd"] == {
    "input_path": "$XDG_CONFIG_HOME/noctalia/templates/lsd.yaml",
    "output_path": "$XDG_CONFIG_HOME/lsd/colors.yaml",
}
assert templates["user"]["fzf"] == {
    "input_path": "$XDG_CONFIG_HOME/noctalia/templates/fzf.conf",
    "output_path": "$XDG_CACHE_HOME/noctalia/fzf.conf",
}
assert templates["user"]["fastfetch"] == {
    "input_path": "$XDG_CONFIG_HOME/noctalia/templates/fastfetch.jsonc",
    "output_path": "$XDG_CONFIG_HOME/fastfetch/config.jsonc",
}
PY
}

test_noctalia_template_hook_markers_are_reproducible() {
  [[ -f "${repo_root}/gtk-3.0/gtk.css" ]] || \
    fail "GTK 3 import stub must exist for clean setup"
  ! git -C "$repo_root" check-ignore -q --no-index gtk-3.0/gtk.css || \
    fail "GTK 3 import stub must not be ignored"
  rg -q -F '@import url("noctalia.css");' \
    "${repo_root}/gtk-3.0/gtk.css" || fail "missing GTK 3 Noctalia import"
}

test_compositors_use_noctalia_v5() {
  local niri="${repo_root}/niri/config.kdl"
  rg -q -F 'spawn-at-startup "noctalia"' "$niri" || fail "Niri does not start v5"
  rg -q -F 'spawn "noctalia" "msg" "panel-toggle" "launcher"' "$niri" || \
    fail "Niri launcher bind is not v5"
  rg -q -F 'match app-id="dev.noctalia.Noctalia"' "$niri" || \
    fail "Niri settings window is not floating"
  ! rg -q 'noctalia-shell|qs.*noctalia' "$niri" || \
    fail "active compositor config still calls Noctalia v4"
}

test_noctalia_builtin_hooks_leave_managed_configs_unchanged() {
  local tmp config targets before after output hook_output=""
  tmp=$(make_tmpdir)
  register_tmp_cleanup "$tmp"
  config="${tmp}/home/.config"
  targets="${tmp}/targets"
  mkdir -p "$config" "$targets/niri" \
    "$targets/ghostty" "$targets/kitty/themes" "$targets/gtk-3.0" \
    "$targets/gtk-4.0" "${tmp}/bin"
  cp "${repo_root}/niri/config.kdl" "$targets/niri/config.kdl"
  cp "${repo_root}/ghostty/config.ghostty" "$targets/ghostty/config.ghostty"
  cp "${repo_root}/kitty/kitty.conf" "$targets/kitty/kitty.conf"
  cp "${repo_root}/gtk-3.0/gtk.css" "$targets/gtk-3.0/gtk.css"
  cp "${repo_root}/gtk-4.0/gtk.css" "$targets/gtk-4.0/gtk.css"

  ln -s "$targets/niri" "$config/niri"
  ln -s "$targets/kitty" "$config/kitty"
  mkdir -p "$config/ghostty" "$config/gtk-3.0" "$config/gtk-4.0"
  ln -s "$targets/ghostty/config.ghostty" "$config/ghostty/config.ghostty"
  ln -s "$targets/gtk-3.0/gtk.css" "$config/gtk-3.0/gtk.css"
  ln -s "$targets/gtk-4.0/gtk.css" "$config/gtk-4.0/gtk.css"
  touch "$config/gtk-3.0/noctalia.css" "$config/gtk-4.0/noctalia.css"
  touch "$config/kitty/themes/noctalia.conf"

  for command in gsettings dconf pgrep pkill; do
    printf '#!/usr/bin/env bash\nexit 1\n' > "${tmp}/bin/${command}"
    chmod +x "${tmp}/bin/${command}"
  done

  before=$(find "$targets" -type f -print0 | sort -z | xargs -0 sha256sum)
  output=$(env -i HOME="${tmp}/home" USER=dotfiles-test XDG_CONFIG_HOME="$config" \
    PATH="${tmp}/bin:/usr/bin:/bin" \
    bash /usr/share/noctalia/assets/templates/niri/apply.sh apply 2>&1) || \
    fail "Niri hook failed: ${output}"
  hook_output+="Niri: ${output}"$'\n'
  output=$(env -i HOME="${tmp}/home" USER=dotfiles-test XDG_CONFIG_HOME="$config" \
    PATH="${tmp}/bin:/usr/bin:/bin" \
    bash /usr/share/noctalia/assets/templates/ghostty/apply.sh 2>&1) || \
    fail "Ghostty hook failed: ${output}"
  hook_output+="Ghostty: ${output}"$'\n'
  output=$(env -i HOME="${tmp}/home" USER=dotfiles-test XDG_CONFIG_HOME="$config" \
    PATH="${tmp}/bin:/usr/bin:/bin" \
    bash /usr/share/noctalia/assets/templates/kitty/apply.sh 2>&1) || \
    fail "Kitty hook failed: ${output}"
  hook_output+="Kitty: ${output}"$'\n'
  output=$(env -i HOME="${tmp}/home" USER=dotfiles-test XDG_CONFIG_HOME="$config" \
    PATH="${tmp}/bin:/usr/bin:/bin" \
    bash /usr/share/noctalia/assets/templates/gtk/apply.sh dark 2>&1) || \
    fail "GTK hook failed: ${output}"
  hook_output+="GTK: ${output}"$'\n'
  after=$(find "$targets" -type f -print0 | sort -z | xargs -0 sha256sum)

  [[ "$after" == "$before" ]] || \
    fail "a built-in hook edited a disposable target: ${hook_output}"
  [[ -L "$config/niri" && -L "$config/kitty" ]] || \
    fail "a managed directory link was replaced: ${hook_output}"
  for managed_path in ghostty/config.ghostty gtk-3.0/gtk.css gtk-4.0/gtk.css; do
    [[ -L "$config/$managed_path" ]] || \
      fail "a managed file link was replaced: ${managed_path}: ${hook_output}"
  done
}

test_noctalia_v5_tree_omits_in_tree_v4_plugins() {
  [[ ! -e "${repo_root}/noctalia/plugins" ]] || \
    fail "retired Noctalia v4 in-tree plugins directory still exists at noctalia/plugins"
  ! rg -q 'noctalia/plugins' "${repo_root}/.gitignore" || \
    fail ".gitignore still carries retired noctalia/plugins rule"
}

run_suite_cases "${0:A}" "Noctalia config tests" "$@"
