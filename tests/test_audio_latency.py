"""The time window of titan's audio-latency units, run against a fake /sys and clock."""

import re
import subprocess
from pathlib import Path

import pytest

UNITS = Path(__file__).resolve().parents[1] / "hosts/titan/etc/systemd/system"


def switch_command() -> str:
    """The shell script of the unit's last ExecStart, unescaped as systemd does it."""
    unit = (UNITS / "audio-latency.service").read_text().replace("\\\n", " ")
    line = re.findall(r"^ExecStart=/bin/sh -ec '(.*)'$", unit, re.M)[-1]
    assert "%" not in line.replace("%%", ""), "systemd expands a single %, %H to the host name"
    return line.replace("$$", "$").replace("%%", "%")


@pytest.mark.parametrize(
    "hour, governor, hugepages",
    [
        ("00", "schedutil", "always"),
        ("08", "schedutil", "always"),
        ("15", "schedutil", "always"),
        ("16", "performance", "madvise"),
        ("21", "performance", "madvise"),
        ("22", "schedutil", "always"),
    ],
)
def test_the_hour_picks_the_settings(tmp_path, hour, governor, hugepages):
    policies = [tmp_path / f"sys/devices/system/cpu/cpufreq/policy{n}" for n in range(3)]
    memory = tmp_path / "sys/kernel/mm/transparent_hugepage"
    for directory in [*policies, memory]:
        directory.mkdir(parents=True)
    for policy in policies:
        (policy / "scaling_governor").touch()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    clock = bin_dir / "date"
    clock.write_text(f'#!/bin/sh\n[ "$*" = +%H ] && echo {hour}\n')
    clock.chmod(0o755)
    script = switch_command().replace("/sys/", f"{tmp_path}/sys/")
    subprocess.run(
        ["/bin/sh", "-ec", script],
        env={"PATH": f"{bin_dir}:/usr/bin", "HOME": str(tmp_path)},
        check=True,
        timeout=10,
    )
    assert {(p / "scaling_governor").read_text() for p in policies} == {f"{governor}\n"}
    assert (memory / "enabled").read_text() == f"{hugepages}\n"


def test_the_timer_runs_at_boot_and_at_both_ends_of_the_window():
    timer = (UNITS / "audio-latency.timer").read_text().splitlines()
    assert "OnBootSec=30s" in timer
    assert [line for line in timer if line.startswith("OnCalendar=")] == ["OnCalendar=16:00", "OnCalendar=22:00"]
