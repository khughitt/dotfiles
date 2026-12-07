"""Check the disabled records publisher's configured operator entry point."""

from configparser import ConfigParser
from pathlib import Path
import shlex
import tomllib


ROOT = Path(__file__).resolve().parents[1]


def test_records_publisher_is_bound_to_one_host_and_explicit_config():
    manifest = tomllib.loads((ROOT / "install-linux.toml").read_text())["links"]
    units = {}
    for suffix in ("service", "timer"):
        name = f"records-publish.{suffix}"
        target = manifest[f"$XDG_CONFIG_HOME/systemd/user/{name}"]
        unit = ConfigParser(interpolation=None)
        assert unit.read(ROOT / target)
        units[suffix] = unit

    publisher = units["service"]["Unit"]["ConditionHost"]
    assert publisher.isalnum()
    assert units["timer"]["Unit"]["ConditionHost"] == publisher
    assert units["timer"]["Install"]["WantedBy"] == "timers.target"
    assert units["timer"]["Timer"]["Unit"] == "records-publish.service"
    assert units["timer"]["Timer"]["OnUnitActiveSec"] == "30min"
    executable, *args = shlex.split(units["service"]["Service"]["ExecStart"])
    assert executable == "%h/.cargo/bin/tasks"
    assert args == ["records", "push", "--config", "%E/tasks/records-push.toml"]
