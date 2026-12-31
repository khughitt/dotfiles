#!/usr/bin/env bash
# shellcheck disable=SC2034

# Noctalia's generated theme output, as "<path in the tree>:<path under XDG_STATE_HOME>".
# Noctalia writes to fixed paths under ~/.config, and ~/.config/{niri,kitty,zathura}
# are whole-directory symlinks into this tree, which both machines share through Dropbox.
# Routed through per-machine state so one machine's colours never reach the other;
# setup.sh makes the links and dotfiles-health verifies them.
DOTFILES_NOCTALIA_GENERATED=(
    "niri/noctalia.kdl:niri/noctalia.kdl"
    "kitty/themes/noctalia.conf:kitty/noctalia.conf"
    "zathura/noctaliarc:zathura/noctaliarc"
)

# Native rules for the Dropbox root's rules.dropboxignore, applied per device to
# items created after the rule exists. Git replaces its index inode, so the
# index rules cover each replacement. The directory rules keep disposable trees
# from uploading before the dropbox-ignore-flux sweep would mark them. A rule
# also matches a symlink or file of that name and splits an already-synced tree
# (new items local, old ones synced). So .venv and .worktrees stay out, because
# work-link's links must reach the peer, and so do generic names such as build
# and dist. Every rule holds at any depth: a root-anchored rule names a checkout's
# place in the tree and stops matching when it moves. A submodule's index rules
# name its admin directory under .git/modules, never with ** before the index
# basename, which would also hide refs such as refs/heads/index-x. A rule for one
# project's cache is added only once that tree no longer syncs. setup.sh appends
# the rules a host's file lacks.
DOTFILES_DROPBOX_RULES=(
    "**/.git/index*"
    "**/.git/sharedindex*"
    "**/.git/next-index-*"
    "**/.git/modules/vendor/superpowers/index*"
    "**/.git/modules/vendor/superpowers/sharedindex*"
    "**/.git/modules/vendor/superpowers/next-index-*"
    "**/.git/modules/vendor/agent-skills/index*"
    "**/.git/modules/vendor/agent-skills/sharedindex*"
    "**/.git/modules/vendor/agent-skills/next-index-*"
    "**/.git/modules/web-ui/index*"
    "**/.git/modules/web-ui/sharedindex*"
    "**/.git/modules/web-ui/next-index-*"
    "**/.git/modules/api/index*"
    "**/.git/modules/api/sharedindex*"
    "**/.git/modules/api/next-index-*"
    "**/.git/modules/traefik-forward-auth/index*"
    "**/.git/modules/traefik-forward-auth/sharedindex*"
    "**/.git/modules/traefik-forward-auth/next-index-*"
    "**/node_modules/"
    "**/__pycache__/"
    "**/.pytest_cache/"
    "**/.ruff_cache/"
    "**/.mypy_cache/"
    "**/.uv-cache/"
    "**/.snakemake/"
    "**/obs/.cache/"
)

# Root-anchored rules that earlier setups and the manual submodule migration wrote.
# setup.sh removes them in the same write that appends their depth-independent
# replacements above, so no index or cache is unmatched in between.
DOTFILES_DROPBOX_RETIRED_RULES=(
    "/lore/.git/modules/vendor/superpowers/index*"
    "/lore/.git/modules/vendor/superpowers/sharedindex*"
    "/lore/.git/modules/vendor/superpowers/next-index-*"
    "/mindful/v2/.git/modules/web-ui/index*"
    "/mindful/v2/.git/modules/web-ui/sharedindex*"
    "/mindful/v2/.git/modules/web-ui/next-index-*"
    "/mindful/v2/.git/modules/api/index*"
    "/mindful/v2/.git/modules/api/sharedindex*"
    "/mindful/v2/.git/modules/api/next-index-*"
    "/mindful/v2/.git/modules/traefik-forward-auth/index*"
    "/mindful/v2/.git/modules/traefik-forward-auth/sharedindex*"
    "/mindful/v2/.git/modules/traefik-forward-auth/next-index-*"
    "/obs/.cache/"
)

# Per-machine state that applications write into this tree through the same
# whole-directory ~/.config symlinks, and that must not cross to the other
# machine: runtime caches, sockets, session databases, installed art. Each is
# marked com.dropbox.ignored, which keeps it on the machine that wrote it.
# A trailing "/" names a directory, which setup.sh creates before marking so the
# mark is in place before the application's first write; a file is marked only
# once it exists. setup.sh marks them; dotfiles-health fails on one left unmarked.
DOTFILES_DROPBOX_IGNORED=(
    "crush/.crush/"
    "familiar/themes/"
)

# The Dropbox client creates ~/.dropbox on its first configuration. A host
# without it is not syncing this tree, so the com.dropbox.ignored marks would
# protect nothing and setup and health both skip them. The test is the client's
# own state, not --headless: a headless host can still run Dropbox.
dotfiles_dropbox_present() {
    [[ -d "${HOME}/.dropbox" ]]
}

# Print where a project's checkout belongs on this host. tasks names it even when the
# project's records live on another host; one that is not there yet is still its place.
# Only a project this host does not know falls back to the default under the scan root;
# a failed lookup or any other answer is an error. bin/prism and bin/walictl carry the
# same rules, because they run without this file.
dotfiles_project_root() {
    local prefix="$1" repo_dir json_out root=""
    case "$prefix" in
        hostkit) repo_dir="hostkit" ;;
        wali) repo_dir="wali" ;;
        prism) repo_dir="prism" ;;
        pressure) repo_dir="noctalia-resource-alert" ;;
        ops) repo_dir="ops" ;;
        fam) repo_dir="familiar" ;;
        look) repo_dir="lookout" ;;
        ohai) repo_dir="ohai" ;;
        *) repo_dir="$prefix" ;;
    esac
    if command -v tasks >/dev/null 2>&1; then
        if ! command -v python3 >/dev/null 2>&1; then
            echo "dotfiles_project_root: python3 is required when tasks is installed" >&2
            return 1
        fi
        # The answer is host-wide, so ask from / rather than from the caller's checkout.
        if ! json_out="$(cd / && tasks resolve "$prefix" --json)"; then
            echo "dotfiles_project_root: tasks resolve failed for prefix '${prefix}'" >&2
            return 1
        fi
        if ! root="$(printf '%s' "$json_out" | python3 -c '
import json, sys
prefix = sys.argv[1]
try:
    row, = json.load(sys.stdin)["results"]
    if (row["input"], row["kind"]) != (prefix, "prefix"):
        raise ValueError("the answer is for another input")
    if "checkout" in row:
        path = row["checkout"]
    elif row.get("missing") is True:
        path = row["root"]
    elif row["status"] == "unregistered":
        sys.exit(0)
    else:
        raise ValueError(row.get("entry_error") or "no checkout and no reason given")
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError(f"not an absolute path: {path!r}")
except (KeyError, TypeError, ValueError) as error:
    sys.exit(f"dotfiles_project_root: unusable answer from tasks resolve for prefix \x27{prefix}\x27: {error}")
print(path)
' "$prefix")"; then
            return 1
        fi
    fi
    if [[ -n "$root" ]]; then
        printf '%s\n' "$root"
    else
        printf '%s/%s\n' "${WORKTREE_SCAN_ROOT:-${HOME}/d}" "$repo_dir"
    fi
}
