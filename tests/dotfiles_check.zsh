#!/usr/bin/env zsh
set -euo pipefail

repo_root=${0:A:h:h}
source "${0:A:h}/tmp_cleanup.zsh"

fail() {
  print -u2 -- "FAIL: $*"
  exit 1
}

assert_ignored() {
  git -C "$repo_root" check-ignore -q --no-index "$1" || \
    fail "expected ignored secret path: $1"
}

assert_not_ignored() {
  if git -C "$repo_root" check-ignore -q --no-index "$1"; then
    fail "expected allowed example path: $1"
  fi
}

nvim_home=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-nvim.XXXXXX")
register_tmp_cleanup "$nvim_home"
mkdir -p "$nvim_home/config" "$nvim_home/cache" "$nvim_home/state" "$nvim_home/runtime"
ln -s "${repo_root}/nvim" "$nvim_home/config/nvim"
nvim_env=(
  "PATH=$PATH" "HOME=$nvim_home" "USER=nvim-fixture" "TERM=dumb" "LANG=C.UTF-8"
  "XDG_CONFIG_HOME=$nvim_home/config" "XDG_CACHE_HOME=$nvim_home/cache"
  "XDG_STATE_HOME=$nvim_home/state" "XDG_RUNTIME_DIR=$nvim_home/runtime"
  "XDG_DATA_HOME=${XDG_DATA_HOME:-${HOME}/.local/share}"
  "GIT_CONFIG_GLOBAL=/dev/null" "GIT_CONFIG_NOSYSTEM=1" "PYTHONDONTWRITEBYTECODE=1"
)
if [[ -n "${EVIDENCE_DIR:-}" ]]; then
  nvim_env+=("EVIDENCE_DIR=$EVIDENCE_DIR")
fi

nvim_case() {
  env -i "${nvim_env[@]}" python3 "${repo_root}/scripts/test-suite.py" phase "$@"
}

"${repo_root}/bin/dotfiles-check"

# bin/prism and bin/walictl are wrappers rather than symlinks so the tree
# carries no path to the target checkouts: registered project roots come from
# `tasks resolve`, falling back to `${WORKTREE_SCAN_ROOT:-$HOME/d}`.
[[ ! -L "${repo_root}/bin/prism" ]] || fail "bin/prism must be a wrapper, not a symlink"
prism_home=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-prism-home.XXXXXX")
register_tmp_cleanup "$prism_home"
no_tasks_bin=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-no-tasks-bin.XXXXXX")
register_tmp_cleanup "$no_tasks_bin"
ln -s "$(command -v python3)" "${no_tasks_bin}/python3"
mkdir -p "${prism_home}/d/prism/bin"
print -r -- '#!/usr/bin/env bash
printf "%s\n" "$@"' > "${prism_home}/d/prism/bin/prism"
chmod +x "${prism_home}/d/prism/bin/prism"
no_tasks_path="${no_tasks_bin}:/usr/bin:/bin"
prism_output=$(env -i PATH="$no_tasks_path" HOME="$prism_home" XDG_CONFIG_HOME="${prism_home}/.config" WORKTREE_SCAN_ROOT="${prism_home}/d" GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 LANG=C.UTF-8 TERM=dumb "${repo_root}/bin/prism" apply "two words")
[[ "$prism_output" == $'apply\ntwo words' ]] || \
  fail "prism wrapper did not forward arguments: $prism_output"

modeline_files=(
  zshrc
  shell/aliases
  shell/audio
  shell/functions
  shell/history
  shell/macos
  shell/tmux
  shell/ubuntu
  shell/vconsole
  shell/zoxide
)

for file in "${modeline_files[@]}"; do
  output=$(
    nvim_case "modeline:${file}" nvim --headless -i NONE -u NONE \
      --cmd 'set noswapfile' \
      --cmd 'filetype on' \
      --cmd 'syntax on' \
      "${repo_root}/${file}" \
      '+lua print("DOTFILES_FT:" .. vim.bo.filetype .. ":" .. vim.bo.syntax)' \
      '+qa!' 2>&1
  )

  [[ "$output" == "DOTFILES_FT:zsh:zsh" ]] || \
    fail "Neovim did not load ${file} cleanly as zsh: ${output}"
