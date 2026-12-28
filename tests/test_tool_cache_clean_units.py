"""Check titan's weekly tool cache cleanup: its schedule, what it ages, and its command order."""

from configparser import ConfigParser
from pathlib import Path
import shlex
import subprocess
import time
import tomllib


ROOT = Path(__file__).resolve().parents[1]
CACHES = {"/mnt/ssd2/cache/pycache", "/mnt/ssd2/cache/go-build"}


def source(suffix):
    links = tomllib.loads((ROOT / "hosts/titan/install.toml").read_text())["links"]
    return ROOT / links[f"$XDG_CONFIG_HOME/systemd/user/tool-cache-clean.{suffix}"]


def unit(suffix):
    # systemd repeats keys such as ExecStart; keep every value in order.
    values = {}
    for line in source(suffix).read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values.setdefault(key, []).append(value)
    return values


def rules():
    lines = source("tmpfiles.conf").read_text().splitlines()
    return [line.split() for line in lines if line and not line.startswith("#")]


def hours(value):
    assert value.endswith("h")
    return int(value.removesuffix("h"))


def test_job_runs_weekly_and_catches_up_after_downtime():
    timer = ConfigParser(interpolation=None)
    assert timer.read(source("timer"))
    assert timer["Timer"]["OnCalendar"] == "Sun *-*-* 04:30:00"
    assert timer["Timer"].getboolean("Persistent")
    assert timer["Timer"]["Unit"] == "tool-cache-clean.service"
    assert timer["Install"]["WantedBy"] == "timers.target"


def test_job_is_skipped_while_the_cache_disk_is_absent():
    assert unit("service")["ConditionPathIsMountPoint"] == ["/mnt/ssd2"]


def test_only_the_regenerable_trees_are_aged():
    assert {rule[1] for rule in rules()} == CACHES
    assert {(rule[0], rule[-1]) for rule in rules()} == {("e", "10d")}


def test_ageing_empties_old_entries_keeps_new_ones_and_creates_nothing(tmp_path):
    """Change times cannot be set back, so the rule runs here with a two second age."""
    old, new = tmp_path / "pycache/old/a.pyc", tmp_path / "pycache/new/b.pyc"
    old.parent.mkdir(parents=True)
    old.write_text("old")
    time.sleep(3)
    new.parent.mkdir()
    new.write_text("new")
    conf = tmp_path / "rule.conf"
    conf.write_text(source("tmpfiles.conf").read_text().replace("/mnt/ssd2/cache", str(tmp_path)).replace("10d", "2s"))
    command = shlex.split(unit("service")["ExecStart"][2])
    assert command[-1] == "%E/systemd/user/tool-cache-clean.tmpfiles.conf"
    subprocess.run([*command[:-1], str(conf)], env={"PATH": "/usr/bin", "HOME": str(tmp_path)}, check=True)
    assert not old.exists()
    assert new.read_text() == "new"
    assert not (tmp_path / "go-build").exists()


def test_uv_goes_last_and_its_wait_for_the_cache_lock_fits_the_time_limit():
    """uv refuses to prune while any uv process runs, so nothing may queue behind it."""
    service = unit("service")
    names = [Path(shlex.split(command)[0]).name for command in service["ExecStart"]]
    assert names == ["npm", "yay", "systemd-tmpfiles", "uv"]
    environment = dict(entry.split("=", 1) for entry in service["Environment"])
    assert int(environment["UV_LOCK_TIMEOUT"]) <= 3600 * (hours(service["TimeoutStartSec"][0]) - 1)


def test_yay_leaves_the_pacman_cache_alone():
    """Without --aur it calls pacman through sudo, which has no terminal here."""
    (yay,) = [command for command in unit("service")["ExecStart"] if "yay" in command]
    assert {"-Sc", "--aur", "--noconfirm"} <= set(shlex.split(yay))
