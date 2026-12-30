# Host CPU budget and agent scopes

Type: guide; document types 1. This guide describes the shell entry points
and host policy for managed agent sessions. See [setup](setup.md) for host
installation, [host configuration](host-configuration.md) for the job governor's
units and [development](development.md) for verification.

With `HOSTKIT_AGENT_SESSIONS=1` in the host-local shell environment, the
interactive Claude, Codex, agy, pi, OpenCode and Crush commands enter the
host's configured user slice through `host-budget session`. Short aliases
use the same commands. Start a fresh shell after changing the host setting.
The enabled Codex route supplies `--no-daemon` so its local workers inherit
the scope. Existing sessions keep their current placement until relaunched.

Claude, Codex and agy started from a terminal also run behind `tint`, inside the
scope when routing is enabled, so task ids show in their project's colour. This
applies only where `tint` is on `PATH` and both standard input and output are a
terminal. A piped or redirected run, or a host without `tint`, starts the
harness directly.

Each host's policy is the `governor.toml` of its host directory. `host-budget`
reads it, and so does `host-governor`, the daemon that divides one CPU ceiling
between leased long jobs and all other agent work. Titan's source policy puts
managed sessions and burst jobs in `agents.slice` and leased jobs in
`jobs.slice`, and names `host-governor.service` as the daemon. Europa's source
policy serves burst jobs in `background.slice` with the mode's ceiling set at
launch and a default of four workers in both modes. Session routing requires a
slice with a finite CPU quota. Europa runs without a governor and grants no
leases.

The units must be installed and ready before switching policy or enabling shell
routing. A launch failure reports the missing prerequisite. The unset and zero
settings use the native launch route. Ordinary terminals remain in their
existing scopes.

The clock switches modes at 05:00 and 23:00. Titan caps governed work at 24
CPUs. While it enforces, by day one session
or burst scope may use 8 CPUs, a burst job on a loaded host gets 2 workers, and
leases may hold 8 CPUs across two jobs. By night, from 23:00, the figures are
16 CPUs, 4 workers, and 12 CPUs across four jobs. Titan's policy takes 8 CPUs
off the ceiling while an audio application (`bitwig`, `reaper` or `ardour`)
runs. The policy file carries the memory limits and a comment on every key.

Titan limits each burst job to 32 GiB of memory, without swap, in both modes. At
the limit the kernel first takes back the job's file cache. A job that still
needs more is killed whole and exits 137, with no message from `host-budget`;
it takes a lease with `--memory` instead. The limit is
set at launch, so a change reaches only new jobs, and it covers `host-budget run`
alone: managed sessions, and commands a session runs directly or with
`run --no-scope`, have no memory limit. Europa sets none.

Work aliases live in the private shell configuration. Route the Claude work
alias through the interactive `claude` command while retaining its home
selection. The Codex work aliases already use the interactive command.
Run `just drift` here to compare the installed units, policies and opt-in block
with the host's declared sources.

## Builds from a terminal

A build typed in an ordinary terminal is outside the burst slice and its limits. On a
host whose private `shell/local/<host>.env.zsh` sets `HOSTKIT_BUILD_CPUS`, without
exporting it, the interactive `just` command runs as
`host-budget run --cpus "$HOSTKIT_BUILD_CPUS" -- just ...` when one of its arguments is
`build`, `install` or `check-code`. `host-budget` lowers that count to the mode's
ceiling for one scope, so 16 on Titan gives 8 workers by day and 16 by night. Any other
call runs as usual, and so does every call when `OPS_WORKERS` is already set.
`command just build` skips the budget. There `just` is a shell function, which zsh's
`time` does not report on: use `time (just build)`.

Do not export `OPS_WORKERS` for a whole shell instead. Projects read it as a grant,
some use one worker without it, and agent sessions would inherit it.

## Jobs and leases

`host-budget run -- COMMAND...` starts a burst job at once in its own scope of
the burst slice and supplies worker and library thread limits. It is never
refused for capacity. A fresh governor snapshot lets it size the worker count
for the load at launch. Without one the default is the mode's `burst.cpus`.
The worker count is a hint, not a limit. `env` only prints the exports, so prefer `run`, and inspect
`run --dry-run -- ...` before a new heavy workload. `run --no-scope` is
explicit and only valid inside the burst slice. Read CPU capacity with
`nproc --all`: ordinary `nproc` honours `OMP_NUM_THREADS` and can report one on
a multicore machine.

A run expected to take more than about an hour holds a lease:
`host-budget lease ID --cpus N --memory SIZE`, then
`host-budget run --job ID -- COMMAND...`, and `host-budget release ID` at the
end. A lease withholds its CPUs from all other governed work for as long as it
lives. `lease` exits 75 when the request does not fit now, and 1 where no
governor enforces: on a host whose policy observes or runs no governor.
`--profile` is refused; the governor has no profiles.

`host-budget show` prints the governor's state (`enforcing`, `observing`,
`stopped`, `stale` or `ungoverned`), the mode, the capacity and its division,
and the leases. On a governed host `host-budget mode night` holds the night
mode until the next scheduled switch, which is how the host is declared free,
and `host-budget mode auto` returns to the clock. `host-budget check` validates
a policy file and needs no governor; `dotfiles-health` runs it on every host's
`governor.toml`.

Required keys and unknown keys are validated. The host file gives the values,
and the `docs/host-budget.md` of the hostkit checkout is the reference for the
commands, the policy keys, the exit codes and recovery. Thread variables plus
CPU weight prioritize responsiveness; only the slice quotas, scope ceilings and
burst memory limit are hard limits. Missing policy, slice, storage or
user-manager prerequisites fail with diagnostics; there is no silent
environment-only fallback, and a worker count is not an idle-machine promise.
Nothing here authorizes a desktop, audio-engine or host modification.

`budget.toml` in the same host directory is the policy of the grant-counting
`host-budget` that the governor replaces. The current command refuses it. It
stays linked beside `governor.toml` so that a host returned to that command
finds its policy.

Titan's policy enforces. After successful governor cleanup, the unit files
give `agents.slice` 16 CPUs and `jobs.slice` 8. In observation mode the governor
logs proposed limits, leaves the slice quotas in place and grants no leases.
New scopes launch without a CPU ceiling while observing.

`scripts/agent-session-smoke.py` reports separate limits, placement and saturation
verdicts. Run it from a shell outside `agents.slice` during the approved host
check. It samples one scope at a time and requires enough idle CPUs and slice
capacity to reach that scope's ceiling. An unqualified sample can be retaken
when the headroom is available. With the governor stopped, the smoke checks
the fallback quotas and placement and skips saturation. See
[job governor units](host-configuration.md#job-governor-units) for installation,
cleanup and reset.
