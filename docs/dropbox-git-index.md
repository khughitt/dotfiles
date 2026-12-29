# Git indexes in Dropbox

Type: guide; document types 1.

This guide covers native index-ignore rules, migration and recovery on synced
hosts, how to start and stop the client, and what to do when files stop syncing.
See [setup](setup.md) for storage/link ownership. Keep Git's normal index
paths: Git replaces an index by lock-file rename, so marking it once is not
enough. Post-write hooks race the sync client, wrappers miss other Git callers,
and conflict cleanup cannot prevent corruption.

The `dropbox-ignore` setup phase appends the native rules declared in
`lib/dotfiles-setup-data.bash` to `~/d/rules.dropboxignore`. It keeps existing
rules, appends only the lines the file lacks as one block, and adds nothing on
a repeat run. A host without a configured Dropbox client (`~/.dropbox`) skips
the phase. Every declared rule starts with `**/`, so it holds wherever a
checkout sits in the tree: a root-anchored rule names a checkout's place and
stops matching when the checkout moves. The setup data also lists retired
root-anchored rules that earlier setups and the manual migration wrote; when a
host's file holds one, setup rewrites the file in place without them, keeping
every other line, in the same write that appends their replacements. The Git
rules are:

```text
**/.git/index*
**/.git/sharedindex*
**/.git/next-index-*
```

These cover the main index, locks, conflict copies, split indexes and temporary
partial-commit indexes directly under `.git`. Objects, refs, working files and
other Git metadata keep syncing. Do not use `**/.git/**/index*`: it also matches
refs such as `.git/refs/heads/index-feature`. Worktree admin directories remain
managed by `work-link`; they are already local.

Submodule indexes live in each module's admin directory under `.git/modules`.
The setup data declares three rules per module name, for example:

```text
**/.git/modules/vendor/superpowers/index*
**/.git/modules/vendor/superpowers/sharedindex*
**/.git/modules/vendor/superpowers/next-index-*
```

The module name, not the project's path, anchors them, so they survive a move
and cover the same module name in any checkout. Never put `**` between a
module's admin path and its index basename: that could hide its refs too. Adding
a submodule means adding its three rules to the setup data.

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
- A project-scoped rule such as `**/<project>/.envs/` is added only after the
  existing synced tree has been migrated. That migration follows the same
  two-host procedure as the checkouts below. It names the project's directory
  name, never its place in the tree.

The timer still marks matching directories that existed before the rules
reached a host.

One project-scoped rule is declared: `**/obs/.cache/`, the decoders that `obs`
extracts from local Git objects. Each host builds its own copy with
`just setup` in that checkout. A cache that is cheap to rebuild needs no
two-host pause: delete the synced tree, wait until the other host has removed
it, apply the rule on both hosts, then rebuild.

## Existing checkouts

Do this with both hosts available. Hold Git writers on both hosts until the
clients have restarted and confirmed every index is ignored. A writer during
startup can replace the marked inode before Dropbox observes its attribute,
leaving the previously synced index in circulation.

