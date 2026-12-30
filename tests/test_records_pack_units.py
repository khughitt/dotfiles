"""Check the records packing job: its schedule, its host, and what its command keeps."""

from configparser import ConfigParser
from pathlib import Path
import os
import shlex
import subprocess
import time
import tomllib

import pytest


ROOT = Path(__file__).resolve().parents[1]


def unit(suffix, store="records"):
    links = tomllib.loads((ROOT / "install-linux.toml").read_text())["links"]
    parsed = ConfigParser(interpolation=None)
    assert parsed.read(ROOT / links[f"$XDG_CONFIG_HOME/systemd/user/{store}-pack.{suffix}"])
    return parsed


def seconds(value):
    if value.endswith("min"):
        return 60 * int(value.removesuffix("min"))
    return int(value.removesuffix("s"))


@pytest.fixture
def git(tmp_path):
    repo = tmp_path / "records"
    repo.mkdir()
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(tmp_path),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        **{f"GIT_{role}_{key}": "records@test" for role in ("AUTHOR", "COMMITTER") for key in ("NAME", "EMAIL")},
    }

    def run(*args, stdin=None):
        argv = args if args[0].startswith("/") else ("git", *args)
        done = subprocess.run(argv, cwd=repo, env=env, input=stdin, capture_output=True, text=True, check=True)
        return done.stdout.strip()

    run("init", "-q", "-b", "main")
    assert run("rev-parse", "--absolute-git-dir") == str(repo / ".git")
    run.repo = repo
    return run


def test_job_runs_hourly_on_the_publishing_host():
    service, timer = unit("service"), unit("timer")
    publisher = ConfigParser(interpolation=None)
    assert publisher.read(ROOT / "systemd/user/records-publish.service")
    host = publisher["Unit"]["ConditionHost"]
    assert service["Unit"]["ConditionHost"] == timer["Unit"]["ConditionHost"] == host
    assert timer["Timer"]["OnCalendar"] == "*-*-* *:20:00"
    assert timer["Timer"].getboolean("Persistent")
    assert timer["Timer"]["Unit"] == "records-pack.service"
    assert timer["Install"]["WantedBy"] == "timers.target"


def test_overlay_is_packed_daily_by_the_records_command():
    service, timer = unit("service", "overlay"), unit("timer", "overlay")
    host = unit("service")["Unit"]["ConditionHost"]
    assert service["Unit"]["ConditionHost"] == timer["Unit"]["ConditionHost"] == host
    records = Path(unit("service")["Service"]["WorkingDirectory"])
    assert service["Service"]["WorkingDirectory"] == str(records.with_name("overlay"))
    assert service["Service"]["ExecStart"] == unit("service")["Service"]["ExecStart"]
    assert timer["Timer"]["OnCalendar"] == "*-*-* 04:20:00"
    assert timer["Timer"].getboolean("Persistent")
    assert timer["Timer"]["Unit"] == "overlay-pack.service"
    assert timer["Install"]["WantedBy"] == "timers.target"


def test_a_passing_lock_is_retried_and_a_stale_one_fails_the_unit(git):
    """Even starts that all time out reach the limit, and the next hourly run is past it."""
    service = unit("service")
    assert service["Service"]["Restart"] == "on-failure"
    attempt = sum(seconds(service["Service"][key]) for key in ("TimeoutStartSec", "TimeoutStopSec", "RestartSec"))
    window = seconds(service["Unit"]["StartLimitIntervalSec"])
    assert int(service["Unit"]["StartLimitBurst"]) * attempt < window < 3600

    git("hash-object", "-w", "--stdin", stdin="kept\n")
    lock = git.repo / ".git/objects/pack/multi-pack-index.lock"
    lock.touch()
    with pytest.raises(subprocess.CalledProcessError, match="non-zero exit status 128"):
        git(*shlex.split(service["Service"]["ExecStart"]))
    lock.unlink()
    git(*shlex.split(service["Service"]["ExecStart"]))
    assert git("count-objects").startswith("0 objects")


def test_command_packs_every_loose_object_and_drops_no_old_unreachable_one(git):
    """Old unreachable objects survive both as loose files and inside a rolled-up pack."""
    command = shlex.split(unit("service")["Service"]["ExecStart"])
    objects = git.repo / ".git/objects"
    month_ago = time.time() - 30 * 86400

    def age():
        for path in objects.rglob("*"):
            if path.is_file():
                os.utime(path, (month_ago, month_ago))

    def commit(name):
        (git.repo / name).write_text(name)
        git("add", name)
        # As record commits do: Git's detached maintenance would race the command under test.
        git("-c", "maintenance.auto=false", "-c", "gc.auto=0", "commit", "-q", "-m", name)

    def inventory():
        return set(git("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").split())

    unreachable = set()
    for round_ in range(4):
        commit(f"record-{round_}")
        unreachable.add(git("hash-object", "-w", "--stdin", stdin=f"dropped {round_}\n"))
        age()
        before = inventory()
        assert unreachable <= before
        git(*command)
        assert inventory() == before
        assert git("count-objects").startswith("0 objects")
    packs = len(list((objects / "pack").glob("*.pack")))
    assert packs < 4, "earlier packs were never rolled up"
    git("fsck", "--full", "--no-dangling")
