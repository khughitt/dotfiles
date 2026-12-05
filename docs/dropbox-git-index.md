# Git indexes in Dropbox

Type: guide; document types 1.

This guide covers native index-ignore rules, migration and recovery on synced
hosts. See [setup](setup.md) for storage/link ownership. Keep Git's normal index
paths: Git replaces an index by lock-file rename, so marking it once is not
enough. Post-write hooks race the sync client, wrappers miss other Git callers,
and conflict cleanup cannot prevent corruption.

The `dropbox-ignore` setup phase appends the native rules declared in
`lib/dotfiles-setup-data.bash` to `~/d/rules.dropboxignore`. It keeps existing
rules, appends only the lines the file lacks as one block, and adds nothing on
a repeat run. The Git rules are:

```text
**/.git/index*
**/.git/sharedindex*
**/.git/next-index-*
```

These cover the main index, locks, conflict copies, split indexes and temporary
partial-commit indexes directly under `.git`. Objects, refs, working files and
other Git metadata keep syncing. Do not use `**/.git/**/index*`: it also matches
refs such as `.git/refs/heads/index-feature`. Submodule indexes need exact paths
added during migration. Worktree admin directories remain managed by
`work-link`; they are already local.

[Dropbox's rules](https://help.dropbox.com/sync/how-to-prevent-files-from-syncing)
are per-device and apply only to newly created files. The rules file itself
does not sync. Every host must run setup. Verify that new indexes and atomic replacements report `ignored`, a working-file
control still syncs, and staged content survives before accepting each host's
migration. Earlier client-specific observations are not a guarantee of current
client behavior.

## Disposable directories

The same phase adds directory rules for disposable trees: `node_modules`,
`__pycache__`, `.pytest_cache`, `.ruff_cache`, `.mypy_cache`, `.uv-cache` and
`.snakemake`, each written as `**/<name>/`. A new matching directory stays local
from creation, instead of uploading until the `dropbox-ignore-flux` timer marks
it and then disappearing from the server and the other host.

A rule matches more than directories. In the current Linux client, a rule ending
in `/` also ignores a symlink or a regular file of that name, and matching is
case-insensitive. A rule added for a directory that already syncs splits it:
items already there keep syncing and new items stay local. Therefore:

- `.venv` and `.worktrees` have no rule. work-link's relative links must reach
  the other host.
- Generic names (`build`, `dist`, `.svelte-kit`) have no rule. They can hold
  tracked content, so the timer marks them only after its Git checks pass.
- A path-scoped rule such as `/<project>/.envs/` is added only after the
  existing synced tree has been migrated. That migration follows the same
  two-host procedure as the checkouts below.

The timer still marks matching directories that existed before the rules
reached a host.

One path-scoped rule is declared: `/obs/.cache/`, the decoders that `obs`
extracts from local Git objects. Each host builds its own copy with
`just setup` in that checkout. A cache that is cheap to rebuild needs no
two-host pause: delete the synced tree, wait until the other host has removed
it, apply the rule on both hosts, then rebuild.

## Existing checkouts

Do this with both hosts available. Hold Git writers on both hosts until the
clients have restarted and confirmed every index is ignored. A writer during
startup can replace the marked inode before Dropbox observes its attribute,
leaving the previously synced index in circulation.

1. Pause both Dropbox clients with `dropbox-cli stop`. Check that they stopped;
   a disabled systemd unit says nothing about a desktop-launched client.
2. On each host, save every existing index and `sharedindex*` beside its relative
   repository path in a dated directory outside Dropbox. Record each file's
   checksum and `git --no-optional-locks status --porcelain` per checkout. Keep
   conflict copies too: they can contain a different staged snapshot. Refuse
   migration while an index lock exists or a Git writer is active.
3. Inventory submodule admin directories under `.git/modules` on each host.
   Add three root-relative rules per exact admin path to that host's rules file,
   ending in `/index*`, `/sharedindex*` and `/next-index-*`. For example:

   ```text
   /lore/.git/modules/vendor/superpowers/index*
   /lore/.git/modules/vendor/superpowers/sharedindex*
   /lore/.git/modules/vendor/superpowers/next-index-*
   ```

   Repeat this inventory when adding a submodule: setup's defaults cover ordinary
   `.git` roots only. Never put `**` between a module's admin path and its index
   basename: that could hide its refs too.
4. On each host, run:

   ```sh
   bash ~/d/dotfiles/setup.sh --headless --link-only --only dropbox-ignore
   ```

   Mark existing index and split-index files with
   `attr -s com.dropbox.ignored -V 1 <file>`; native rules cover their replacements.
   Confirm their checksums and staged status are unchanged. Never rebuild the
   index from HEAD: that would discard staged changes.
5. Remove only archived index conflict copies. Leave each live index intact.
6. Restart both clients through the chosen launch path. Wait for sync to settle
   and ask `dropbox-cli filestatus <index>`: it must say `ignored`. In a disposable
   checkout, stage a file, replace its staged contents, and check the status
   again. A working-file control must still sync. Recheck the real indexes and
   staged state on both hosts after sync settles.

The xattr removes an existing synced file from Dropbox and other devices;
marking it on both paused hosts first protects each host's own copy. Keep the
outside-Dropbox backups until both hosts pass verification. Recovery copies
the saved index and its split-index files back while Dropbox is stopped, then
reapplies the attributes before restarting it.

Use one launch path on both hosts: Dropbox's native desktop autostart.
The client recreates `~/.config/autostart/dropbox.desktop` when launched, so
`dropbox-cli autostart n` alone does not durably disable it. Disable the competing
systemd startup and stop that instance before starting the desktop client:

```sh
systemctl --user disable --now dropbox.service
dropbox-cli autostart y
dropbox-cli start
```

Use `dropbox-cli stop` followed by `dropbox-cli start` for manual restarts.
`systemctl --user restart dropbox` does not control a desktop-launched instance.
Keep the existing environment drop-ins untouched in case the startup policy
changes later. Confirm there is exactly one daemon with `pgrep -ax dropbox`.
