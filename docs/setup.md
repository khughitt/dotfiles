# Host setup

Type: guide; document types 1.

This guide covers installing the tracked configuration on an owner's host.
For a development worktree use [development](development.md); for system changes
use [hardening](fresh-install-hardening.md). Commands here can change live links,
packages and services. Run them deliberately from the approved main checkout.

## Prerequisites and preview

Clone the repository, inspect its manifests and run `./setup.sh --check`.
That mode reports unmet prerequisites with their fixes without installing them.
Ordinary setup reports preflight findings and continues through selected phases;
read its final failure summary rather than treating a partial setup as complete.

Shared commands come from ops, hostkit and tasks. Register the projects on
each host so setup can find them independently of checkout layout. Setup, health
and the `prism` and `walictl` launchers ask `tasks resolve`, which also knows the
checkout of a project whose records live on another host. A project this host does
not know falls back to `$WORKTREE_SCAN_ROOT/<name>`, which defaults to `~/d`; set
it on a host with a different layout. A failed lookup is an error: it stops the
setup phases that use that checkout and no others. Manifest phases need
hostkit's checkout and `python3` 3.11 or newer for `tomllib`.

Dropbox ignore marks need `attr`. On a host without `~/.dropbox` the
`dropbox-ignore` phase and the matching health checks are skipped, because no
Dropbox client is syncing the tree.

Headless Linux setup installs no font packages, and the Ubuntu list has none
because the archive packages neither font set. The Ubuntu list also omits fzf,
zoxide and lsd: Ubuntu 22.04 has no lsd, its fzf and zoxide are too old for the
shell configuration, and so is 24.04's fzf. Install them upstream; the shell starts
without them. On Ubuntu the shell and packages phases link `~/.local/bin/fd` to
`fdfind` when no `fd` is installed there or on PATH.

Graphical setup also needs the installed niri-material build, Noctalia v5 and
Prism's dependencies and sink requirements. `prism requirements` names missing
sink capabilities. Familiar and Prism dependencies are checked when their package
manifests exist. Each sibling owns its own installation instructions and source.
A public clone alone supplies configuration, not those installations or private
host state.

```sh
./setup.sh --check
./setup.sh --dry-run --link-only --headless
./setup.sh --dry-run --link-only --headless --only shell,systemd
```

`--dry-run` previews actions; inspect it before the corresponding live invocation.
`--link-only` skips both package installation and external clones.
`--no-packages` and `--no-external-clones` disable those separately.
`--headless` omits desktop setup; `--ubuntu` (`-u`) and `--macos` (`-m`) select
platform variants. This repository's primary target is Arch Linux.

### Per-host files

A new graphical host needs two tracked files, named after its `hostname`, before the
graphical-config phase. `./setup.sh --check` does not report either as missing.

- `niri/host-<hostname>.kdl`: machine-specific niri settings such as startup commands,
  GPU environment and lid switches. The phase selects it through
  `~/.local/state/niri/host.kdl` and fails without it. Start from
  [host-titan.kdl](../niri/host-titan.kdl) for a desktop or
  [host-europa.kdl](../niri/host-europa.kdl) for a laptop; the latter switches the
  built-in display off when an external one is attached.
- `kitty/<hostname>.conf`: selects the OS overrides and sets the font size. Without
  it kitty starts with neither. Start from [titan.conf](../kitty/titan.conf).

These are optional:

- `wali/<hostname>/config.toml`: setup skips its link when the file is absent.
- `hosts/<hostname>/governor.toml` and `budget.toml`: see the hostkit-policy phase below.
- `hosts/<hostname>/install.toml`: links that only this host has, in the format of the
  other manifests. The systemd phase applies it after `install-linux.toml`, and
  `dotfiles-health` checks it. The preflight asks for a Band checkout only when this file
  links out of one.

Setup creates `prism/<hostname>/` itself.

## Phases and refresh

`--only` accepts comma-separated phase names:

```text
preflight ssh-known-hosts external-clones shell graphical-config
common-config hostkit-policy systemd kitty lookout app-config
noctalia-plugins mime dropbox-ignore tmux packages
```

