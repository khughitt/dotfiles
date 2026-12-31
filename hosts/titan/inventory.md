# Inventory — titan

Current persistent settings and their restoration procedures, using
`hosts/inventory-entry.md`. `tests/test_host_inventory.py` requires each setting
to have every template field and two-way coverage through the Source index below.
See [host configuration](../../docs/host-configuration.md) for inspection,
installation and experiments. Historical sweep/results and trials are privately
preserved in ops’s private records, where this inventory was kept before it moved here.

## Coverage and limits

Values and provenance retain each entry’s Observed date; they are observations,
not fresh live verification. Kernel source citations use tag v7.2, the basis of the
observed kernel. Unknown previous values remain unknown. Before any experiment,
capture effective and persistent inputs through
[Running an experiment](../../docs/host-configuration.md#running-an-experiment).
Each entry states its own restoration validation; a service-class trial does not
validate kernel, boot, device or other classes.

## Source index

| Source | Settings |
| --- | --- |
| /etc/default/grub | Kernel command line additions |
| /etc/docker/daemon.json | Docker data root and runtime |
| /etc/environment | BLAS thread limits |
| /etc/fstab | Mount options → Core dump storage |
| /etc/kernel-gate.conf | kernel-gate hook and configuration |
| /etc/mkinitcpio.conf | Initramfs modules and hooks |
| /etc/nvidia/nvidia-application-profiles-rc.d/50-limit-free-buffer-pool-in-wayland-compositors.json | NVIDIA application profile |
| /etc/pacman.d/hooks/65-kernel-headers-sync.hook | kernel-gate hook and configuration |
| /etc/sysctl.d/90-generic-tuning.conf | Swappiness → NMI watchdog → Kernel pointer restriction |
| /etc/sysctl.d/95-titan-tuning.conf | Dirty writeback thresholds |
| /etc/sysctl.d/96-titan-inotify.conf | inotify watch limit |
| /etc/systemd/coredump.conf.d/50-titan.conf | Core dump storage |
| /etc/systemd/system/archlinux-keyring-wkd-sync.timer.d/50-titan.conf | System timer schedules (outside quiet hours) |
| /etc/systemd/system/audio-latency.service | CPU frequency governor → Transparent hugepages |
| /etc/systemd/system/audio-latency.timer | CPU frequency governor → Transparent hugepages |
| /etc/systemd/system/fstrim.timer.d/50-titan.conf | System timer schedules (outside quiet hours) |
| /etc/systemd/system/gpu-fan-curve.service | GPU fan curve service |
| /etc/systemd/system/logrotate.timer.d/50-titan.conf | System timer schedules (outside quiet hours) |
| /etc/systemd/system/man-db.timer.d/50-titan.conf | System timer schedules (outside quiet hours) |
| /etc/systemd/system/multi-user.target.wants/docker.service | Docker data root and runtime |
| /etc/systemd/system/multi-user.target.wants/gpu-fan-curve.service | GPU fan curve service |
| /etc/systemd/system/paccache.timer.d/50-titan.conf | System timer schedules (outside quiet hours) |
| /etc/systemd/system/plocate-updatedb.timer.d/50-titan.conf | System timer schedules (outside quiet hours) |
| /etc/systemd/system/shadow.timer.d/50-titan.conf | System timer schedules (outside quiet hours) |
| /etc/systemd/system/timers.target.wants/fstrim.timer | Periodic TRIM |
| /etc/systemd/system/timers.target.wants/paccache.timer | Package cache cleanup timer |
| /etc/systemd/system/systemd-coredump@.service.d/50-titan.conf | Core dump storage |
| /etc/systemd/system/systemd-tmpfiles-clean.timer.d/50-titan.conf | System timer schedules (outside quiet hours) |
| /etc/systemd/zram-generator.conf | Compressed swap (zram0) |
| /etc/tmpfiles.d/ssd3-tmp.conf | TMPDIR ageing |
| /etc/udev/rules.d/90-audio-usb-nosuspend.rules | USB audio autosuspend (PreSonus 194f:0109) |
| /usr/local/bin/gpu-fan-curve | GPU fan curve service |
| /usr/local/bin/kernel-gate | kernel-gate hook and configuration |
| ~/.config/hostkit/governor.toml | Job governor and agent CPU ceilings |
| ~/.config/systemd/user/agents.slice | Job governor and agent CPU ceilings |
| ~/.config/systemd/user/atoms-recertify.service | atoms-recertify timer |
| ~/.config/systemd/user/atoms-recertify.timer | atoms-recertify timer |
| ~/.config/systemd/user/dropbox.service.d/override.conf | Dropbox user service environment |
| ~/.config/systemd/user/default.target.wants/host-governor.service | Job governor and agent CPU ceilings |
| ~/.config/systemd/user/host-governor.service | Job governor and agent CPU ceilings |
| ~/.config/systemd/user/jobs.slice | Job governor and agent CPU ceilings |
| ~/.config/systemd/user/mindful-backup.timer.d/50-titan.conf | User timer schedules (outside quiet hours) |
| ~/.config/systemd/user/niri.service.d/stop-timeout.conf | niri stop timeout |
| ~/.config/systemd/user/obs-spend-baseline.timer.d/50-titan.conf | User timer schedules (outside quiet hours) |
| ~/.config/systemd/user/overlay-backup.timer.d/50-titan.conf | User timer schedules (outside quiet hours) |
| ~/.config/systemd/user/overlay-pack.timer.d/50-titan.conf | User timer schedules (outside quiet hours) |
| ~/.config/systemd/user/records-backup.timer.d/50-titan.conf | User timer schedules (outside quiet hours) |
| ~/.config/systemd/user/session-archive-capture.timer.d/50-titan.conf | User timer schedules (outside quiet hours) |
| ~/.config/systemd/user/session-archive-replicate.timer.d/50-titan.conf | User timer schedules (outside quiet hours) |
| ~/.config/systemd/user/timers.target.wants/atoms-recertify.timer | atoms-recertify timer |
| ~/.config/systemd/user/tool-cache-clean.timer.d/50-titan.conf | User timer schedules (outside quiet hours) |
| ~/.config/systemd/user/wali-phone-sync.timer.d/50-titan.conf | User timer schedules (outside quiet hours) |
| ~/.local/bin/atoms-recertify | atoms-recertify timer |
| /proc/sys/kernel/sched_rt_runtime_us | Realtime scheduling budget |
| /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor | CPU frequency governor |
| /sys/kernel/mm/transparent_hugepage/enabled | Transparent hugepages |
| /etc/security/limits.d/99-realtime-privileges.conf | Realtime privileges |
| /usr/lib/sysctl.d/10-arch.conf | Virtual memory map count |

## Settings

### TMPDIR ageing

- **Scope:** system
- **Observed:** 2026-12-17
- **Installed path:** `/etc/tmpfiles.d/ssd3-tmp.conf`
- **Effective value:** `e /mnt/ssd3/tmp - - - 10d`: a daily run deletes what was not created or changed for ten days (the mount is `noatime`, so reading a file does not keep it); the directory's owner and mode are left alone, and a missing directory is not created
- **Inspect:** `systemd-tmpfiles --cat-config | grep ssd3/tmp`
- **Mechanism:** `systemd-tmpfiles-clean.timer` starts `systemd-tmpfiles-clean.service` daily, which runs `systemd-tmpfiles --clean` as root over every `tmpfiles.d` file
- **Winning source:** `/etc/tmpfiles.d/ssd3-tmp.conf` is the only source naming the path
- **Purpose:** `shell/local/titan.env.zsh` points TMPDIR at `/mnt/ssd3/tmp`, which no packaged rule ages; root is needed because a user-run cleaner fails with exit 73 on directories that test fixtures sealed read-only and on root-owned container output
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `hosts/titan/etc/tmpfiles.d/ssd3-tmp.conf`
- **Installed matches source:** n/a — not yet installed when this entry was written; check with `just drift`
- **Persistence:** service-managed — read at every daily run; nothing to reload
- **Previous value:** the same ten-day policy run by a user unit, `ssd3-tmp-clean.timer`, retired 2026-12-17
- **Vendor default:** none for this path; `/tmp` uses `q /tmp 1777 root root 10d` (`/usr/lib/tmpfiles.d/tmp.conf`, systemd 262.2-1)
- **Restore:** (1) `sudo rm /etc/tmpfiles.d/ssd3-tmp.conf` stops the ageing from the next run; (2) readback: the `Inspect` command prints nothing; deleted files do not come back; no reboot needed
- **Validation:** not validated — procedure written, not run

### Dirty writeback thresholds

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** `/etc/sysctl.d/95-titan-tuning.conf`
- **Effective value:** `vm.dirty_bytes = 2147483648`, `vm.dirty_background_bytes = 1073741824`; the ratio forms `vm.dirty_ratio` and `vm.dirty_background_ratio` both read `0`
- **Inspect:** `sysctl -n vm.dirty_bytes vm.dirty_background_bytes vm.dirty_ratio vm.dirty_background_ratio`
- **Mechanism:** `systemd-sysctl.service` applies `/etc/sysctl.d/*.conf` at boot (`ExecStart=/usr/lib/systemd/systemd-sysctl`, no drop-ins)
- **Winning source:** `/etc/sysctl.d/95-titan-tuning.conf` is the only source of either key (`/usr/lib/systemd/systemd-sysctl --cat-config`, lines 139–144); nothing lower in precedence sets them
- **Purpose:** bound HDD-flush stalls on a 125 GiB machine, where the 20 % default would allow ~25 GiB of dirty pages (comment in the file; standalone README §B1)
- **Confidence:** traced — the two forms are coupled: setting a byte value makes its ratio read 0 and vice versa (`mm/page-writeback.c` lines 486–516), so this entry is the pair
- **Package owner:** none
- **Tracked source:** `hosts/titan/etc/sysctl.d/95-titan-tuning.conf`
- **Installed matches source:** yes — `just drift` 2026-09-12
- **Persistence:** service-managed — the file is the persistent input, re-applied at every boot by `systemd-sysctl.service`; a runtime `sysctl -w` lasts until the next boot only
- **Previous value:** unknown — nothing captured the live values before the standalone script first ran; the kernel default (below) is the only candidate
- **Vendor default:** `dirty_ratio = 20`, `dirty_background_ratio = 10`, `dirty_bytes = 0`, `dirty_background_bytes = 0` — `mm/page-writeback.c` v7.2 lines 75, 92, 81, 98 (the byte forms start at 0, meaning disabled)
- **Restore:** (1) `sudo rm /etc/sysctl.d/95-titan-tuning.conf` (or edit out the two lines) removes the persistent input; (2) that alone leaves the live pair unchanged — restore the ratio representation, which is the default's active form: `sudo sysctl -w vm.dirty_background_ratio=10 vm.dirty_ratio=20`, in that order; (3) readback: `sysctl -n vm.dirty_bytes vm.dirty_background_bytes` both `0`, `vm.dirty_ratio` `20`, `vm.dirty_background_ratio` `10`; no reboot needed. Prerequisite for any future experiment: capture all four values first, since restoring one form zeroes the other
- **Validation:** not validated — procedure written, not run

### Swappiness

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** `/etc/sysctl.d/90-generic-tuning.conf`
- **Effective value:** `vm.swappiness = 100`
- **Inspect:** `sysctl -n vm.swappiness`
- **Mechanism:** `systemd-sysctl.service` applies `/etc/sysctl.d/*.conf` at boot
- **Winning source:** `/etc/sysctl.d/90-generic-tuning.conf` line 3 (`--cat-config` line 133); no other source sets the key
- **Purpose:** pair with the zram swap device, where swapping is cheap (standalone README §A4/§A5 rationale); no comment in the file itself
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `hosts/titan/etc/sysctl.d/90-generic-tuning.conf`
- **Installed matches source:** yes — `just drift` 2026-09-12
- **Persistence:** service-managed — re-applied at every boot; `sysctl -w` is runtime-only
- **Previous value:** unknown — not captured before the script ran
- **Vendor default:** `60` — `mm/vmscan.c` v7.2 line 199 (`int vm_swappiness = 60;`)
- **Restore:** (1) remove the line from the file (the file also carries two other settings; remove only this line); (2) `sudo sysctl -w vm.swappiness=60`; (3) readback `sysctl -n vm.swappiness` → `60`; no reboot needed
- **Validation:** not validated — procedure written, not run

### NMI watchdog

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** `/etc/sysctl.d/90-generic-tuning.conf`
- **Effective value:** `kernel.nmi_watchdog = 0`
- **Inspect:** `sysctl -n kernel.nmi_watchdog`
- **Mechanism:** `systemd-sysctl.service` applies `/etc/sysctl.d/*.conf` at boot
- **Winning source:** `/etc/sysctl.d/90-generic-tuning.conf` line 2 (`--cat-config` line 132); no other source sets the key
- **Purpose:** free the hardlockup detector's reserved performance counter and its periodic interrupt (standalone README §A3); no comment in the file
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `hosts/titan/etc/sysctl.d/90-generic-tuning.conf`
- **Installed matches source:** yes — `just drift` 2026-09-12
- **Persistence:** service-managed — re-applied at every boot; `sysctl -w` is runtime-only
- **Previous value:** unknown — not captured before the script ran
- **Vendor default:** `1` — `kernel/watchdog.c` v7.2 lines 38–48: `WATCHDOG_HARDLOCKUP_DEFAULT` is 1 when `CONFIG_HARDLOCKUP_DETECTOR` is set, and this kernel sets it (`zcat /proc/config.gz`: `CONFIG_HARDLOCKUP_DETECTOR=y`, `CONFIG_HARDLOCKUP_DETECTOR_PERF=y`)
- **Restore:** (1) remove the line from the file; (2) `sudo sysctl -w kernel.nmi_watchdog=1`; (3) readback `sysctl -n kernel.nmi_watchdog` → `1`; no reboot needed
- **Validation:** not validated — procedure written, not run

### Kernel pointer restriction

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** `/etc/sysctl.d/90-generic-tuning.conf`
- **Effective value:** `kernel.kptr_restrict = 2`
- **Inspect:** `sysctl -n kernel.kptr_restrict`
- **Mechanism:** `systemd-sysctl.service` applies `/etc/sysctl.d/*.conf` at boot
- **Winning source:** `/etc/sysctl.d/90-generic-tuning.conf` line 7 (`--cat-config` line 137); checked 2026-09-12: no file under `/usr/lib/sysctl.d/` sets the key, so there is no lower-precedence value to fall back to
- **Purpose:** hide kernel addresses from every reader, root included; the file's own comment records the trade-off (drop to 1 if a kernel profiler is installed and its symbols come back as bare hex)
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `hosts/titan/etc/sysctl.d/90-generic-tuning.conf`
- **Installed matches source:** yes — `just drift` 2026-09-12
- **Persistence:** service-managed — re-applied at every boot; `sysctl -w` is runtime-only
- **Previous value:** unknown — not captured before the script ran, and no overridden source records one
- **Vendor default:** `0` — `lib/vsprintf.c` v7.2 line 852 (`int kptr_restrict __read_mostly;`, zero-initialised); no Arch config option or `/usr/lib/sysctl.d` file changes it
- **Restore:** (1) remove the line and its comment from the file; (2) `sudo sysctl -w kernel.kptr_restrict=0`; (3) readback `sysctl -n kernel.kptr_restrict` → `0`; no reboot needed. This restores the distribution baseline, not a known previous state
- **Validation:** not validated — procedure written, not run

### Compressed swap (zram0)

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** `/etc/systemd/zram-generator.conf`
- **Effective value:** `/dev/zram0`, zstd, 16 GiB, active as swap at priority 100 with 0 B used
- **Inspect:** `zramctl --output NAME,ALGORITHM,DISKSIZE,MOUNTPOINT`; `swapon --show`; `systemctl is-active systemd-zram-setup@zram0.service`
- **Mechanism:** `zram-generator` (a systemd generator, `/usr/lib/systemd/system-generators/zram-generator`) reads the file at boot and instantiates `systemd-zram-setup@zram0.service`, whose `ExecStart` creates and enables the device
- **Winning source:** `/etc/systemd/zram-generator.conf` (`[zram0]`, `zram-size = 16384`, `compression-algorithm = zstd`); the generator also reads `/usr/lib/systemd/zram-generator.conf`, `/run/systemd/zram-generator.conf`, and `*.conf.d/` under each, none of which exist here (checked 2026-09-12), and the kernel command line carries no `systemd.zram` option
- **Purpose:** compressed swap that makes `vm.swappiness = 100` cheap (standalone README §A4; dotfiles `docs/fresh-install-hardening.md` §zram)
- **Confidence:** traced
- **Package owner:** none (the generator is `zram-generator 1.2.1-1`)
- **Tracked source:** `systemd/zram-generator.conf`, installed by its hardening doc; not listed in `adopted.toml`
- **Installed matches source:** yes — `cmp` 2026-09-12 against the dotfiles copy
- **Persistence:** boot-generated — the unit exists only because the generator ran at boot; removing the file changes nothing until the next boot or an explicit stop
- **Previous value:** no zram device — the generator creates none without a config file; evidence is the generator's documented behaviour, not a capture
- **Vendor default:** no device — zram-generator 1.2.1-1 ships no configuration file and its manual states "the default configuration doesn't specify any devices" (`zram-generator.conf(5)`, Configuration Directories and Precedence)
- **Restore:** (1) `sudo rm /etc/systemd/zram-generator.conf` (in dotfiles terms: stop installing it); (2) the live device stays until `sudo systemctl stop systemd-zram-setup@zram0.service`, which swaps off and destroys it — only with enough free RAM to absorb whatever is swapped (`swapon --show` USED); (3) readback `swapon --show` without `/dev/zram0`, `zramctl` empty; the next boot regenerates nothing from the absent file
- **Validation:** not validated — procedure written, not run

### USB audio autosuspend (PreSonus 194f:0109)

- **Scope:** device
- **Observed:** 2026-09-12
- **Installed path:** `/etc/udev/rules.d/90-audio-usb-nosuspend.rules`
- **Effective value:** `/sys/bus/usb/devices/1-2/power/control = on` for the Studio 24c (idVendor 194f, idProduct 0109)
- **Inspect:** `for d in /sys/bus/usb/devices/*; do [ -f $d/idVendor ] && [ "$(cat $d/idVendor)" = 194f ] && cat $d/power/control; done`
- **Mechanism:** udev rule on `ACTION=="add"` for the matching USB device writes `power/control=on`; applied at coldplug during boot and again whenever the device is (re)plugged
- **Winning source:** `/etc/udev/rules.d/90-audio-usb-nosuspend.rules`; the packaged `/usr/lib/udev/rules.d/60-autosuspend.rules` only sets `auto` when hwdb marks a device `ID_AUTOSUSPEND=1`, and hwdb has no entry for this device (`udevadm info -q property` shows none)
- **Purpose:** keep the audio interface from USB-autosuspending (comment in the rule; standalone README §B6)
- **Confidence:** traced — with the qualification that the kernel's own default for this device is already `on` (below), so the rule pins a value rather than changing one; whether anything else would flip it to `auto` without the rule is unverified
- **Package owner:** none
- **Tracked source:** `hosts/titan/etc/udev/rules.d/90-audio-usb-nosuspend.rules`
- **Installed matches source:** yes — `just drift` 2026-09-12
- **Persistence:** service-managed — udev re-applies the rule at every boot coldplug and device add; a runtime write to `power/control` lasts until the next add event
- **Previous value:** unknown — not captured before the rule was installed
- **Vendor default:** `on` — the USB core forbids autosuspend for every new non-hub device (`drivers/usb/core/hub.c` v7.2 lines 2668–2671, `usb_disable_autosuspend(udev)`), and `snd-usb-audio` never enables it (`sound/usb/card.c` v7.2 line 1139 enables it only when undoing a quirk); the other non-hub USB devices on this host read `on` too, except the webcam that hwdb marks
- **Restore:** (1) `sudo rm /etc/udev/rules.d/90-audio-usb-nosuspend.rules`; (2) `sudo udevadm control --reload`; (3) the live value persists until the device is re-added — `sudo udevadm trigger --action=add --subsystem-match=usb --attr-match=idVendor=194f` re-runs the add rules, or replug; (4) readback via Inspect, expected `on` (the kernel default); no reboot needed
- **Validation:** not validated — procedure written, not run

### BLAS thread limits

- **Scope:** user
- **Observed:** 2026-09-12
- **Installed path:** `/etc/environment`, the block between `# >>> system-tuning:blas-threads >>>` and `# <<< system-tuning:blas-threads <<<`
- **Effective value:** `OMP_NUM_THREADS=1`, `OPENBLAS_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, `NUMEXPR_NUM_THREADS=1` in this login session
- **Inspect:** `printenv OMP_NUM_THREADS OPENBLAS_NUM_THREADS MKL_NUM_THREADS NUMEXPR_NUM_THREADS` in a fresh login shell
- **Mechanism:** `pam_env` reads `/etc/environment` at session open, so every PAM session (login, greetd, ssh, sudo -i) starts with the four variables set. `/etc/environment.d/` is a different mechanism with narrower scope — the systemd user manager only, not PAM sessions — and is not a tidier home for this block
- **Winning source:** the block in `/etc/environment`; dotfiles `shell/local/titan.zsh` once exported `OPENBLAS_NUM_THREADS=16` over it and now carries that line commented out, so nothing overrides the block at shell level
- **Purpose:** default every process to single-threaded BLAS so parallel Python jobs do not each spawn 32 threads; explicit parallelism owns the cores (standalone README §A2). GNU `nproc` honours `OMP_NUM_THREADS`, so it prints 1 in these sessions; `nproc --all` gives the CPU count. Inside `host-budget run` a job's own values replace these (docs/host-configuration.md)
- **Confidence:** traced for this session; other session types were not sampled
- **Package owner:** `pam 1.7.2-2` owns the file (reported `[modified]`); the block is unowned
- **Tracked source:** `hosts/titan/blocks/environment-blas-threads.conf` (the block only; the rest of the file is not tracked)
- **Installed matches source:** yes — `just drift` 2026-09-12 (block comparison)
- **Persistence:** login-scoped — takes effect at the next PAM session; existing sessions keep whatever they started with
- **Previous value:** variables unset — the installed file outside the block is pam's comment header only, so nothing set them before; evidence is the file, not a capture
- **Vendor default:** variables unset — pam ships `/etc/environment` as the comment header the installed copy still carries; the `pam 1.7.2-2` archive is not in the package cache, so this is read from the installed header rather than compared byte-for-byte (`pacman -Sw pam` would fetch it)
- **Restore:** (1) delete the block, markers included, from `/etc/environment` with an editor (`sudoedit /etc/environment`), leaving the header; (2) log out and in; (3) readback via Inspect: all four unset; no reboot needed
- **Validation:** not validated — procedure written, not run

### Kernel command line additions

- **Scope:** boot
- **Observed:** 2026-12-28 (first traced 2026-09-12)
- **Installed path:** `/etc/default/grub`, `GRUB_CMDLINE_LINUX_DEFAULT`
- **Effective value:** `/proc/cmdline` carries `btusb.enable_autosuspend=0 pcie_aspm=off nvme_core.default_ps_max_latency_us=0` after `quiet`; runtime readbacks: `/sys/module/nvme_core/parameters/default_ps_max_latency_us` = `0`, `/sys/module/btusb/parameters/enable_autosuspend` = `N`
- **Inspect:** `cat /proc/cmdline`; `cat /sys/module/nvme_core/parameters/default_ps_max_latency_us /sys/module/btusb/parameters/enable_autosuspend`
- **Mechanism:** boot-generated — `grub-mkconfig -o /boot/grub/grub.cfg` reads `/etc/default/grub` into the menu entries; GRUB 2.14 is the boot loader in use (`bootctl status`: no systemd-boot, no loader entries, EFI variable `GRUB-NEW` first in boot order)
- **Winning source:** `/etc/default/grub` line 6; `GRUB_CMDLINE_LINUX` is empty and `/etc/grub.d/40_custom` adds only a Windows chainload entry
- **Purpose:** the standalone README's "already configured correctly" list: `pcie_aspm=off` and `btusb.enable_autosuspend=0` as audio-dropout fixes, `nvme_core.default_ps_max_latency_us=0` to keep the DRAM-less NVMe out of deep power states
- **Confidence:** partial — two of the three parameters have a runtime readback that confirms them; `pcie_aspm=off` has none reachable unprivileged (`/sys/module/pcie_aspm/parameters/policy` still reads `[default]` when ASPM is globally off, and `lspci -vv`'s `LnkCtl: ASPM Disabled` lines need root)
- **Package owner:** `grub 2:2.16-1` (reported `[modified]`); the boot loader installed on the EFI partition still reports 2.14
- **Tracked source:** none — the boot file is not adopted; this entry records the delta
- **Installed matches source:** n/a
- **Persistence:** boot-generated — changes to `/etc/default/grub` take effect only after regeneration and a reboot; the running command line is fixed for the boot
- **Previous value:** the line also carried `ipv6.disable=1`, since at least 2026-03-08 and with no recorded purpose. The user removed it on 2026-10-02, and `/proc/sys/net/ipv6` has existed since a later boot (first checked 2026-11-21); putting the word back in step 1 of Restore turns IPv6 off again. Before the first local edit, `GRUB_CMDLINE_LINUX_DEFAULT="loglevel=3 quiet"` — the edited file keeps that line commented out directly beneath the live one, which is how the Arch package ships it; not a capture
- **Vendor default:** `"loglevel=3 quiet"` — read from the commented line in the installed file; the `grub 2:2.16-1` archive is not in the package cache, so not confirmed byte-for-byte (`pacman -Sw grub` would fetch it; then `tar -xOf … etc/default/grub | diff - /etc/default/grub`)
- **Restore:** (1) `sudoedit /etc/default/grub`, set `GRUB_CMDLINE_LINUX_DEFAULT="loglevel=3 quiet"`; (2) `sudo grub-mkconfig -o /boot/grub/grub.cfg` (the host's own generator; `sudo grep -c 'pcie_aspm=off' /boot/grub/grub.cfg` → `0` confirms the file); (3) reboot, explicitly arranged; (4) readback `cat /proc/cmdline` without the three parameters. Per parameter: any one can be removed alone in step 1
- **Validation:** not validated — procedure written, not run

### Initramfs modules and hooks

- **Scope:** boot
- **Observed:** 2026-12-21 (first traced 2026-09-12)
- **Installed path:** `/etc/mkinitcpio.conf`
- **Effective value:** `MODULES=(nvidia nvidia_modeset nvidia_uvm nvidia_drm)`; `HOOKS=(base systemd autodetect microcode modconf kms keyboard sd-vconsole block filesystems fsck)`
- **Inspect:** `grep -E '^(MODULES|HOOKS)=' /etc/mkinitcpio.conf`; `lsinitcpio -a /boot/initramfs-linux.img | grep -A6 '^Modules'` shows what the built image carries (the image is root-only); `journalctl -b -u systemd-vconsole-setup` shows the early-boot and real-root console setup
- **Mechanism:** boot-generated — `mkinitcpio -P` (run by the `mkinitcpio` pacman hooks on every kernel or driver install) builds `/boot/initramfs-linux.img` from the file and `/etc/mkinitcpio.d/linux.preset`
- **Winning source:** `/etc/mkinitcpio.conf`; the preset is the stock one written by the package's install script
- **Purpose:** early KMS for the NVIDIA open driver (the four modules loaded from the initramfs before the display manager); `sd-vconsole` sets the console keymap and font under the `systemd` hook
- **Confidence:** traced for the delta; post-reboot readback 2026-12-21 (read-only, boot of 05:05 EST after the 04:55 image rebuild): `HOOKS` and `MODULES` as above. The real-root `systemd-vconsole-setup` loaded `KEYMAP=us-tmux` with no loadkeys error. The initramfs run failed with `cannot open include file /usr/share/kbd/keymaps/i386/qwerty/us.map`, and every `mkinitcpio` build has printed the matching `ERROR: file not found` since at least 2026-12-05. That comes from the absolute include in `kbd/us-tmux.map`, not from dropping `keymap`: `sd-vconsole` copies the literal path, and the host ships `us.map.gz`. The tracked map now includes `us.map` by name; it was installed and the images rebuilt on 2026-12-24, and neither boot since (2026-12-25 and 2026-12-27) logs the include error or a loadkeys failure in the initramfs run. The user accepted the journal as the post-reboot check; the console was not exercised on a VT
- **Package owner:** `mkinitcpio 42.2-1` (reported `[modified]`)
- **Tracked source:** none — not adopted; this entry records the delta
- **Installed matches source:** n/a
- **Persistence:** boot-generated — a change takes effect at the next image build and reboot
- **Previous value:** `HOOKS` carried `keymap` between `keyboard` and `sd-vconsole` (observed 2026-09-12 and 2026-10-02), a leftover from before `sd-vconsole` covered it. The user approved dropping it and deleting `/etc/mkinitcpio.conf.pacnew` (which made the same change upstream) on 2026-10-02; the file's mtime is 2026-10-02 11:53 EDT and the `.pacnew` is gone, but no record says who ran the edit. No capture of the historical `MODULES` exists: `MODULES=()` is the vendor value read from that `.pacnew` on 2026-09-12
- **Vendor default:** `MODULES=()`; `HOOKS=(base systemd autodetect microcode modconf kms keyboard sd-vconsole block filesystems fsck)` — the `mkinitcpio 42-1` `.pacnew` read on 2026-09-12; `HOOKS` now matches it
- **Restore:** (1) `sudoedit /etc/mkinitcpio.conf`, set `MODULES=()`; (2) `sudo mkinitcpio -P`; (3) reboot, explicitly arranged; (4) readback `lsinitcpio -a /boot/initramfs-linux.img` without the nvidia modules. Removing early KMS changes when the display driver binds; do it only with a fallback image at hand (`initramfs-linux-fallback.img` is rebuilt by the same command). To put `keymap` back, insert it after `keyboard` in step 1
- **Validation:** not validated — procedure written, not run

### Mount options

- **Scope:** system
- **Observed:** 2026-12-28 (first traced 2026-09-12)
- **Installed path:** `/etc/fstab`
- **Effective value:** `/` `rw,noatime`; `/mnt/ssd`, `/mnt/ssd2`, `/mnt/ssd3`, `/data`, `/mnt/hmcl`, `/mnt/backup`, `/mnt/storage` all `rw,noatime,data=ordered` with `nofail,x-systemd.device-timeout=5s` in the file; `/mnt/arch-old` `rw,relatime,nofail,x-systemd.device-timeout=5s` with `pass=0` (dead drive, deliberate per the file's comment); `/boot/efi` stock vfat options; seven bind mounts put the core dump directory, obs state and the agent session stores on `/mnt/ssd2`, each `bind,nofail` and tied to that mount with `x-systemd.requires-mounts-for=/mnt/ssd2`
- **Inspect:** `findmnt -rn -o OPTIONS TARGET` per mount; `grep -v '^#' /etc/fstab | grep .`
- **Mechanism:** boot-generated — `systemd-fstab-generator` turns each line into a `.mount` unit at boot and on `daemon-reload`
- **Winning source:** `/etc/fstab`; no `.mount` units exist under `/etc/systemd/system`
- **Purpose:** `noatime` to avoid access-time writes (standalone README's storage notes); `data=ordered` is ext4's default written out explicitly; `nofail` with a 5 s device timeout so a missing data drive does not block boot; the binds keep growing stores off the root disk
- **Confidence:** traced
- **Package owner:** `filesystem 2025.10.12-1` (reported `[modified]`; the package ships an empty template)
- **Tracked source:** none — not adopted; the file names partitions by UUID, which the publication boundary keeps out of this repository
- **Installed matches source:** n/a
- **Persistence:** boot-generated — the units regenerate at boot and on `systemctl daemon-reload`; a live remount is separate
- **Previous value:** unknown — the file has been hand-maintained since installation (the two `fstab.bak-coredump-*` copies beside it, from December, hold earlier hand-edited versions, not an original)
- **Vendor default:** an empty options column means `defaults` = `rw,suid,dev,exec,auto,nouser,async,relatime` (`mount(8)`); the `filesystem` package ships `/etc/fstab` with no entries
- **Restore:** per mount: (1) `sudoedit /etc/fstab`, replace `noatime` with `relatime` (or drop the option); (2) `sudo systemctl daemon-reload`; (3) `sudo mount -o remount TARGET` — `noatime`/`relatime` accept remount, `data=` does not (needs an unmount or reboot); (4) readback `findmnt -rn -o OPTIONS TARGET`. `nofail` and `x-systemd.device-timeout` only matter at the next boot. Per bind mount: (1) stop whatever writes to the target; (2) `sudo umount TARGET`, which uncovers the directory beneath it on the root disk; (3) `sudo rsync -a SOURCE/ TARGET/`, after checking that the root disk has room; (4) `sudoedit /etc/fstab`, delete the line, then `sudo systemctl daemon-reload`; (5) readback `findmnt TARGET` prints nothing. The core dump bind has its own entry
- **Validation:** not validated — procedure written, not run

### Core dump storage

- **Scope:** system
- **Observed:** 2026-12-28
- **Installed path:** `/etc/systemd/coredump.conf.d/50-titan.conf`, `/etc/systemd/system/systemd-coredump@.service.d/50-titan.conf`, and one bind line in `/etc/fstab`
- **Effective value:** `/mnt/ssd2/coredump` bind-mounted on `/var/lib/systemd/coredump`; `ProcessSizeMax=16G`, `ExternalSizeMax=16G`, `MaxUse=32G`, `KeepFree=40G`; dumps expire after two weeks; the dump service has no `RequiresMountsFor=` on the store
- **Inspect:** `findmnt /var/lib/systemd/coredump; systemd-analyze cat-config systemd/coredump.conf | grep '^[A-Z]'; systemctl show systemd-coredump@x.service -p RequiresMountsFor; du -sh /var/lib/systemd/coredump`
- **Mechanism:** the kernel pipes each crash to `systemd-coredump` (`kernel.core_pattern`), which reads the drop-in per dump, stores the compressed dump and removes old ones beyond `MaxUse=` or `KeepFree=`; `systemd-tmpfiles-clean.timer` applies the expiry daily; `systemd-fstab-generator` creates the bind mount; the service drop-in replaces the packaged `StateDirectory=` with `ReadWritePaths=`, because `StateDirectory=` would make the mount a requirement of every dump service
- **Winning source:** `/etc/systemd/coredump.conf.d/50-titan.conf` over the all-commented `/etc/systemd/coredump.conf`; `core_pattern` from `/usr/lib/sysctl.d/50-coredump.conf`; the expiry from `/usr/lib/tmpfiles.d/systemd.conf`
- **Purpose:** keep dumps off the root disk and allow more than the stock 4 GiB, with limits stated; when `/mnt/ssd2` is not mounted, the service drop-in lets dumps go to the root disk, where `KeepFree=` protects it; without that drop-in a crash would leave neither a dump nor a journal entry. Dumps stored on the root disk meanwhile are hidden once the mount returns: `coredumpctl` calls them missing, and neither the limits nor the expiry reaches them, so up to 32G can stay on `/`. To see them, bind-mount `/` on an empty directory (`sudo mount --bind / DIR`) and look in `DIR/var/lib/systemd/coredump`. A process whose own core limit is 0 leaves only a journal entry; `sudo` sets that limit on what it starts
- **Confidence:** traced; installed 2026-12-28, when test crashes were stored and readable both without the mount and with it
- **Package owner:** none
- **Tracked source:** `hosts/titan/etc/systemd/system/systemd-coredump@.service.d/50-titan.conf` and `hosts/titan/etc/systemd/coredump.conf.d/50-titan.conf`; the fstab line is not adopted (see Mount options)
- **Installed matches source:** yes (`just drift`, 2026-12-28)
- **Persistence:** service-managed — `coredump.conf.d` is read for every dump; the unit drop-in and the fstab line take effect at `daemon-reload`; the mount returns at boot
- **Previous value:** no drop-ins and no bind mount: dumps on the root disk under the vendor defaults, 3.4 GiB stored on 2026-12-22
- **Vendor default:** `ProcessSizeMax=32G`, `ExternalSizeMax=32G`, `MaxUse=` 10 % and `KeepFree=` 15 % of the disk, each capped at 4 GiB (`coredump.conf(5)`, systemd 262.3-1)
- **Restore:** (1) `sudo umount /var/lib/systemd/coredump`; (2) `sudoedit /etc/fstab`, delete the `/mnt/ssd2/coredump` line; (3) `sudo rm /etc/systemd/coredump.conf.d/50-titan.conf /etc/systemd/system/systemd-coredump@.service.d/50-titan.conf`, then `sudo systemctl daemon-reload`; (4) readback: `findmnt /var/lib/systemd/coredump` prints nothing. Dumps stay in `/mnt/ssd2/coredump`, where nothing expires them; delete them or move them back. No reboot needed
- **Validation:** not validated — procedure written, not run

### Docker data root and runtime

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** `/etc/docker/daemon.json`
- **Effective value:** `data-root` `/var/lib/mindful/data` (a symlink to `/mnt/ssd2/mindful-docker/data`, on the Crucial P2), `storage-driver` `overlay2`, an `nvidia` runtime pointing at `nvidia-container-runtime`; `docker info` reports `DockerRootDir=/mnt/ssd2/mindful-docker/data`, driver `overlay2`
- **Inspect:** `docker info --format '{{.DockerRootDir}} {{.Driver}}'`; `readlink -f /var/lib/mindful/data`
- **Mechanism:** `dockerd` reads the file at start; `docker.service` is enabled (`/etc/systemd/system/multi-user.target.wants/docker.service`) with no drop-ins
- **Winning source:** `/etc/docker/daemon.json`; `docker.service` passes no conflicting flags (`FragmentPath=/usr/lib/systemd/system/docker.service`, `DropInPaths=` empty)
- **Purpose:** keep container storage for the mindful stack off the root filesystem (the path name and dotfiles `systemd/user/mindful-docker.service`); the NVIDIA runtime is for GPU containers
- **Confidence:** traced; the reason the data root sits on the DRAM-less P2 rather than the ADATA the README recommends for scratch is unrecorded
- **Package owner:** none (`docker 1:29.8.0-1` ships no `daemon.json`)
- **Tracked source:** `hosts/titan/etc/docker/daemon.json`
- **Installed matches source:** yes — `just drift` 2026-12-24
- **Persistence:** service-managed — read at daemon start; the enablement symlink persists across boots
- **Previous value:** unknown — no earlier copy exists
- **Vendor default:** no file — `dockerd` then uses `/var/lib/docker`, driver auto-selected (`overlay2` on ext4), no extra runtimes (`dockerd` documentation)
- **Restore:** (1) `sudo rm /etc/docker/daemon.json`; (2) `sudo systemctl restart docker.service` — every container and image under the custom root becomes invisible to the daemon until the root is set back, so stop the mindful stack first; (3) readback `docker info --format '{{.DockerRootDir}}'` → `/var/lib/docker`. To disable the service instead: `sudo systemctl disable --now docker.service`, readback `systemctl is-enabled docker.service` → `disabled`
- **Validation:** not validated — procedure written, not run

### NVIDIA application profile

- **Scope:** user
- **Observed:** 2026-09-12
- **Installed path:** `/etc/nvidia/nvidia-application-profiles-rc.d/50-limit-free-buffer-pool-in-wayland-compositors.json`
- **Effective value:** for processes named `niri`, profile "Limit Free Buffer Pool On Wayland Compositors" sets `GLVidHeapReuseRatio = 0`
- **Inspect:** `cat` the file; consumption: `grep -c 'libnvidia-glcore\|libnvidia-eglcore' /proc/$(pgrep -x niri)/maps` → 6 (the libraries that read profiles are mapped into the running compositor)
- **Mechanism:** the NVIDIA GL/EGL libraries read `/etc/nvidia/nvidia-application-profiles-rc.d/*` at process start and apply matching profiles per process
- **Winning source:** this file; the driver's own profile file `/usr/share/nvidia/nvidia-application-profiles-615.71.09-rc` carries no rule for `niri`
- **Purpose:** cap the per-process video-memory reuse pool the driver keeps for a Wayland compositor (driver key documentation: "the maximum percentage of video memory OpenGL will hold in a per-process pool for later reuse"); the recipe is the `material` project's `docs/wiki/Nvidia.md`
- **Confidence:** partial — the file is read by the mapped libraries, but whether the profile matched and applied is not observable from outside the process; the driver offers no readback of an applied profile
- **Package owner:** none (`nvidia-utils 615.71.09-1` ships the directory's sibling under `/usr/share`)
- **Tracked source:** none; adoption filed as `material-87217c` (the wiki documents writing it by hand)
- **Installed matches source:** n/a — the wiki's JSON is the only reference and matches the installed file's content on 2026-09-12
- **Persistence:** login-scoped — applied at each compositor start; the file persists
- **Previous value:** no profile for `niri` — the directory did not exist before the wiki's recipe created it (the wiki says so)
- **Vendor default:** `GLVidHeapReuseRatio` unset for `niri` — the driver's shipped `nvidia-application-profiles-615.71.09-rc` has no rule for that process name
- **Restore:** (1) `sudo rm /etc/nvidia/nvidia-application-profiles-rc.d/50-limit-free-buffer-pool-in-wayland-compositors.json`; (2) the running compositor keeps its profile — the change takes effect at the next `niri` start, i.e. next login; (3) readback: the file absent, and no direct runtime readback exists
- **Validation:** not validated — procedure written, not run

### kernel-gate hook and configuration

- **Scope:** system
- **Observed:** 2026-12-28 (first traced 2026-09-12)
- **Installed path:** `/etc/pacman.d/hooks/65-kernel-headers-sync.hook`, `/etc/kernel-gate.conf`, `/usr/local/bin/kernel-gate`
- **Effective value:** a PostTransaction hook on `linux` and `linux-headers` runs `/usr/local/bin/kernel-gate check-sync`; `/etc/kernel-gate.conf` sets `ATOMS_REPO` to the registered atoms checkout, the root `tasks resolve atoms` reports
- **Inspect:** `cat /etc/pacman.d/hooks/65-kernel-headers-sync.hook /etc/kernel-gate.conf`; `cmp /usr/local/bin/kernel-gate ~/d/dotfiles/bin/kernel-gate`
- **Mechanism:** pacman runs the hook after any transaction touching the two packages; the executable reads the conf
- **Winning source:** the three installed files; `IgnorePkg` in `/etc/pacman.conf` holds the kernel packages (owned local configuration)
- **Purpose:** keep `linux` and `linux-headers` at the same version so DKMS modules build (hook comment); gate kernel upgrades behind the atoms durability certification (dotfiles `docs/fresh-install-hardening.md` §kernel gate)
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `pacman/hooks/65-kernel-headers-sync.hook`, `pacman/kernel-gate.conf`, `bin/kernel-gate`, installed by the hardening doc's `install` lines
- **Installed matches source:** hook yes; conf yes, it equals what `scripts/render-kernel-gate-config` prints, and `dotfiles-health` checks that; executable yes (all by `cmp`, 2026-12-28); none is listed in `adopted.toml`
- **Persistence:** service-managed — files persist; the hook runs per transaction
- **Previous value:** no hook, no conf, no executable — dotfiles installs all three; evidence is the hardening doc, not a capture
- **Vendor default:** none of the three files exist (`pacman` ships no hooks under `/etc/pacman.d/hooks`)
- **Restore:** (1) `sudo rm /etc/pacman.d/hooks/65-kernel-headers-sync.hook /etc/kernel-gate.conf /usr/local/bin/kernel-gate`; (2) nothing to reload — pacman reads hooks per transaction; (3) readback `ls /etc/pacman.d/hooks/` empty. `IgnorePkg` stays in `/etc/pacman.conf` and is a separate change
- **Validation:** not validated — procedure written, not run

### GPU fan curve service

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** `/etc/systemd/system/gpu-fan-curve.service`, `/usr/local/bin/gpu-fan-curve`, enabled via `/etc/systemd/system/multi-user.target.wants/gpu-fan-curve.service`
- **Effective value:** `enabled`, `active`
- **Inspect:** `systemctl is-enabled gpu-fan-curve.service; systemctl is-active gpu-fan-curve.service`; `cmp /etc/systemd/system/gpu-fan-curve.service ~/d/dotfiles/systemd/system/gpu-fan-curve.service; cmp /usr/local/bin/gpu-fan-curve ~/d/dotfiles/bin/gpu-fan-curve`
- **Mechanism:** a local system unit started at boot by `multi-user.target`
- **Winning source:** the local unit file; no vendor unit of that name exists, so `systemd-delta` has nothing to compare
- **Purpose:** drive the RTX 3070's fan curve (dotfiles `docs/fresh-install-hardening.md`, the `gpu-fan-curve` section)
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `systemd/system/gpu-fan-curve.service` and `bin/gpu-fan-curve`
- **Installed matches source:** yes — both `cmp` byte-identical 2026-09-12
- **Persistence:** service-managed — enabled at boot; stopping it lasts until the next boot
- **Previous value:** no service — dotfiles installs it; not a capture
- **Vendor default:** no such unit
- **Restore:** (1) `sudo systemctl disable --now gpu-fan-curve.service`; (2) `sudo rm /etc/systemd/system/gpu-fan-curve.service /usr/local/bin/gpu-fan-curve`; (3) `sudo systemctl daemon-reload`; (4) readback `systemctl cat gpu-fan-curve.service` → "No files found". Fan control then falls back to the driver's own curve
- **Validation:** not validated — procedure written, not run

### Periodic TRIM

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** `/etc/systemd/system/timers.target.wants/fstrim.timer` (symlink to the packaged unit)
- **Effective value:** `fstrim.timer` `enabled`, `active`, `OnCalendar=weekly`
- **Inspect:** `systemctl is-enabled fstrim.timer; systemctl is-active fstrim.timer; systemctl cat fstrim.timer | grep OnCalendar`
- **Mechanism:** enablement — the `.wants` symlink pulls the packaged timer into `timers.target` at boot
- **Winning source:** the symlink for enablement; schedule overridden by `/etc/systemd/system/fstrim.timer.d/50-titan.conf` (see System timer schedules (outside quiet hours)) once installed; the base unit itself is `util-linux 2.42.3-1`'s, unmodified
- **Purpose:** weekly discard on the four SSDs (standalone README §A1)
- **Confidence:** traced
- **Package owner:** `util-linux 2.42.3-1` owns the unit; the symlink is unowned
- **Tracked source:** none — an enablement, recorded here only
- **Installed matches source:** n/a
- **Persistence:** service-managed — the symlink persists; the timer re-arms at boot
- **Previous value:** disabled — no preset file under `/usr/lib/systemd/system-preset/` names `fstrim`, so the package leaves it disabled; not a capture
- **Vendor default:** disabled (no preset entry)
- **Restore:** (1) `sudo systemctl disable --now fstrim.timer`; (2) readback `systemctl is-enabled fstrim.timer` → `disabled`; no reboot needed
- **Validation:** not validated — procedure written, not run

### Package cache cleanup timer

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** `/etc/systemd/system/timers.target.wants/paccache.timer` (symlink to the packaged unit)
- **Effective value:** `paccache.timer` `enabled`, `active`, `OnCalendar=weekly`, running `/usr/bin/paccache -r`
- **Inspect:** `systemctl is-enabled paccache.timer; systemctl is-active paccache.timer; systemctl cat paccache.service | grep ExecStart`
- **Mechanism:** enablement — the `.wants` symlink pulls the packaged timer into `timers.target`
- **Winning source:** the symlink for enablement; schedule overridden by `/etc/systemd/system/paccache.timer.d/50-titan.conf` (see System timer schedules (outside quiet hours)) once installed; the base unit is `pacman-contrib 1.13.1-1`'s, unmodified
- **Purpose:** keep the package cache to three versions per package (standalone README §B5). Side effect that matters to this inventory: it is why the `grub`, `sudo`, and `pam` archives were not in the cache when their vendor defaults were sought
- **Confidence:** traced
- **Package owner:** `pacman-contrib 1.13.1-1` owns the unit; the symlink is unowned
- **Tracked source:** none — an enablement, recorded here only
- **Installed matches source:** n/a
- **Persistence:** service-managed
- **Previous value:** disabled (no preset entry); not a capture
- **Vendor default:** disabled (no preset entry)
- **Restore:** (1) `sudo systemctl disable --now paccache.timer`; (2) readback `systemctl is-enabled paccache.timer` → `disabled`
- **Validation:** not validated — procedure written, not run

### Dropbox user service environment

- **Scope:** user
- **Observed:** 2026-12-28 (first traced 2026-09-12)
- **Installed path:** `~/.config/systemd/user/dropbox.service.d/override.conf`
- **Effective value:** `Environment=DISPLAY=:0 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus` on `dropbox.service` (`systemctl --user show -p Environment`), a unit that is `disabled` and `inactive`: nothing runs with these values
- **Inspect:** `systemctl --user show -p DropInPaths -p Environment -p ActiveState dropbox.service`; `systemctl --user show -p ActiveState -p DropInPaths app-dropbox@autostart.service` for the unit that does run the client
- **Mechanism:** a user-manager drop-in extending the packaged `/usr/lib/systemd/user/dropbox.service`; applied when the unit is loaded
- **Winning source:** the drop-in (`DropInPaths` lists only it)
- **Purpose:** give the Dropbox client a display and a session bus so its tray and notifications work under the compositor; no comment in the file. Obsolete: the client runs from the desktop autostart unit `app-dropbox@autostart.service` (`docs/dropbox-git-index.md`), and the user manager already exports the same two values to every unit
- **Confidence:** partial — purpose inferred from the variables
- **Package owner:** none (`dropbox` ships the unit, not the drop-in)
- **Tracked source:** none, and not to be adopted: the override affects only the disabled packaged unit, so its removal (Restore) is the cleanup
- **Installed matches source:** n/a
- **Persistence:** the file persists, and would apply again if `dropbox.service` were enabled or started
- **Previous value:** no drop-in; not a capture
- **Vendor default:** no drop-in — the packaged unit sets no environment
- **Restore:** (1) `rm ~/.config/systemd/user/dropbox.service.d/override.conf && rmdir ~/.config/systemd/user/dropbox.service.d`; (2) `systemctl --user daemon-reload`; (3) no restart is needed while the packaged unit stays inactive; (4) readback `systemctl --user show -p Environment dropbox.service` → empty
- **Validation:** not validated — procedure written, not run

### atoms-recertify timer

- **Scope:** user
- **Observed:** 2026-12-27 (first traced 2026-09-12)
- **Installed path:** `~/.config/systemd/user/atoms-recertify.timer`, `~/.config/systemd/user/atoms-recertify.service`, enabled via `~/.config/systemd/user/timers.target.wants/atoms-recertify.timer`; the script `~/.local/bin/atoms-recertify`
- **Effective value:** timer `enabled`, `active`, `OnActiveSec=5min`, `OnUnitInactiveSec=6h`; the service orders `After=host-governor.service` and runs the script as a oneshot at `Nice=10`, `IOSchedulingClass=idle`, no timeout; the script takes a `host-budget` lease (`atoms-recertify`, 8 CPUs, `20G`) and runs `tools.certify run` under `host-budget run --job atoms-recertify` in `jobs.slice` with `--jobs "$OPS_WORKERS"`, exiting 0 quietly on lease exit 75 so the 6 h timer retries and releasing the lease on completion or exit
- **Inspect:** `systemctl --user cat atoms-recertify.timer atoms-recertify.service`; `systemctl --user is-active atoms-recertify.timer`
- **Mechanism:** user-manager timer and oneshot service, both regular files (not links) under the user unit directory; the certification sweep runs in transient `job-atoms-recertify.scope` under `jobs.slice` via `host-budget`
- **Winning source:** the two unit files and `~/.local/bin/atoms-recertify`
- **Purpose:** after a kernel upgrade, recertify the atoms A8 durability tuple in the background within the host CPU/memory budget and leave a review branch (the script's header, `docs/host-budget.md`, the atoms `docs/certification/README.md`)
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `hosts/titan/systemd/user/atoms-recertify.timer`, `hosts/titan/systemd/user/atoms-recertify.service`, `hosts/titan/bin/atoms-recertify`
- **Installed matches source:** n/a — tracked script and service updated for `host-budget` lease; not yet installed when this entry was written; check with `just drift`
- **Persistence:** service-managed — enabled in the user manager; re-armed at each user-manager start
- **Previous value:** no units — installed 2026-08-30 per the script header; not a capture
- **Vendor default:** no such units
- **Restore:** (1) `systemctl --user disable --now atoms-recertify.timer`; (2) `rm ~/.config/systemd/user/atoms-recertify.timer ~/.config/systemd/user/atoms-recertify.service`; (3) `systemctl --user daemon-reload`; (4) readback `systemctl --user cat atoms-recertify.timer` → "No files found"
- **Validation:** not validated — procedure written, not run

### niri stop timeout

- **Scope:** user
- **Observed:** 2026-09-12
- **Installed path:** `~/.config/systemd/user/niri.service.d/stop-timeout.conf` (symlink to the dotfiles source)
- **Effective value:** `TimeoutStopSec=10s` on `niri.service` (`TimeoutStopUSec=10s`)
- **Inspect:** `systemctl --user show -p TimeoutStopUSec niri.service`; `systemctl --user cat niri.service | grep '^# '`
- **Mechanism:** a user-manager drop-in extending the packaged `/usr/lib/systemd/user/niri.service`
- **Winning source:** the drop-in; the packaged unit sets no stop timeout, so the manager default applied before
- **Purpose:** bound how long logout waits for the compositor to exit; no comment in the file
- **Confidence:** partial — purpose inferred
- **Package owner:** none
- **Tracked source:** `systemd/user/niri.service.d/stop-timeout.conf`
- **Installed matches source:** yes — the installed path is a symlink to it (2026-09-12)
- **Persistence:** service-managed — read at unit load; a change needs `daemon-reload`, and applies to the next stop
- **Previous value:** the user manager's `DefaultTimeoutStopSec` (`systemctl --user show -p DefaultTimeoutStopUSec`, 1min 30s unless `/etc/systemd/user.conf` changes it — it is unmodified); not a capture
- **Vendor default:** unset in the packaged unit → the manager default, 90 s (`systemd-user.conf(5)`)
- **Restore:** (1) `rm ~/.config/systemd/user/niri.service.d/stop-timeout.conf` (in dotfiles terms: stop linking it); (2) `systemctl --user daemon-reload`; (3) readback `systemctl --user show -p TimeoutStopUSec niri.service` → `1min 30s`
- **Validation:** not validated — procedure written, not run

### CPU frequency governor

- **Scope:** system
- **Observed:** 2026-12-28
- **Installed path:** `/etc/systemd/system/audio-latency.service` and `audio-latency.timer`; the timer is enabled
- **Effective value:** `performance` on all 32 CPUs from 16:00 to 22:00 local time (read back at 20:00) and `schedutil` otherwise (the 22:00 switch not yet read back); driver `acpi-cpufreq`
- **Inspect:** `systemctl list-timers audio-latency.timer; journalctl -u audio-latency.service -n 5; cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_driver; cat /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor | sort | uniq -c`
- **Mechanism:** a timer starts a oneshot unit 30 seconds after boot, at 16:00 and at 22:00; the unit loads `acpi-cpufreq`, reads the clock and writes the governor for that hour to every policy
- **Winning source:** `/etc/systemd/system/audio-latency.service`; it overrides the kernel's build default, and no `cpupower` unit, udev rule or tmpfiles entry writes `scaling_governor`
- **Purpose:** realtime audio over idle power: with `schedutil`, a heavy Bitwig project was busy for a median of 14.9 ms of each 21.3 ms cycle and the interface logged about 28 errors a minute (2026-11-09), while a light project logged almost none, so the headroom goes to clock speed. The effect of the governor itself was never measured. The user chose the hours on 2026-12-28, as the time audio work is most likely. Cost: within them the CPU does not clock down when lightly loaded, so it draws more power and runs warmer; audio work outside them gets the defaults
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `hosts/titan/etc/systemd/system/audio-latency.service` and `audio-latency.timer`
- **Installed matches source:** yes — `just drift` 2026-12-28
- **Persistence:** service-managed — applied at every boot and at 16:00 and 22:00; a runtime write lasts until the next of these
- **Previous value:** `schedutil` (the kernel default), apart from runtime trials of `performance` from 2026-10-02 and 2026-11-21 that each ended at a reboot
- **Vendor default:** `schedutil` — `CONFIG_CPU_FREQ_DEFAULT_GOV_SCHEDUTIL=y` in `linux 7.3.6-arch1-1`
- **Restore:** (1) `sudo systemctl disable --now audio-latency.timer`; (2) between 16:00 and 22:00, put the defaults back with `echo schedutil | sudo tee /sys/devices/system/cpu/cpufreq/policy*/scaling_governor` and `echo always | sudo tee /sys/kernel/mm/transparent_hugepage/enabled`, or reboot after step 3; outside those hours the last run left them; (3) delete `audio-latency.service` and `audio-latency.timer` from `/etc/systemd/system`, then `sudo systemctl daemon-reload`; (4) readback via Inspect: 32 `schedutil`. The units also own Transparent hugepages, so this restores both
- **Validation:** not validated — procedure written, not run

### Transparent hugepages

- **Scope:** system
- **Observed:** 2026-12-28
- **Installed path:** `/etc/systemd/system/audio-latency.service` and `audio-latency.timer`; the timer is enabled
- **Effective value:** `enabled` = `[madvise]` from 16:00 to 22:00 local time (read back at 20:00) and `[always]` otherwise (the 22:00 switch not yet read back); `defrag` = `[madvise]`, the kernel default, throughout
- **Inspect:** `cat /sys/kernel/mm/transparent_hugepage/enabled /sys/kernel/mm/transparent_hugepage/defrag`
- **Mechanism:** the same timer and oneshot unit write `enabled`; nothing writes `defrag`
- **Winning source:** `/etc/systemd/system/audio-latency.service`; it overrides the kernel's build default for `enabled`, and nothing else writes either file
- **Purpose:** keep the kernel from building hugepages inside programs that never asked for them, audio ones included. A precaution, not a measured cause of dropouts. NumPy asks for hugepages itself, so large arrays keep them; `defrag` stays at its default because changing it would slow only the programs that ask
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `hosts/titan/etc/systemd/system/audio-latency.service` and `audio-latency.timer`
- **Installed matches source:** yes — `just drift` 2026-12-28
- **Persistence:** service-managed — applied at every boot and at 16:00 and 22:00; a runtime write lasts until the next of these
- **Previous value:** `always` / `madvise` (the kernel defaults), apart from the same runtime trials as the governor, which used `madvise` / `defer`
- **Vendor default:** `always` / `madvise` — `CONFIG_TRANSPARENT_HUGEPAGE_ALWAYS=y` in `linux 7.3.6-arch1-1`, and `mm/huge_memory.c` v7.2 line 68
- **Restore:** as for CPU frequency governor, which shares the units; readback `[always]` and `[madvise]`; running programs keep the pages they have
- **Validation:** not validated — procedure written, not run

### Realtime scheduling budget

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** none
- **Effective value:** `kernel.sched_rt_runtime_us = 1000000`, `kernel.sched_rt_period_us = 1000000`
- **Inspect:** `sysctl -n kernel.sched_rt_runtime_us kernel.sched_rt_period_us`
- **Mechanism:** kernel compiled defaults; no sysctl source sets either key (`/usr/lib/systemd/systemd-sysctl --cat-config`)
- **Winning source:** `kernel/sched/rt.c` v7.2 lines 18 and 24: `int sysctl_sched_rt_period = 1000000;` and `int sysctl_sched_rt_runtime = 1000000;`
- **Purpose:** not a local setting. The discovery report first classified it as an unresolved deviation because older documentation quotes a 950000 µs runtime default; that default no longer applies
- **Confidence:** traced
- **Package owner:** n/a (kernel)
- **Tracked source:** none
- **Installed matches source:** n/a
- **Persistence:** runtime-only — boot defaults
- **Previous value:** same — never changed locally
- **Vendor default:** `1000000` / `1000000` — `kernel/sched/rt.c` v7.2 lines 18, 24
- **Restore:** none required — no local input
- **Validation:** not validated — no restoration exists to validate

### Realtime privileges

- **Scope:** user
- **Observed:** 2026-09-12
- **Installed path:** `/etc/security/limits.d/99-realtime-privileges.conf` (package file, unmodified); the local input is the `realtime` group membership in `/etc/group`
- **Effective value:** `@realtime - rtprio 98`, `@realtime - memlock unlimited`, `@realtime - nice -11`; this login has `ulimit -r` `98` and `ulimit -l` `unlimited`; `id -nG` includes `realtime`
- **Inspect:** `id -nG | tr ' ' '\n' | grep -x realtime`; `ulimit -r -l` in a login shell; `pacman -Qkk realtime-privileges`
- **Mechanism:** `pam_limits` applies the package's limits file to members of the `realtime` group at session open
- **Winning source:** the package file for the limits; group membership for who gets them
- **Purpose:** realtime scheduling and locked memory for PipeWire and the DAW (standalone README, "already configured correctly")
- **Confidence:** traced
- **Package owner:** `realtime-privileges 5-1`, `0 altered files`
- **Tracked source:** none needed — package-owned; the membership is an account-database change recorded here by `id -nG` only
- **Installed matches source:** yes — `pacman -Qkk realtime-privileges` 2026-09-12
- **Persistence:** login-scoped — limits apply at the next session for members of the group
- **Previous value:** not a member of `realtime`; date unknown; not a capture
- **Vendor default:** the package installs the limits file but adds nobody to the group
- **Restore:** (1) `sudo gpasswd -d "$USER" realtime`; (2) log out and in; (3) readback `ulimit -r` → `0`, `id -nG` without `realtime`. Removing the package instead: `sudo pacman -R realtime-privileges`
- **Validation:** not validated — procedure written, not run

### Virtual memory map count

- **Scope:** system
- **Observed:** 2026-09-12
- **Installed path:** `/usr/lib/sysctl.d/10-arch.conf` (package file)
- **Effective value:** `vm.max_map_count = 1048576`
- **Inspect:** `sysctl -n vm.max_map_count`; `/usr/lib/systemd/systemd-sysctl --cat-config | grep -n max_map_count`
- **Mechanism:** `systemd-sysctl.service` applies the package's sysctl file at boot
- **Winning source:** `/usr/lib/sysctl.d/10-arch.conf` line 8, owned by `filesystem 2025.10.12-1`; no `/etc/sysctl.d` file overrides it
- **Purpose:** the distribution's raised default (the file cites the Arch news item on increasing `vm.max_map_count`)
- **Confidence:** traced
- **Package owner:** `filesystem 2025.10.12-1`
- **Tracked source:** none needed — package-owned, unmodified
- **Installed matches source:** yes — package file, not reported modified
- **Persistence:** service-managed — re-applied at every boot by the package file
- **Previous value:** same — never changed locally
- **Vendor default:** `1048576` from the distribution; the kernel's own default is `65530` (`DEFAULT_MAX_MAP_COUNT` in `include/linux/mm.h`), which the distribution file overrides on purpose
- **Restore:** none required — no local input
- **Validation:** not validated — no restoration exists to validate

### inotify watch limit

- **Scope:** system
- **Observed:** 2026-12-28
- **Installed path:** `/etc/sysctl.d/96-titan-inotify.conf`
- **Effective value:** `fs.inotify.max_user_watches = 2097152`
- **Inspect:** `sysctl -n fs.inotify.max_user_watches`
- **Mechanism:** `systemd-sysctl.service` applies `/etc/sysctl.d/*.conf` at boot
- **Winning source:** `/etc/sysctl.d/96-titan-inotify.conf`, over `fs.inotify.max_user_watches = 524288` in `/usr/lib/sysctl.d/10-arch.conf`
- **Purpose:** Dropbox holds one watch per directory in its tree, ignored ones included. At the packaged limit it held 523,850 watches on 2026-09-14, stayed in Starting, and the user's systemd manager was refused watches of its own. The user chose 2097152 that day, and Dropbox then reached Up to date
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `hosts/titan/etc/sysctl.d/96-titan-inotify.conf`
- **Installed matches source:** yes — `just drift` 2026-12-28
- **Persistence:** service-managed — re-applied at every boot; a runtime `sysctl -w` lasts until the next boot only
- **Previous value:** `1048576` for part of 2026-09-14, set in `95-titan-tuning.conf`; `524288` before that
- **Vendor default:** `524288` — `/usr/lib/sysctl.d/10-arch.conf`
- **Restore:** (1) `sudo rm /etc/sysctl.d/96-titan-inotify.conf`; (2) `sudo sysctl -w fs.inotify.max_user_watches=524288`; (3) readback via Inspect; no reboot needed. Dropbox stops syncing properly once its tree needs more watches than the limit
- **Validation:** not validated — procedure written, not run

### Job governor and agent CPU ceilings

- **Scope:** user
- **Observed:** 2026-12-28
- **Installed path:** `~/.config/systemd/user/agents.slice`, `~/.config/systemd/user/jobs.slice`, `~/.config/systemd/user/host-governor.service` (enabled for `default.target`), and the policy `~/.config/hostkit/governor.toml`
- **Effective value:** the service is `enabled` and `active`; it moves the slices' `CPUQuota=` as jobs come and go, reading 2400% for `agents.slice` and 800% for `jobs.slice` when observed. Both slices have `CPUWeight=30`
- **Inspect:** `systemctl --user is-active host-governor.service; systemctl --user show agents.slice jobs.slice -p Id -p CPUQuotaPerSecUSec -p CPUWeight; host-budget check`
- **Mechanism:** `host-governor`, a user daemon from hostkit, sets the quotas at run time from the policy; the unit files' own quotas (1600% and 800%) hold after it exits and cleans up
- **Winning source:** the running daemon, from `~/.config/hostkit/governor.toml`; without it, the slice unit files
- **Purpose:** keep agent sessions and long jobs from taking the whole CPU, and hold back eight CPUs while Bitwig, Reaper or Ardour runs ([host CPU budget](../../docs/host-budget.md))
- **Confidence:** traced
- **Package owner:** none
- **Tracked source:** `hosts/titan/systemd/user/agents.slice`, `hosts/titan/systemd/user/jobs.slice`, `hosts/titan/systemd/user/host-governor.service` and `hosts/titan/governor.toml`
- **Installed matches source:** yes — `just drift` 2026-12-28, all four
- **Persistence:** service-managed — started at login. The policy is a link into the dotfiles checkout, and the daemon reloads it whenever the file changes, so saving or merging an edit changes the ceilings of running sessions at once
- **Previous value:** no governor before 2026-12-15; `agents.slice` had a fixed quota of 2400% and `jobs.slice` did not exist
- **Vendor default:** no such units; a user slice has no CPU ceiling
- **Restore:** (1) `systemctl --user disable --now host-governor.service`, which also returns both slices to their unit files; (2) `systemctl --user show agents.slice jobs.slice -p CPUQuotaPerSecUSec` reads `16s` and `8s`; (3) only when agent sessions should have no ceiling at all, and with those sessions closed: in `~/.shell/local/titan.env.zsh` set `HOSTKIT_AGENT_SESSIONS=0` and open a new shell, because the agent launchers refuse to start when it is `1` and the slices have no quota (deleting the line is not enough: the login session passes the old `1` on to new shells); then remove the three unit files and run `systemctl --user daemon-reload`. `host-budget run` stops working once the slices are gone
- **Validation:** not validated — procedure written, not run

### System timer schedules (outside quiet hours)

- **Scope:** system
- **Observed:** 2026-12-31
- **Installed path:** `/etc/systemd/system/{shadow,logrotate,man-db,systemd-tmpfiles-clean,plocate-updatedb,paccache,archlinux-keyring-wkd-sync,fstrim}.timer.d/50-titan.conf`
- **Effective value:** daily timers clustered from 09:00 local time with `RandomizedDelaySec=0` and `AccuracySec=1min`: `shadow` 09:00, `logrotate` 09:01, `man-db` 09:02, `systemd-tmpfiles-clean` 09:04 (`Persistent=false`, boot and unit-active triggers cleared), `plocate-updatedb` 09:08; weekly Monday timers: `paccache` Mon 09:15, `archlinux-keyring-wkd-sync` Mon 09:16, `fstrim` Mon 10:15 (last on Monday, after daily user jobs). `audio-latency.timer` (16:00 and 22:00) stays untouched
- **Inspect:** `systemctl list-timers --all --no-pager; systemctl cat shadow.timer logrotate.timer man-db.timer systemd-tmpfiles-clean.timer plocate-updatedb.timer paccache.timer archlinux-keyring-wkd-sync.timer fstrim.timer`
- **Mechanism:** systemd unit drop-ins under `/etc/systemd/system/*.timer.d/50-titan.conf` reset the packaged trigger lists (`OnCalendar=`, and `OnBootSec=`/`OnUnitActiveSec=` on `systemd-tmpfiles-clean.timer`), set fixed calendar times, zero `RandomizedDelaySec=`, and clamp `AccuracySec=1min`
- **Winning source:** each `50-titan.conf` drop-in overrides its packaged unit under `/usr/lib/systemd/system/`
- **Purpose:** keep nightly system maintenance out of overnight quiet-job hours (22:00–09:00) and clear of the 16:00–22:00 audio window, without granting standing root timer-pause privileges; clearing `systemd-tmpfiles-clean.timer`'s 15-minute post-boot trigger prevents it from voiding post-reboot captures
- **Confidence:** traced — all eight base units inspected on titan on 2026-12-31
- **Package owner:** none (base units owned by `shadow 4.20.5.arch1-1`, `logrotate 3.22.0-1`, `man-db 2.13.3-1`, `systemd 263-1`, `plocate 1.1.25-1`, `pacman-contrib 1.13.1-1`, `archlinux-keyring 20261204-1`, `util-linux 2.42.4-1`)
- **Tracked source:** `hosts/titan/etc/systemd/system/{shadow,logrotate,man-db,systemd-tmpfiles-clean,plocate-updatedb,paccache,archlinux-keyring-wkd-sync,fstrim}.timer.d/50-titan.conf`
- **Installed matches source:** n/a — not yet installed when this entry was written; check with `just drift`
- **Persistence:** service-managed — applied on `sudo systemctl daemon-reload` and re-read at every boot
- **Previous value:** no drop-ins; all eight timers ran on their vendor triggers (observed 2026-12-31 via `systemctl cat`)
- **Vendor default:** `shadow` `OnCalendar=daily`, `AccuracySec=12h`, `Persistent=true`; `logrotate` `OnCalendar=daily`, `RandomizedDelaySec=1h`, `Persistent=true`; `man-db` `OnCalendar=daily`, `RandomizedDelaySec=12h`, `Persistent=true`; `systemd-tmpfiles-clean` `OnBootSec=15min`, `OnUnitActiveSec=1d`; `plocate-updatedb` `OnCalendar=daily`, `RandomizedDelaySec=1h`, `AccuracySec=6h`, `Persistent=true`; `paccache` `OnCalendar=weekly`, `AccuracySec=1h`, `Persistent=true`; `archlinux-keyring-wkd-sync` `OnCalendar=weekly`, `RandomizedDelaySec=1week`, `Persistent=true`; `fstrim` `OnCalendar=weekly`, `AccuracySec=1h`, `RandomizedDelaySec=100min`, `Persistent=true`
- **Restore:** (1) `for u in shadow logrotate man-db systemd-tmpfiles-clean plocate-updatedb paccache archlinux-keyring-wkd-sync fstrim; do d="/etc/systemd/system/${u}.timer.d"; sudo rm -f "${d}/50-titan.conf"; [ ! -d "$d" ] || sudo rmdir --ignore-fail-on-non-empty "$d"; done`; (2) `sudo systemctl daemon-reload`; (3) readback: `systemctl list-timers --all --no-pager` shows vendor schedules and `systemctl show -p DropInPaths shadow.timer logrotate.timer man-db.timer systemd-tmpfiles-clean.timer plocate-updatedb.timer paccache.timer archlinux-keyring-wkd-sync.timer fstrim.timer` prints empty values; no reboot needed
- **Validation:** not validated — procedure written, not run

### User timer schedules (outside quiet hours)

- **Scope:** user
- **Observed:** 2026-12-31
- **Installed path:** `~/.config/systemd/user/{wali-phone-sync,mindful-backup,obs-spend-baseline,overlay-pack,overlay-backup,session-archive-capture,session-archive-replicate,records-backup,tool-cache-clean}.timer.d/50-titan.conf`
- **Effective value:** daily user backup and maintenance timers clustered after the system jobs with `RandomizedDelaySec=0`, `AccuracySec=1min`, and `Persistent=true`: `wali-phone-sync` 09:20, `mindful-backup` 09:21, `obs-spend-baseline` 09:22, `overlay-pack` 09:24, `overlay-backup` 09:25, `session-archive-capture` 09:28, `session-archive-replicate` 09:35 (7 min after capture), `records-backup` 09:40; weekly Sunday timer `tool-cache-clean` Sun 10:15 (last on Sunday, after `records-backup`). `band-upkeep` (08:00), `phone-photos-upload` (23:00), monthly/Monday-morning jobs, and hourly or faster timers stay untouched
- **Inspect:** `systemctl --user list-timers --all --no-pager; systemctl --user cat wali-phone-sync.timer mindful-backup.timer obs-spend-baseline.timer overlay-pack.timer overlay-backup.timer session-archive-capture.timer session-archive-replicate.timer records-backup.timer tool-cache-clean.timer`
- **Mechanism:** user-manager drop-ins under `~/.config/systemd/user/*.timer.d/50-titan.conf` reset `OnCalendar=`, set fixed calendar times, zero `RandomizedDelaySec=`, clamp `AccuracySec=1min`, and keep `Persistent=true` without modifying any project's default unit file
- **Winning source:** each `50-titan.conf` drop-in overrides its unit file under `~/.config/systemd/user/`
- **Purpose:** keep nightly user backup and maintenance timers out of overnight quiet-job hours (22:00–09:00) and clear of the 16:00–22:00 audio window, while keeping `session-archive-capture` ahead of `session-archive-replicate` and placing weekly `tool-cache-clean` last on Sunday; checked on 2026-12-31 that nothing (`band-upkeep` at 08:00, `obs-spend`, `session-archive-verify-replica`, or `dotfiles-health`) reads their outputs between their old times and 09:00
- **Confidence:** traced — all nine user timers and their consumers inspected on titan on 2026-12-31
- **Package owner:** none (units tracked in dotfiles, ops, hq, wali, or installed by Mindful)
- **Tracked source:** `hosts/titan/systemd/user/{wali-phone-sync,mindful-backup,obs-spend-baseline,overlay-pack,overlay-backup,session-archive-capture,session-archive-replicate,records-backup,tool-cache-clean}.timer.d/50-titan.conf`
- **Installed matches source:** n/a — not yet installed when this entry was written; check with `just drift`
- **Persistence:** service-managed — applied on `systemctl --user daemon-reload` and re-read at every user-manager start
- **Previous value:** no drop-ins; base unit schedules applied (`records-backup` 00:00, `wali-phone-sync` 00:00 with `AccuracySec=1h`, `overlay-backup` 00:30, `mindful-backup` 03:00, `session-archive-capture` 04:00, `overlay-pack` 04:20, `obs-spend-baseline` 04:30, `session-archive-replicate` 06:00, `tool-cache-clean` Sun 04:30; observed 2026-12-31)
- **Vendor default:** each project's own unit schedule as listed in Previous value, with no drop-in
- **Restore:** (1) `for u in wali-phone-sync mindful-backup obs-spend-baseline overlay-pack overlay-backup session-archive-capture session-archive-replicate records-backup tool-cache-clean; do d="$HOME/.config/systemd/user/${u}.timer.d"; rm -f "${d}/50-titan.conf"; [ ! -d "$d" ] || rmdir --ignore-fail-on-non-empty "$d"; done`; (2) `systemctl --user daemon-reload`; (3) readback: `systemctl --user list-timers --all --no-pager` shows base unit schedules and `systemctl --user show -p DropInPaths wali-phone-sync.timer mindful-backup.timer obs-spend-baseline.timer overlay-pack.timer overlay-backup.timer session-archive-capture.timer session-archive-replicate.timer records-backup.timer tool-cache-clean.timer` prints empty values; no reboot needed
- **Validation:** not validated — procedure written, not run