done

[[ ! -e "${repo_root}/nvim/plugins/science-md.nvim" ]] || \
  fail "science-md.nvim must live in its standalone repository, not nvim/plugins"

nvim_case nvim-clipboard nvim --headless -i NONE -u "${repo_root}/nvim/init.lua" --cmd 'set noswapfile' \
  "+lua dofile('${repo_root}/nvim/tests/clipboard_test.lua')" '+qa!'

nvim_case nvim-science-md nvim --headless -i NONE -u "${repo_root}/nvim/init.lua" --cmd 'set noswapfile' \
  -l "${repo_root}/nvim/tests/science_md_test.lua"

nvim_case nvim-theme nvim --headless -i NONE -u "${repo_root}/nvim/init.lua" --cmd 'set noswapfile' \
  -l "${repo_root}/nvim/tests/theme_test.lua"

for manifest in install.toml install-linux.toml install-graphical.toml; do
  [[ -f "${repo_root}/${manifest}" ]] || fail "missing manifest: ${manifest}"
done
python3 -c 'import sys, tomllib; [tomllib.load(open(f, "rb")) for f in sys.argv[1:]]' \
  "${repo_root}/install.toml" \
  "${repo_root}/install-linux.toml" \
  "${repo_root}/install-graphical.toml" \
  "${repo_root}"/hosts/*/install.toml || fail "manifests failed to parse as TOML"

[[ ! -L "${repo_root}/bin/walictl" ]] || fail "bin/walictl must be a wrapper, not a symlink"
relocated=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-relocated.XXXXXX")
register_tmp_cleanup "$relocated"
ext_cfg=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-ext-cfg.XXXXXX")
register_tmp_cleanup "$ext_cfg"
stub_bin=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-stub-tasks.XXXXXX")
register_tmp_cleanup "$stub_bin"

mkdir -p "${prism_home}/d/wali/bin" "${relocated}/prism/bin" "${relocated}/wali/bin"
print -r -- '#!/usr/bin/env bash
printf "fallback-wali:%s\n" "$*"' > "${prism_home}/d/wali/bin/walictl"
chmod +x "${prism_home}/d/wali/bin/walictl"
print -r -- '#!/usr/bin/env bash
printf "relocated-prism:%s\n" "$*"' > "${relocated}/prism/bin/prism"
chmod +x "${relocated}/prism/bin/prism"
print -r -- '#!/usr/bin/env bash
printf "relocated-wali:%s\n" "$*"' > "${relocated}/wali/bin/walictl"
chmod +x "${relocated}/wali/bin/walictl"

run_isolated() {
  local path_val="$1" cfg_val="$2"
  shift 2
  env -i \
    "PATH=$path_val" \
    "HOME=$prism_home" \
    "XDG_CONFIG_HOME=$cfg_val" \
    "WORKTREE_SCAN_ROOT=${prism_home}/d" \
    "GIT_CONFIG_GLOBAL=/dev/null" \
    "GIT_CONFIG_NOSYSTEM=1" \
    "LANG=C.UTF-8" \
    "TERM=dumb" \
    "$@"
}

stub_tasks_path="${stub_bin}:${no_tasks_bin}:/usr/bin:/bin"

# Fallback when `tasks` is absent from PATH
wali_output=$(run_isolated "$no_tasks_path" "${prism_home}/.config" "${repo_root}/bin/walictl" observe)
[[ "$wali_output" == "fallback-wali:observe" ]] || \
  fail "walictl wrapper did not fall back when tasks is absent: $wali_output"
pressure_root=$(run_isolated "$no_tasks_path" "${prism_home}/.config" bash -c 'source "$1/lib/dotfiles-setup-data.bash" && dotfiles_project_root pressure' bash "$repo_root")
[[ "$pressure_root" == "${prism_home}/d/noctalia-resource-alert" ]] || \
  fail "dotfiles_project_root did not fall back when tasks is absent: $pressure_root"

# Resolution via `tasks resolve` with external XDG_CONFIG_HOME. The modes are the answers
# a caller has to tell apart; every row that is not a plain checkout carries a decoy.
cat > "${stub_bin}/tasks" <<EOF
#!/usr/bin/env bash
if [[ \$# -ne 3 || "\$1" != resolve || "\$3" != --json ]]; then
  echo "unexpected tasks args: \$*" >&2
  exit 1
fi
if [[ "\${XDG_CONFIG_HOME:-}" != "${ext_cfg}" ]]; then
  echo "expected XDG_CONFIG_HOME=${ext_cfg}, got \${XDG_CONFIG_HOME:-}" >&2
  exit 1
fi
path="${relocated}/\$2"
row() { printf '{"results":[{"input":"%s","kind":"prefix",%s}],"warnings":[]}\n' "\$prefix" "\$1"; }
prefix="\$2"
case "\${TASKS_STUB_MODE:-registered}" in
  registered) row '"status":"resolved","root":"/decoy","checkout":"'"\$path"'"' ;;
  routed) row '"status":"unregistered","checkout":"'"\$path"'","routed":{"prefix":"'"\$2"'","records_host":"elsewhere"}' ;;
  absent_records) row '"status":"resolved","root":"/decoy","checkout":"'"\$path"'","entry_error":"no records"' ;;
  missing) row '"status":"resolved","root":"'"\$path"'","missing":true,"entry_error":"no such root"' ;;
  unregistered) row '"status":"unregistered"' ;;
  broken) row '"status":"resolved","root":"/decoy","entry_error":"left behind after a move"' ;;
  unknown_status) row '"status":"surprising","root":"/decoy"' ;;
  missing_without_root) row '"status":"unregistered","missing":true' ;;
  relative_checkout) row '"status":"resolved","checkout":"decoy"' ;;
  null_checkout) row '"status":"unregistered","checkout":null' ;;
  other_input) prefix=other; row '"status":"resolved","checkout":"/decoy"' ;;
  other_kind) printf '{"results":[{"input":"%s","kind":"path","status":"unregistered"}]}\n' "\$2" ;;
  no_results) printf '%s\n' '{"results":[],"warnings":[]}' ;;
  nonzero)
    row '"status":"unregistered"'
    echo "tasks registry failure" >&2
    exit 1
    ;;
  bad_json) printf '%s\n' '{not-json' ;;
  bare_list) printf '%s\n' '[{"input":"prism","checkout":"/decoy"}]' ;;
  *) echo "unknown stub mode" >&2; exit 1 ;;
esac
EOF
chmod +x "${stub_bin}/tasks"

lookup_root() {
  run_isolated "$stub_tasks_path" "$ext_cfg" env TASKS_STUB_MODE="$1" \
    bash -c 'source "$1/lib/dotfiles-setup-data.bash" && dotfiles_project_root pressure' bash "$repo_root"
}
run_stubbed() {
  local mode="$1"
  shift
  run_isolated "$stub_tasks_path" "$ext_cfg" env TASKS_STUB_MODE="$mode" "$@"
}

for mode in registered routed absent_records missing; do
  output=$(run_stubbed "$mode" "${repo_root}/bin/prism" apply "two words")
  [[ "$output" == "relocated-prism:apply two words" ]] || \
    fail "bin/prism did not use the checkout tasks named under ${mode}: $output"
  output=$(run_stubbed "$mode" "${repo_root}/bin/walictl" observe)
  [[ "$output" == "relocated-wali:observe" ]] || \
    fail "bin/walictl did not use the checkout tasks named under ${mode}: $output"
  output=$(lookup_root "$mode")
  [[ "$output" == "${relocated}/pressure" ]] || \
    fail "dotfiles_project_root did not use the checkout tasks named under ${mode}: $output"
done

# A project this host does not know keeps the default under the scan root
output=$(run_stubbed unregistered "${repo_root}/bin/prism" apply "two words")
[[ "$output" == $'apply\ntwo words' ]] || fail "bin/prism did not fall back when unregistered: $output"
output=$(run_stubbed unregistered "${repo_root}/bin/walictl" observe)
[[ "$output" == "fallback-wali:observe" ]] || fail "bin/walictl did not fall back when unregistered: $output"
output=$(lookup_root unregistered)
[[ "$output" == "${prism_home}/d/noctalia-resource-alert" ]] || \
  fail "dotfiles_project_root did not fall back when unregistered: $output"

# Every other answer stops with a message on stderr and never runs or prints a guess
lookup_err="${prism_home}/lookup.err"
for mode in broken unknown_status missing_without_root relative_checkout null_checkout other_input \
  other_kind no_results nonzero bad_json bare_list; do
  for caller in prism walictl dotfiles_project_root; do
    if [[ "$caller" == dotfiles_project_root ]]; then
      output=$(lookup_root "$mode" 2>"$lookup_err") && \
        fail "${caller} unexpectedly succeeded under ${mode}: $output"
    else
      output=$(run_stubbed "$mode" "${repo_root}/bin/${caller}" probe 2>"$lookup_err") && \
        fail "${caller} unexpectedly succeeded under ${mode}: $output"
    fi
    [[ -z "$output" ]] || fail "${caller} printed a result under ${mode}: $output"
    rg -q "^${caller}: " "$lookup_err" || \
      fail "${caller} did not report its error under ${mode}: $(<"$lookup_err")"
    ! rg -q 'Traceback|unexpected tasks args|unknown stub mode' "$lookup_err" || \
      fail "${caller} failed for the wrong reason under ${mode}: $(<"$lookup_err")"
  done
done
lookup_root broken 2>"$lookup_err" || true
rg -q 'left behind after a move' "$lookup_err" || \
  fail "dotfiles_project_root dropped the reason tasks gave: $(<"$lookup_err")"

# Per-file symlink root resolution in ~/bin
mkdir -p "${prism_home}/bin"
ln -s "${repo_root}/bin/dotfiles-check" "${prism_home}/bin/dotfiles-check"
run_isolated "$PATH" "${prism_home}/.config" "${prism_home}/bin/dotfiles-check" >/dev/null || \
  fail "per-file symlink ${prism_home}/bin/dotfiles-check failed to resolve repo_root"

zsh -fc '
  source "$1/shell/aliases"
  source "$1/shell/functions"

  alias dropbox_ignore | rg -q "attr -s com.dropbox.ignored -V 1"
  alias dropbox_ignore | rg -vq "sudo"
  alias vi | rg -q "nvim"
  alias whatip | rg -Fq "curl --fail --silent --show-error https://api.ipify.org" \
    || exit 21
  if alias whatip | rg -Fq "http://"; then
    exit 22
  fi
  type pyf >/dev/null
  type yank >/dev/null
  type csvpeek >/dev/null
  type vite_proj >/dev/null
' zsh "$repo_root"

zinit_data_home="${XDG_DATA_HOME:-${HOME}/.local/share}"
zdotdir=$(mktemp -d "${TMPDIR:-/tmp}/dotfiles-zdotdir.XXXXXX")
register_tmp_cleanup "$zdotdir"
mkdir -p "${zdotdir}/cache" "${zdotdir}/config" "${zdotdir}/state"
ln -s "${repo_root}/zshrc" "${zdotdir}/.zshrc"
ln -s "${repo_root}/shell" "${zdotdir}/.shell"
export DOTFILES="$repo_root"
export HOME="$zdotdir"
export XDG_CACHE_HOME="${zdotdir}/cache"
export XDG_CONFIG_HOME="${zdotdir}/config"
export XDG_DATA_HOME="$zinit_data_home"
export XDG_STATE_HOME="${zdotdir}/state"
export ZDOTDIR="$zdotdir"

zsh -ic '
  @zinit-scheduler burst
  [[ -o hist_find_no_dups ]] || exit 32
  [[ -o hist_save_no_dups ]] || exit 33
' || fail "interactive zsh enhancements are not loaded"

for secret_path in \
  .env \
  .env.local \
  .env.production \
  host.pem \
  host.key \
  id_ed25519 \
  .netrc \
  .npmrc \
  kubeconfig \
  kubeconfig.work; do
  assert_ignored "$secret_path"
done

assert_not_ignored .env.example
assert_not_ignored .env.production.example

rg -q '^X-Auth-CouchDB-Token: xxx$' "${repo_root}/cheatsheets/curl" || \
  fail "expected CouchDB cheatsheet to use the non-secret fixture"

print -- "dotfiles check test passed"