Without `--only`, setup runs its normal sequence. Link declarations in
[install.toml](../install.toml), [install-linux.toml](../install-linux.toml) and
[install-graphical.toml](../install-graphical.toml) are applied by `hostkit-links`;
[setup.sh](../setup.sh) and [lib](../lib/) define phase behavior.
The common and Linux manifests resolve cross-checkout links through the tasks
registry. Setup also uses registered roots for Prism's Noctalia input, Familiar's
desktop and service launchers, Ohai's notification renderer, and Wali's Zsh
helpers. Rerun the affected setup phases after updating the registry following a
move.

The ssh-known-hosts phase adds the keys of
[ssh/github-known-hosts](../ssh/github-known-hosts) that `~/.ssh/known_hosts` lacks, so
that a fresh host's unattended Git fetches over SSH work. It only appends. A github.com
entry with any other key, or a revoked entry for a tracked one, fails the phase and the
health check with its line number and fingerprint, and nothing is written. Decide from
[GitHub's published fingerprints](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints)
which side is wrong. If the line is an old key, delete that line and rerun
`./setup.sh --link-only --headless --only ssh-known-hosts`. If GitHub changed its keys,
first put the new ones in the tracked file with the date you checked them against that
page, and update the fingerprints in `tests/test_github_known_hosts.py`. The output of
`ssh-keyscan` alone does not show that a key is GitHub's.

The hostkit-policy phase links the `governor.toml` and the `budget.toml` of
`hosts/<host>/`, each when that directory has it, into `~/.config/hostkit/`,
and does nothing else. `./setup.sh --link-only --headless --only hostkit-policy`
therefore links a host's policy without touching any other installed state.
The policy's units are installed separately: see
[host configuration](host-configuration.md#job-governor-units).

For Cats, pass its checkout as `CATS_ROOT` to the shell phase
after preparing its virtual environment. Setup links the installed `cats`
command into `~/.local/bin`. Re-create the virtual environment at the new
location after a move, then rerun the shell phase with the new root.
Install `lit-walk` on `PATH` if you use its aliases.
Set `CLAUDE_SCIENCE_PLUGIN_DIR` in the private shell configuration if you
use `clp`. Pass a palette directory to `color_preview` or set
`COLORMAGE_PALETTE_DIR` to use it without an argument. For private Familiar pins, use a normalized Git `remote:` or a
unique `project:` basename to keep the same identity across checkout moves.

The linked [hostkit configuration](../hostkit/config.toml)
enables the host's worktree setup, cleanup and smoke-process rules.

```sh
./setup.sh --link-only --headless --only shell,systemd
```

The lookout phase requires its sibling checkout, Bun 1.4, Just and `attr`.
Ordinary setup runs that project's `just setup`, links its launcher and checks
`lookout --version`; link-only expects dependencies already installed. Missing
checkouts and failed installs fail the phase. `--only lookout` refreshes it alone.

For Noctalia plugins, run ordinary setup, start or reload Noctalia v5, then run
`./setup.sh --only noctalia-plugins`. This links Wali, Prism, Resource Pressure
Alert and Familiar from their owning sibling repositories. If Noctalia is running,
setup enables them through IPC; otherwise it prints the enable commands. Resource
Pressure Alert's enable ID is khughitt/resource-pressure-alert and Familiar's is
khughitt/familiar. Wali also needs `walictl` and its config link; Prism needs
`prism`; Familiar's workspace pills need `familiar` on Noctalia's `PATH`. See
[desktop themes](desktop-themes.md) for palette and context behavior.

The bar's workspace switcher is Familiar's `khughitt/familiar:workspaces` widget,
which marks workspaces whose agents need attention. Its coordinator,
`familiar-niri watch`, runs as the `familiar-attention.service` user unit, linked
by the systemd phase and started by Niri at session start; it restarts on failure
and stops with the graphical session. Inspect it with
`systemctl --user status familiar-attention` and
`journalctl --user -u familiar-attention`. Familiar's desktop attention runbook
covers its diagnosis, restarts and rollback.

## State and sync boundaries

Tracked configuration arrives with Git. Ignored files in the synced checkout can
still arrive through Dropbox; ignoring a file in Git does not make it host-local.
Generated theme output belongs under `XDG_STATE_HOME`, linked back into the
configuration. Other high-churn paths need Dropbox's ignored attribute or local
storage links: dependency environments, worktrees, build output, application
caches, Crush sessions and Familiar theme art. The declarations live in
[lib/dotfiles-setup-data.bash](../lib/dotfiles-setup-data.bash).

Whole-directory links such as niri, kitty, zathura and per-host Prism expose
application writes to the synced tree. Real config directories do not have that
property. `bin/dotfiles-health` reports unmanaged paths, misplaced generated files
and missing ignore marks; it does not fix them. Noctalia writes through output
symlinks; `noctalia msg templates-apply` renders themes after setup. Setup asks for
that render when output is empty.

`work-link` keeps worktree administration and declared environments on host
storage. Native Git-index rules and existing-index migration are covered by
[Git indexes in Dropbox](dropbox-git-index.md). Private shell fragments,
credentials and host-specific prerequisites are reproduced separately, never
copied into tracked docs.

### API keys

An exported key reaches far more than its tool: niri's session imports the login
shell's environment into every user service, Codex writes it into its shell
snapshots, and `claude -p` bills `ANTHROPIC_API_KEY` in place of the subscription
sign-in. Keys therefore live in `~/.config/keys/`, one file per key, on each host
and outside Dropbox, and [`with-key`](../bin/with-key) hands them to one command:

```sh
with-key --set OPENROUTER_API_KEY        # hidden prompt, or a pipe
with-key --list                          # names only
with-key OPENROUTER_API_KEY -- forge …   # only this command gets the key
with-key ANTHROPIC_API_KEY=ANTHROPIC_API_KEY_PERSONAL -- …
```

`NAME=ENTRY` picks between accounts that share a variable name. A missing or empty
entry stops before the command runs. Names are upper case. The command also keeps
whatever its caller exported. The `crush` shell function asks for its own key, inside
the agent scope and after the workspace check.
The files are plain text readable by your user, so an unattended job needs no unlock;
they are not protection from a process running as you.

Private shell fragments export only the free lookup keys `NCBI_API_KEY`,
`ADS_DEV_KEY` and `OPENALEX_API_KEY`. Run `with-key --set` on each host before
removing an export: the fragments are shared through Dropbox and the store is not.
`--set` refuses a store that leads into Dropbox.

## Services and Git policy

`./setup.sh --link-only --headless --only systemd --enable-user-timers` enables
the selected maintenance timers, including Dropbox flux marking, the kernel
gate nudge, and `systemd-failed-watch.timer` (which polls failed user units
every five minutes and sends one critical desktop notification per failure
episode, recording notified episodes under
`${XDG_STATE_HOME:-~/.local/state}/dotfiles/systemd-failed-watch.json`; on an
existing host without the `~/bin/systemd-failed-watch` link from `install.toml`,
include `common-config` or `shell` too, such as
`./setup.sh --link-only --headless --only shell,systemd --enable-user-timers`).
It does **not** enable every linked unit. Mindful owns its runtime
installer, six launcher links and rendered web/backup units; dotfiles setup does
not recreate donor links. Use its [runtime rollout guide](https://github.com/mindful-dev/v6/blob/main/docs/guide/local-deployment.md)
and preview the reviewed candidate's installer before applying it. Installing
files, starting web and enabling backup are separate operations.
`dropbox-stall-watch.timer` reports files that Dropbox has
[stopped syncing](dropbox-git-index.md#when-files-stop-syncing). Setup links it but never enables
it; on each host with a Dropbox client, run
`systemctl --user enable --now dropbox-stall-watch.timer`.
Git-index retention and convergence timers are also linked but never enabled by
setup. Convergence requires its separately approved rollout after retention;
health reports prepared state and rejects enabled convergence without working
retention. Health does not claim that indexes converged.

On titan, `hosts/titan/install.toml` links the units of Band's daily upkeep report and the
`band` command. Setup never enables `band-upkeep.timer`: the report also needs a permission
file on the host, which its own guide describes.

The same file links `tool-cache-clean.timer`, also enabled by hand. Every Sunday it
ages Python bytecode and Go build output under `/mnt/ssd2/cache` after ten days and
runs the npm, yay and uv cache cleaners. The uv step comes last and waits up to an
hour for running uv processes to finish. A step that fails stops the run: the later
ones are skipped until the next Sunday, so after a failure notice read
`journalctl --user -u tool-cache-clean` and start the service again.

The task-records publish, backup and pack timers are linked the same way and are
enabled by hand on the host their units name. On that host, health fails when
`records-pack.timer` is not enabled and active, its last run failed, the records
repository holds more than 6,700 loose objects, or its `gc.pruneExpire` is not
`never`. Set that before enabling the timer, as the Tasks guide describes under
[packing the records repository](https://github.com/khughitt/tasks/blob/main/docs/records-sync.md#pack-the-records-repository).

The overlay repository holds the private task records of linked projects. It lives in
`/mnt/ssd/overlay` on the same host, outside Dropbox. `overlay-publish.timer`,
`overlay-backup.timer` and a daily `overlay-pack.timer` look after it the same way. The
first two read `overlay-push.toml` and `overlay-backup.toml` in `~/.config/tasks`. All
three are enabled by hand, after setting the overlay's `gc.pruneExpire` to `never`. Health
does not check them, but `systemd-failed-watch` reports a run that fails.

The base link manifest installs the registered ops checkout's `ops-policy` and
`gh` wrapper in `~/.local/bin`. Keep that directory ahead of the real `gh` on
PATH. The wrapper needs the real CLI's `gh auth token --no-refresh` for agent
writes. The shared Git config uses Git 2.56 config-declared `pre-commit`,
`pre-merge-commit`, `prepare-commit-msg`, `commit-msg` and `pre-push` hooks
alongside each repository's own hooks. The kit uses Relay to identify agent sessions and Tasks and Lore to resolve their policy.
Install the kit launchers and dependencies on each host before activating the
shared Git config. In a fresh clone, use `git hook list` with each event to check
the registrations and `command -v gh` to check which CLI is first on PATH.

The app-config phase generates the host-local `~/.gitconfig-synced` include.
It matches the physical synced root and registered linked worktrees, disabling
implicit ref packing with `gc.packRefs=false` and
`maintenance.pack-refs.enabled=false`. Other maintenance stays enabled. Loose
refs cost disk/enumeration work; explicit packing commands bypass these defaults.
Health checks the generated policy without repairing it. A root move requires
regeneration from the approved main checkout:

```sh
python3 lib/git-packing-policy.py write "$HOME" "$(pwd -P)"
python3 lib/git-packing-policy.py check "$HOME" "$(pwd -P)"
```

The helper refuses unmarked files, symlinks and directories at its destination;
inspect existing user data before resolving a refusal. Local/worktree overrides
remain untouched. Another HOME or GIT_CONFIG_GLOBAL can bypass the include even
when health passes. Retention detects observed packed state but retains a final
race window; consult its owning project's synced Git state runbook for recovery.
This is a host operation, including when only the source policy changed.

Health warns when a Git `objects/maintenance.lock` in an immediate child
repository of the synced root is over an hour old. It reports the local age
and loose-object count. The lock can silently block automatic maintenance,
and the peer host's state is unknown from this check. Leave the lock in place
until you coordinate maintenance. Use a single writer to create a pack, verify
that same pack on both hosts, prune the redundant loose objects separately,
then decide whether to remove the lock. Deleting it can resume automatic
packing and pruning before the peer has the pack.

Capture sudoers installation is separate: see [capture setup](capture-host-setup.md).
Agent session routing is separate: see [host CPU budget](host-budget.md).

## Verification and recovery

Run `bin/dotfiles-layout-check` and `bin/dotfiles-health` after the authorized
installation. `--skip-systemd` on health keeps the Mindful installation/launcher probe but
omits its runtime inspector and other systemd queries; it is not full host
verification. Installed Mindful state delegates to the exact home launcher using
`mindful runtime check --json` when service checks are enabled. Resolve each
reported prerequisite or phase failure before claiming
setup complete. Inspect an existing file before replacing it with a link; retain
needed local contents outside the tracked tree. Restore the prior link/config
and service state if the selected refresh fails. Do not run this installer from
a development worktree or point installed launchers at one.
