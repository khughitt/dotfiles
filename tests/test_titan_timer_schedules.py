"""Verify titan's quiet-hours timer drop-ins: triggers, ordering, manifest, and inventory."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import subprocess
import tomllib

import pytest

ROOT = Path(__file__).resolve().parents[1]
TITAN = ROOT / "hosts/titan"
ADOPTED = TITAN / "adopted.toml"
INVENTORY = TITAN / "inventory.md"

SYSTEM_TIMERS = {
    "shadow.timer": "*-*-* 09:00:00",
    "logrotate.timer": "*-*-* 09:01:00",
    "man-db.timer": "*-*-* 09:02:00",
    "systemd-tmpfiles-clean.timer": "*-*-* 09:04:00",
    "plocate-updatedb.timer": "*-*-* 09:08:00",
    "paccache.timer": "Mon *-*-* 09:15:00",
    "archlinux-keyring-wkd-sync.timer": "Mon *-*-* 09:16:00",
    "fstrim.timer": "Mon *-*-* 10:15:00",
}

USER_TIMERS = {
    "wali-phone-sync.timer": "*-*-* 09:20:00",
    "mindful-backup.timer": "*-*-* 09:21:00",
    "obs-spend-baseline.timer": "*-*-* 09:22:00",
    "overlay-pack.timer": "*-*-* 09:24:00",
    "overlay-backup.timer": "*-*-* 09:25:00",
    "session-archive-capture.timer": "*-*-* 09:28:00",
    "session-archive-replicate.timer": "*-*-* 09:35:00",
    "records-backup.timer": "*-*-* 09:40:00",
    "tool-cache-clean.timer": "Sun *-*-* 10:15:00",
}

LEAVE_ALONE_TIMERS = {
    "audio-latency.timer",
    "band-upkeep.timer",
    "phone-photos-upload.timer",
    "obs-index.timer",
    "kernel-gate-nudge.timer",
    "session-archive-verify-replica.timer",
    "atoms-recertify.timer",
}

ALLOWED_TIMER_KEYS = {
    "OnCalendar",
    "OnBootSec",
    "OnUnitActiveSec",
    "AccuracySec",
    "RandomizedDelaySec",
    "Persistent",
}


def parse_timer_dropin(path: Path) -> list[tuple[str, str]]:
    """Return (key, value) pairs under [Timer] in file order, rejecting other sections or unknown keys."""
    section = None
    entries: list[tuple[str, str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            assert section == "Timer", f"{path}: unexpected section [{section}]"
            continue
        assert section == "Timer", f"{path}: key outside [Timer]: {line}"
        key, sep, value = line.partition("=")
        assert sep == "=", f"{path}: malformed line: {line}"
        key = key.strip()
        assert key in ALLOWED_TIMER_KEYS, f"{path}: unexpected [Timer] key: {key}"
        entries.append((key, value.strip()))
    return entries


def values_for(entries: list[tuple[str, str]], key: str) -> list[str]:
    return [value for k, value in entries if k == key]


def dropin_path(scope: str, unit: str) -> Path:
    if scope == "system":
        return TITAN / f"etc/systemd/system/{unit}.d/50-titan.conf"
    return TITAN / f"systemd/user/{unit}.d/50-titan.conf"


def installed_path(scope: str, unit: str) -> str:
    if scope == "system":
        return f"/etc/systemd/system/{unit}.d/50-titan.conf"
    return f"~/.config/systemd/user/{unit}.d/50-titan.conf"


def active_calendar(scope: str, unit: str) -> str:
    """Read the effective OnCalendar= value from the drop-in file on disk."""
    values = values_for(parse_timer_dropin(dropin_path(scope, unit)), "OnCalendar")
    assert len(values) == 2 and values[0] == "" and values[1], f"{unit}: expected reset then OnCalendar value, got {values!r}"
    return values[1]


def next_elapses(spec: str, count: int = 2) -> list[datetime]:
    """Validate an OnCalendar expression via systemd-analyze and parse its local elapses."""
    result = subprocess.run(
        ["systemd-analyze", "calendar", f"--iterations={count}", spec],
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        capture_output=True,
        text=True,
        check=True,
    )
    matches = re.findall(
        r"(?:Next elapse|Iteration #\d+):\s+\w+\s+(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s+",
        result.stdout,
    )
    assert len(matches) == count, f"could not parse {count} elapses for {spec!r}:\n{result.stdout}"
    return [datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S") for stamp in matches]


def all_specs() -> list[tuple[str, str, str]]:
    return [
        *[("system", unit, spec) for unit, spec in SYSTEM_TIMERS.items()],
        *[("user", unit, spec) for unit, spec in USER_TIMERS.items()],
    ]


def test_exact_set_of_timer_dropins_exists_and_leaves_exempt_timers_alone():
    found_sys = {p.parent.name.removesuffix(".d") for p in (TITAN / "etc/systemd/system").glob("*.timer.d/50-titan.conf")}
    found_usr = {p.parent.name.removesuffix(".d") for p in (TITAN / "systemd/user").glob("*.timer.d/50-titan.conf")}
    assert found_sys == set(SYSTEM_TIMERS)
    assert found_usr == set(USER_TIMERS)
    assert not ((found_sys | found_usr) & LEAVE_ALONE_TIMERS)


def test_adopted_manifest_tracks_every_timer_dropin():
    manifest = tomllib.loads(ADOPTED.read_text(encoding="utf-8"))
    by_source = {entry["source"]: entry["installed"] for entry in manifest["file"]}
    for scope, unit, _ in all_specs():
        rel = str(dropin_path(scope, unit).relative_to(TITAN))
        assert by_source.get(rel) == installed_path(scope, unit), f"missing or mismatched adopted.toml entry for {rel}"


def test_inventory_source_index_lists_every_timer_dropin():
    inventory_text = INVENTORY.read_text(encoding="utf-8")
    source_index = inventory_text.split("\n## Source index\n", 1)[1].split("\n## ", 1)[0]
    for scope, unit, _ in all_specs():
        target = installed_path(scope, unit)
        assert f"| {target} |" in source_index, f"missing Source index row for {target}"


@pytest.mark.parametrize("scope,unit,expected_calendar", all_specs())
def test_dropin_resets_triggers_zeroes_random_delay_and_sets_persistence(scope, unit, expected_calendar):
    entries = parse_timer_dropin(dropin_path(scope, unit))
    assert values_for(entries, "OnCalendar") == ["", expected_calendar]
    assert values_for(entries, "RandomizedDelaySec") == ["0"]
    assert values_for(entries, "AccuracySec") == ["1min"]

    if unit == "systemd-tmpfiles-clean.timer":
        assert values_for(entries, "OnBootSec") == [""]
        assert values_for(entries, "OnUnitActiveSec") == [""]
        assert values_for(entries, "Persistent") == ["false"]
    else:
        assert values_for(entries, "Persistent") == ["true"]


@pytest.mark.parametrize("scope,unit,_expected", all_specs())
def test_calendar_parses_and_fires_between_0900_and_1600(scope, unit, _expected):
    calendar = active_calendar(scope, unit)
    elapses = next_elapses(calendar, count=2)
    for dt in elapses:
        minutes = dt.hour * 60 + dt.minute
        assert 9 * 60 <= minutes < 16 * 60, f"{unit} fires outside [09:00, 16:00): {dt}"
    if calendar.startswith("Mon "):
        assert all(dt.weekday() == 0 for dt in elapses)
    elif calendar.startswith("Sun "):
        assert all(dt.weekday() == 6 for dt in elapses)
    else:
        assert (elapses[1] - elapses[0]).days == 1


def test_cluster_ordering_system_first_capture_before_replicate_heavyweights_last():
    def hm(scope: str, unit: str) -> tuple[int, int]:
        dt = next_elapses(active_calendar(scope, unit), count=1)[0]
        return (dt.hour, dt.minute)

    daily_system = [hm("system", unit) for unit in SYSTEM_TIMERS if active_calendar("system", unit).startswith("*-*-*")]
    daily_user = [hm("user", unit) for unit in USER_TIMERS if active_calendar("user", unit).startswith("*-*-*")]
    assert daily_system == sorted(daily_system)
    assert len(set(daily_system)) == len(daily_system)
    assert daily_user == sorted(daily_user)
    assert len(set(daily_user)) == len(daily_user)
    assert max(daily_system) < min(daily_user)

    # Weekly short system jobs (paccache, keyring) precede daily user jobs on Monday in order.
    assert max(daily_system) < hm("system", "paccache.timer") < hm("system", "archlinux-keyring-wkd-sync.timer") < min(daily_user)

    # Capture finishes before replicate starts to avoid lock collisions.
    cap_h, cap_m = hm("user", "session-archive-capture.timer")
    rep_h, rep_m = hm("user", "session-archive-replicate.timer")
    assert (rep_h * 60 + rep_m) - (cap_h * 60 + cap_m) >= 5

    # Longest daily job (records-backup) goes last among daily jobs, and weekly heavyweights go after it.
    rec_h, rec_m = hm("user", "records-backup.timer")
    assert (rec_h, rec_m) == max(daily_user)
    for scope, unit in [("system", "fstrim.timer"), ("user", "tool-cache-clean.timer")]:
        h, m = hm(scope, unit)
        assert (h * 60 + m) - (rec_h * 60 + rec_m) >= 30, f"{unit} starts too close to records-backup"


def test_systemd_analyze_verify_accepts_every_dropin(tmp_path):
    """systemd's own verifier accepts every drop-in merged over a base timer unit."""
    unit_dir = tmp_path / "etc/systemd/system"
    unit_dir.mkdir(parents=True)
    timer_paths: list[str] = []
    for scope, unit, _ in all_specs():
        service = unit.removesuffix(".timer") + ".service"
        if unit == "systemd-tmpfiles-clean.timer":
            base = "[Unit]\nDescription=stub\n[Timer]\nOnBootSec=15min\nOnUnitActiveSec=1d\n"
        else:
            base = "[Unit]\nDescription=stub\n[Timer]\nOnCalendar=daily\nRandomizedDelaySec=12h\nAccuracySec=12h\nPersistent=true\n"
        (unit_dir / unit).write_text(base, encoding="utf-8")
        (unit_dir / service).write_text(
            "[Unit]\nDescription=stub\n[Service]\nType=oneshot\nExecStart=/usr/bin/true\n",
            encoding="utf-8",
        )
        dropin_dir = unit_dir / f"{unit}.d"
        dropin_dir.mkdir()
        (dropin_dir / "50-titan.conf").write_text(dropin_path(scope, unit).read_text(encoding="utf-8"), encoding="utf-8")
        timer_paths.append(str(unit_dir / unit))

    result = subprocess.run(
        ["systemd-analyze", "verify", "--recursive-errors=no", f"--root={tmp_path}", *timer_paths],
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"systemd-analyze verify failed:\n{result.stdout}\n{result.stderr}"
    assert result.stderr.strip() == "", f"systemd-analyze verify warned:\n{result.stderr}"
