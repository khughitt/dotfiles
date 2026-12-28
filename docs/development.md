# Development and verification

Type: guide; document types 1.

This guide covers isolated development, test policy and documentation maintenance.

On a host enrolled in single-authority records routing, the shell launchers and
the managed `git` executable check the effective workspace with Ops policy
before starting a harness or invoking commit-producing Git commands. The global
`prepare-commit-msg` and `pre-commit` guards run alongside each repository's own
hooks. Enroll only after the Tasks and Ops policy commands on PATH, the managed
Git path, and the host-local descriptor have been verified together.

For the enrolled client, stage `bin/git` as the managed `git` and
`bin/tasks-records-route` as `tasks` ahead of the reviewed executable in
`~/.cargo/bin`. The existing test wrappers receive a failure even if that
executable disappears. Include both launchers' PATH positions, executable
identities and rollback preimages in the deployment check. Install them only
as part of the authorized records cutover. The authority uses its normal Git
executable and Tasks fences the retired records roots.
[Host setup](setup.md) covers installation; [desktop themes](desktop-themes.md)
covers the palette contract. Development commands do not authorize live setup.

## Prepare a worktree

Use a task worktree under `.worktrees/`. In a synced checkout, run
`work-link --ensure .worktrees` before `git worktree add`; lock the resulting
worktree on its host storage. Hydrate with `uv sync --frozen` inside it, using
`work-link --ensure .venv` for the synced main checkout. Never use live `setup.sh`
as worktree hydration. The lockfile determines dependencies.

## Focused checks

```sh
just test-one pytest tests/front_door_test.py -k guide_hygiene_and_docs_recipe
just test-one zsh tests/console_keymap.zsh
just test-one zsh tests/setup_and_health.zsh test_mindful_owner_skip_systemd_keeps_launcher_probe
just check-hygiene
```

`just test-one <runner> <args...>` accepts `pytest`, `zsh` and `nvim`, forwarding
arguments intact through [scripts/test-one](../scripts/test-one). Use the runner and
case that exercise the changed behavior. The setup/health, config-contract and
Noctalia-config Zsh suites also accept explicit test function names; no names retains
each script's complete case set. Prose-only edits need no invented tests.
For bootstrap, installed hooks, Noctalia or host interaction changes, also choose
an explicit affected integration check before live use. Run worktree code by its
own path; never repoint a shared launcher to test it.

The validated [.tt.toml](../.tt.toml) disables automatic broad requests for
`test` and `test-portable`. A skip starts no child and records a null
outcome: it is not a pass. Missing policy enables broad work; invalid policy fails.
Focused checks, `just check-hygiene` and `just check-code` (ShellCheck over the
Bash sources, so `shellcheck` must be installed) always run, and the pre-commit hook runs both gates. Hygiene includes format/source
syntax, links/modelines, promoted-glass consistency, generated guide regions and
private task-record checks. Known failures still need an explicit disposition.

Deliberate broad checks are `just test-full` and `TT_FORCE=1 just test-portable`.
The full test route runs Python discovery and the Zsh
scripts listed in `scripts/test-suite.py`, including nested Neovim. Supplementary
Noctalia checks are separate.
`gate` composes check/test; `verify` additionally checks actual host health. A
policy skip establishes neither a passing suite nor a healthy host.

## Public clone and CI

A standalone clone can use `just ci-hygiene`, which is local hygiene without the
private task-record check. The recipe does not turn off the glass check: that passes
when no palette has been promoted, as on a fresh CI runner, and inspects the promoted
one when the host has it. Passing does not
establish installed links, active services, GPU behavior or host health.

The Ubuntu 26.04 workflow installs ordinary command-line packages and three
hash-pinned uv/Python/Just downloads, then uses the frozen lockfile. `just ci-test`
forces source hygiene plus five Python modules: front-door, kernel-gate, and the
three niri modules for column paging, backdrop startup and dropdowns. They use
fake host APIs; no desktop starts.

[scripts/test-suite.py](../scripts/test-suite.py) requires a fresh absolute
`CI_STATE_DIR` outside the checkout and explicit installed `UV_PYTHON` for its
`ci` mode. CI isolates HOME/XDG/Git/cache/TT state and supplies an explicit child
environment. It retains source SHA, output, selected/excluded modules, JUnit
counts and phase/outer status for fourteen days, with a fifteen-minute job limit.
Empty or failed execution cannot pass.

Other Python modules, full Zsh/real Neovim integration, Noctalia/GPU/systemd/console
behavior and live configuration are outside automatic CI. CI does not provision
Noctalia/Git builds, shell/editor plugins or parsers. A clean local rehearsal is
not evidence of a hosted run.

## Hooks and documentation

Prepared project hooks retain SSH keepalive checks and push stdin. Their local
installation and workflow publication are separate operations. `ci_suite_refs`
stays empty because portable CI does not cover the full suite. The push hook
warns when local policy skips a suite with no declared remote coverage. Hosted
broad requests require `TT_FORCE=1`, including nested requests.

The pre-commit hook can send a commit whose staged paths all match `docs_paths` to a
docs gate. This checkout leaves `docs_paths` empty, because tests read configuration
and documentation, so every commit takes the normal hook route. Both routes are
recorded through the same test front door.

The hygiene gate runs the vendored `tools/ops-check` first (guide references,
conflicted copies, root sources, machine layout, adopted copies); its exceptions
live in [.ops-check.toml](../.ops-check.toml). Code follows the vendored code
organization guide with the deviations AGENTS.md Layout records.

Edit [identity.toml](../identity.toml), then run `just docs` to regenerate root
identity regions; `python3 tools/ops-docs check` detects drift. README requires
Setup, Usage, Layout, Consumers; AGENTS requires Setup, Gates, Layout, Rules.
Current subject references live in `docs/`, use document-types standard 1 and are
updated with their source behavior. State combined types where needed; protocols
include Failure. Keep new dated specs, plans, task IDs and private evidence out of
public guides. Historical material belongs in the project's records destination;
keep public runtime citations pointed at current references.