1. Stop both Dropbox clients and check that they stopped, as in
   [Launch path](#launch-path).
2. On each host, save every existing index and `sharedindex*` beside its relative
   repository path in a dated directory outside Dropbox. Record each file's
   checksum and `git --no-optional-locks status --porcelain` per checkout. Keep
   conflict copies too: they can contain a different staged snapshot. Refuse
   migration while an index lock exists or a Git writer is active.
3. Inventory submodule admin directories under `.git/modules` on each host and
   check that the setup data declares rules for each module name (see above).
   Repeat this inventory when adding a submodule.
4. On each host, run:

   ```sh
   bash ~/d/dotfiles/setup.sh --headless --link-only --only dropbox-ignore
   ```

   Mark existing index and split-index files with
   `attr -s com.dropbox.ignored -V 1 <file>`; native rules cover their replacements.
   Confirm their checksums and staged status are unchanged. Never rebuild the
   index from HEAD: that would discard staged changes.
5. Remove only archived index conflict copies. Leave each live index intact.
6. Restart both clients through the [launch path](#launch-path). Wait for sync to settle
   and ask `dropbox-cli filestatus <index>`: it must say `ignored`. In a disposable
   checkout, stage a file, replace its staged contents, and check the status
   again. A working-file control must still sync. Recheck the real indexes and
   staged state on both hosts after sync settles.

The xattr removes an existing synced file from Dropbox and other devices;
marking it on both paused hosts first protects each host's own copy. Keep the
outside-Dropbox backups until both hosts pass verification. Recovery copies
the saved index and its split-index files back while Dropbox is stopped, then
reapplies the attributes before restarting it.

## When files stop syncing

The client can stop syncing some files while it says `Up to date`, or keep a queue that never
moves. The other host then lacks them, which for Git objects means a broken repository there.

`dropbox-stall-watch`, run every 15 minutes by its [user timer](setup.md#services-and-git-policy),
only reports this. A file the client has not noticed reads `syncing` while its folders and the client
itself look finished, so each check looks in four places:

- a small test file of its own, `.dropbox-stall-watch/<host>-<time>` in the Dropbox folder. Once it
  has synced, a new one replaces it, which leaves an entry in Dropbox's history of deleted files;
- each new file, once, when it is 15 minutes old;
- whatever was still waiting at the last check;
- the folders that read `syncing`, followed down.

Something counts as stuck after an hour if the client says `Up to date`, and after 12 hours whatever
the client says. You get one critical notification per stall and one reminder a day, and
`dotfiles-health` warns meanwhile. A client you stopped is not a stall: a check that finds it stopped
closes the stall but keeps what waited, and reports it again an hour after the client is back. A
restart between two checks goes unseen, so no new alert follows. To see whether it helped, read
`dropbox-stall-watch --report` after a check or two.

`dropbox-stall-watch --report` prints the stuck items and what to try. Only the restart applies when
the test file alone is stuck:

1. Restart the client by the [launch path](#launch-path).
2. If that does not help and the items are uploads, take the lowest folder that holds the stuck
   items. Check that nothing uses it, move it to a place outside Dropbox on the same filesystem,
   wait until the deletion has synced, and move it back:

   ```sh
   lsof +D <folder>
   mv <folder> <place outside Dropbox>
   dropbox-cli status
   mv <place outside Dropbox> <folder>
   dropbox-cli filestatus <folder>
   ```

   If the items stay stuck, do the same with its parent. Never move the whole Dropbox folder: when
   the items share no other, do this for each item's own folder, or for the item itself.

Limits: it does not see new contents of an existing file that alone fail to sync, since such a file
reads `up to date`, nor files inside a folder that was moved or renamed, nor symlinks whose target is
missing. It remembers at most 200 items, so a larger count is a minimum. No real stall has happened
since this was written. Delays of about ten minutes are ordinary. If the other host lacks a file and
nothing was reported, ask about that file: `dropbox-cli filestatus <file>`.

## Launch path

Use one launch path on both hosts: Dropbox's native desktop autostart. At login
systemd turns `~/.config/autostart/dropbox.desktop` into the user unit
`app-dropbox@autostart.service`. The client recreates that file when launched, so
`dropbox-cli autostart n` alone does not durably disable it.

Two packaged units compete with it: the user unit `dropbox.service` and the system
unit `dropbox@<user>.service`. If either is enabled, it can start the client first
and the desktop one then exits. Disable both on each host:

```sh
systemctl --user disable --now dropbox.service
sudo systemctl disable --now "dropbox@$USER.service"
```

If `~/.config/autostart/dropbox.desktop` is missing, run `dropbox-cli autostart y`,
then `systemctl --user daemon-reload`.

To stop the client, stop its unit and check that nothing is left:

```sh
systemctl --user stop app-dropbox@autostart.service
pgrep -ax dropbox
```

If `pgrep` still prints a client, it was started another way. Run the disable
commands above first, because systemd can restart a client that a packaged unit
owns. If one remains after that, end it with `pkill -TERM -x dropbox` and check
again. Do not rely on `dropbox-cli stop`: it can return without an error while the
client keeps running.

To start it, and to confirm there is exactly one client:

```sh
systemctl --user start app-dropbox@autostart.service
pgrep -ax dropbox
dropbox-cli status
```

The packaged `dropbox.service` stays disabled and needs no environment drop-in: the
user manager already exports the display and the session bus to every unit.
