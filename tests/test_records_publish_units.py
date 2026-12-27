"""Check the disabled records jobs and their operator entry points."""

from configparser import ConfigParser
from pathlib import Path
import shlex
import tomllib

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    "operation,timer_schedule",
    [("push", ("OnUnitActiveSec", "30min")), ("backup", ("OnCalendar", "daily"))],
)
def test_records_job_is_bound_to_one_host_and_explicit_config(operation, timer_schedule):
    manifest = tomllib.loads((ROOT / "install-linux.toml").read_text())["links"]
    job = "records-publish" if operation == "push" else "records-backup"
    units = {}
    for suffix in ("service", "timer"):
        name = f"{job}.{suffix}"
        target = manifest[f"$XDG_CONFIG_HOME/systemd/user/{name}"]
        unit = ConfigParser(interpolation=None)
        assert unit.read(ROOT / target)
        units[suffix] = unit

    publisher = units["service"]["Unit"]["ConditionHost"]
    assert publisher.isalnum()
    assert units["timer"]["Unit"]["ConditionHost"] == publisher
    assert units["timer"]["Install"]["WantedBy"] == "timers.target"
    assert units["timer"]["Timer"]["Unit"] == f"{job}.service"
    key, value = timer_schedule
    assert units["timer"]["Timer"][key] == value
    if operation == "backup":
        assert units["timer"]["Timer"].getboolean("Persistent")
        assert units["service"]["Service"]["Restart"] == "on-failure"
        assert units["service"]["Service"]["RestartSec"] == "2min"
        assert units["service"]["Service"]["RestartSteps"] == "1"
        assert units["service"]["Service"]["RestartMaxDelaySec"] == "5min"
        # systemd reads StartLimit* in [Unit] only; 3 starts with 2h TimeoutStartSec
        # and 2min/5min backoff still fit inside 7h, so deliberate refusals stop.
        assert units["service"]["Unit"]["StartLimitBurst"] == "3"
        assert units["service"]["Unit"]["StartLimitIntervalSec"] == "7h"
        assert "StartLimitBurst" not in units["service"]["Service"]
        assert "StartLimitIntervalSec" not in units["service"]["Service"]
        publication = ConfigParser(interpolation=None)
        assert publication.read(ROOT / manifest["$XDG_CONFIG_HOME/systemd/user/records-publish.service"])
        assert publisher == publication["Unit"]["ConditionHost"]
    executable, *args = shlex.split(units["service"]["Service"]["ExecStart"])
    assert executable == "%h/.cargo/bin/tasks"
    assert args == ["records", operation, "--config", f"%E/tasks/records-{operation}.toml"]
