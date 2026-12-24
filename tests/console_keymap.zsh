#!/usr/bin/env zsh
set -euo pipefail

repo_root=${0:A:h:h}

fail() {
  print -u2 -- "FAIL: $*"
  exit 1
}

# `loadkeys -m` compiles a keymap to a C table without touching a console, so
# the map can be checked from any shell. The Alt column of each cursor key must
# point at a string entry (KT_FN, 0xf1xx), not at the plain keysym the stock
# map replicates there, and the strings must be the xterm modifier sequences
# tmux decodes as M-<key>.
#
# The map includes the stock map by name, which loadkeys resolves beside the
# including file, so compile it from a directory laid out like the installed one.
stock_dir=/usr/share/kbd/keymaps/i386/qwerty
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
stock_maps=("$stock_dir"/us.map*(N))
(( ${#stock_maps} )) || fail "no stock us map in ${stock_dir}"
cp -- "${stock_maps[@]}" "${repo_root}/kbd/us-tmux.map" "$tmp/"
table=$(loadkeys -m "$tmp/us-tmux.map") || fail "kbd/us-tmux.map does not compile beside the stock us map"

# mkinitcpio's sd-vconsole hook copies every included map into the initramfs, taking
# an absolute include literally. Run the host's hook against the tracked map and
# require each file it adds to exist, with the stock map among them.
hook=/usr/lib/initcpio/install/sd-vconsole
if [[ -r "$hook" ]]; then
  print -r -- "KEYMAP=${repo_root}/kbd/us-tmux.map" > "$tmp/vconsole.conf"
  sed "s#/etc/vconsole.conf#${tmp}/vconsole.conf#g" "$hook" > "$tmp/hook"
  added=$(env -i PATH=/usr/bin:/bin bash -O extglob -c '
    add_systemd_unit() { :; }; add_binary() { :; }; add_udev_rule() { :; }
    add_file() { printf "%s\n" "$1"; }
    source "$1"; build' bash "$tmp/hook") || fail "the sd-vconsole hook failed on kbd/us-tmux.map"
  for file in ${(f)added}; do
    [[ -f "$file" ]] || fail "the sd-vconsole hook adds ${file}, which does not exist"
  done
  [[ $'\n'"$added"$'\n' == *$'\n'"${stock_dir}/us.map"* ]] || \
    fail "the sd-vconsole hook does not add the stock us map: ${added}"
fi

alt_column() {
  local keycode="$1"
  print -r -- "$table" \
    | sed -n '/^static unsigned short alt_map\[NR_KEYS\] = {/,/^};/p' \
    | grep -o '0x[0-9a-f]\{4\}' \
    | sed -n "$((keycode + 1))p"
}

for entry in 103:Up 108:Down 106:Right 105:Left 104:PageUp 109:PageDown; do
  keycode=${entry%%:*}
  label=${entry#*:}
  value=$(alt_column "$keycode")
  [[ "$value" == 0xf1* ]] || fail "Alt+${label} (keycode ${keycode}) is ${value}, not a string entry"
done

# Each func_buf line is one string, e.g. '\033', '[', '1', ';', '3', 'A', 0,
strings=$(print -r -- "$table" | sed -n "/^char func_buf\[\] = {/,/^};/p" | tr -d " '")
for seq in '\033,[,1,;,3,A,0,' '\033,[,1,;,3,B,0,' '\033,[,1,;,3,C,0,' '\033,[,1,;,3,D,0,' \
           '\033,[,5,;,3,~,0,' '\033,[,6,;,3,~,0,'; do
  [[ "$strings" == *"$seq"* ]] || fail "missing string ${(q)seq} in compiled keymap"
done

# Shift+Enter must send ESC CR (Meta+Enter), which Claude Code reads as a
# newline; the stock map sends the same CR as Enter.
shift_column() {
  local keycode="$1"
  print -r -- "$table" \
    | sed -n '/^static unsigned short shift_map\[NR_KEYS\] = {/,/^};/p' \
    | grep -o '0x[0-9a-f]\{4\}' \
    | sed -n "$((keycode + 1))p"
}
value=$(shift_column 28)
[[ "$value" == 0xf1* ]] || fail "Shift+Enter (keycode 28) is ${value}, not a string entry"
[[ "$strings" == *'\033,\015,0,'* ]] || fail "missing string ESC CR in compiled keymap"

print -- "console keymap tests passed"
