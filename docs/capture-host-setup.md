# Capture-host sudoers rules

Type: guide; document types 1.

This guide covers explicit Linux capture grants, validation and revocation.
See [host setup](setup.md) for ordinary configuration installation.

On the Linux capture host, run from the dotfiles checkout:

```sh
sudo bin/install-capture-sudoers "$(id -un)"
```

Pass the capture account's username explicitly when setting up another account.
The installer requires an existing account with a lowercase Unix username and
GNU coreutils and `visudo` (from `sudo`). These grants are host-specific, so
ordinary `setup.sh` runs do not install them.

The installer validates every generated file with `visudo -cf` before installing
any of them under `/etc/sudoers.d`, owned by root with mode `0440`. Before the
rules it installs `bin/gpu-ctl` as `/usr/local/sbin/gpu-ctl`, owned by root
with mode `0755`, so the grant never points at a missing or user-writable file:

| File | Passwordless command as root |
| --- | --- |
| `50-chvt` | `/usr/bin/chvt` (VT switching for the real-TTY capture lane) |
| `50-fb-blank` | `/usr/bin/tee /sys/class/graphics/fb0/blank` (display standby and restore) |
| `50-gpu-ctl` | `/usr/local/sbin/gpu-ctl persistence on\|off`, `fan auto`, `fan 45`–`fan 100` (GPU idle-state probes) |

The `tee` grant allows only that exact file argument. Writing `4` powers down
the display on the reference host with no compositor running; `0` restores it.
`chvt` accepts its normal arguments. None of these commands is executed by the installer.

`gpu-ctl` talks to NVML directly, so unlike `nvidia-settings` it needs no
display. Its writes act on GPU 0 and every fan it reports. `gpu-ctl status`
needs no privilege. `fan auto` hands the fans back to the card's own curve,
which stops them at idle (zero RPM). `fan N` holds them at N%, and the rule
and the helper both refuse anything below 45, the floor above the measured
stall edge that `gpu-fan-curve` uses. While `gpu-fan-curve.service` is active
(in a desktop or TTY session, since it drives NVML directly), it re-asserts
manual control within its 60 s verify, so a fan change made while the service
is running does not last. When `gpu-fan-curve.service` is stopped, a fan hold
outlives `gpu-ctl` and nothing watches temperature, so a caller that sets one
restores the previous state in an EXIT trap. `50-gpu-ctl` also pins `env_reset` for the helper, and the helper clears
its environment before loading NVML, which reads debug variables such as
`__NVML_DBG_FILE`.

Call the helper by its absolute path under sudo. `~/bin/gpu-ctl` is the
user-writable source in this checkout, it comes first on `PATH`, and it does
not match the rule: `sudo -n` refuses it, and an interactive `sudo` would ask
for a password to run it.

Re-running for the same account leaves matching files untouched; GNU
`install -C` repairs changed content, ownership, or permissions, and installs
an edited `bin/gpu-ctl` over the root copy. Running for a different account
replaces every grant with that account's rules.

Check authorization from the capture account without changing the display:

```sh
sudo -n -ll /usr/bin/chvt
sudo -n -ll /usr/bin/tee /sys/class/graphics/fb0/blank
sudo -n -ll /usr/local/sbin/gpu-ctl fan auto
/usr/local/sbin/gpu-ctl status
```

`-ll` prints the rule that matched. A working grant shows its own file on the
`Sudoers entry:` line (`/etc/sudoers.d/50-chvt`, `50-fb-blank` or `50-gpu-ctl`) and
`Options: !authenticate`. Read those two lines, not the exit status: an account that
may also run any command with a password (the usual wheel rule) gets exit 0 for every
command, and a missing or narrower grant then shows `/etc/sudoers` with no
`!authenticate`. `sudo -n -l` hides the difference. Running a command under `sudo -n`
does not test its grant either, because a cached credential lets it through.

To revoke these grants, remove `/etc/sudoers.d/50-chvt`,
`/etc/sudoers.d/50-fb-blank`, `/etc/sudoers.d/50-gpu-ctl` and
`/usr/local/sbin/gpu-ctl` as root.
