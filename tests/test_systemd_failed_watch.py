"""Focused tests for bin/systemd-failed-watch and its systemd user units."""

from configparser import ConfigParser
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin" / "systemd-failed-watch"


def write_executable(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


class FakeHost:
    def __init__(self, tmp_path: Path, *, include_notify_send: bool = True) -> None:
        self.root = tmp_path
        self.bindir = tmp_path / "bin"
        self.home = tmp_path / "home"
        self.state_home = tmp_path / "state"
        self.fixture_dir = tmp_path / "fixture"
        for directory in (self.bindir, self.home, self.state_home, self.fixture_dir):
            directory.mkdir(parents=True)

        self.failed_file = self.fixture_dir / "failed.json"
        self.show_file = self.fixture_dir / "show.json"
        self.show_rc_file = self.fixture_dir / "show_rc.json"
        self.journal_file = self.fixture_dir / "journal.json"
        self.journal_raw_file = self.fixture_dir / "journal_raw.json"
        self.journal_rc_file = self.fixture_dir / "journal_rc.json"
        self.notify_log = self.fixture_dir / "notify.jsonl"
        self.notify_rc_file = self.fixture_dir / "notify_rc.json"
        self.notify_sleep_file = self.fixture_dir / "notify_sleep.json"
        self.systemctl_rc_file = self.fixture_dir / "systemctl_rc.txt"

        self.set_failed([])
        self.set_show({})
        self.set_show_rcs({})
        self.set_journal({})
        self.set_journal_raw({})
        self.set_journal_rcs({})
        self.set_notify_rcs([])
        self.set_notify_sleeps([])
        self.set_systemctl_rc(0)

        python = sys.executable
        write_executable(
            self.bindir / "systemctl",
            f"""#!{python}
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
fixture = Path(os.environ["FAKE_FIXTURE_DIR"])
rc = int((fixture / "systemctl_rc.txt").read_text(encoding="utf-8").strip())
if rc != 0:
    print("Failed to connect to user scope bus", file=sys.stderr)
    sys.exit(rc)

if args == ["--user", "list-units", "--failed", "--output=json", "--no-pager"]:
    print((fixture / "failed.json").read_text(encoding="utf-8"))
    sys.exit(0)

if args[:2] == ["--user", "show"]:
    unit = args[-1]
    show_rcs = json.loads((fixture / "show_rc.json").read_text(encoding="utf-8"))
    unit_rc = show_rcs.get(unit, 0)
    if unit_rc != 0:
        print(f"cannot inspect {{unit}}", file=sys.stderr)
        sys.exit(unit_rc)
    data = json.loads((fixture / "show.json").read_text(encoding="utf-8"))
    props = data.get(unit, {{}})
    print("")
    for key, value in props.items():
        print(f"{{key}}={{value}}")
    sys.exit(0)

print(f"unexpected systemctl args: {{args!r}}", file=sys.stderr)
sys.exit(2)
""",
        )

        write_executable(
            self.bindir / "journalctl",
            f"""#!{python}
import base64, json, os, sys
from pathlib import Path

args = sys.argv[1:]
fixture = Path(os.environ["FAKE_FIXTURE_DIR"])
if "-u" not in args:
    print(f"missing -u in journalctl args: {{args!r}}", file=sys.stderr)
    sys.exit(2)
unit = args[args.index("-u") + 1]
journal_rcs = json.loads((fixture / "journal_rc.json").read_text(encoding="utf-8"))
unit_rc = journal_rcs.get(unit, 0)
if unit_rc != 0:
    print(f"journal unavailable for {{unit}}", file=sys.stderr)
    sys.exit(unit_rc)
raw = json.loads((fixture / "journal_raw.json").read_text(encoding="utf-8"))
if unit in raw:
    sys.stdout.buffer.write(base64.b64decode(raw[unit]))
    sys.stdout.buffer.flush()
    sys.exit(0)
data = json.loads((fixture / "journal.json").read_text(encoding="utf-8"))
entry = data.get(unit, "")
if entry:
    print(entry)
sys.exit(0)
""",
        )

        if include_notify_send:
            write_executable(
                self.bindir / "notify-send",
                f"""#!{python}
import json, os, sys, time
from pathlib import Path

fixture = Path(os.environ["FAKE_FIXTURE_DIR"])
sleeps_path = fixture / "notify_sleep.json"
sleeps = json.loads(sleeps_path.read_text(encoding="utf-8"))
delay = sleeps.pop(0) if sleeps else 0
sleeps_path.write_text(json.dumps(sleeps), encoding="utf-8")
rcs_path = fixture / "notify_rc.json"
rcs = json.loads(rcs_path.read_text(encoding="utf-8"))
rc = rcs.pop(0) if rcs else 0
rcs_path.write_text(json.dumps(rcs), encoding="utf-8")
with (fixture / "notify.jsonl").open("a", encoding="utf-8") as handle:
    handle.write(json.dumps({{"argv": sys.argv[1:], "rc": rc}}) + "\\n")
if delay:
    time.sleep(delay)
if rc != 0:
    print("Cannot autolaunch D-Bus without X11 $DISPLAY", file=sys.stderr)
sys.exit(rc)
""",
            )

        # Symlink python3 so #!/usr/bin/env python3 resolves inside key-built PATH.
        python_link = self.bindir / "python3"
        if not python_link.exists():
            python_link.symlink_to(python)
        env_bin = shutil.which("env")
        assert env_bin
        env_link = self.bindir / "env"
        if not env_link.exists():
            env_link.symlink_to(env_bin)

    def set_failed(self, units: list[str]) -> None:
        rows = [
            {
                "unit": name,
                "load": "loaded",
                "active": "failed",
                "sub": "failed",
                "description": f"Fake {name}",
            }
            for name in units
        ]
        self.failed_file.write_text(json.dumps(rows), encoding="utf-8")

    def set_show(self, mapping: dict[str, dict[str, str]]) -> None:
        self.show_file.write_text(json.dumps(mapping), encoding="utf-8")

    def set_show_rcs(self, mapping: dict[str, int]) -> None:
        self.show_rc_file.write_text(json.dumps(mapping), encoding="utf-8")

    def set_journal(self, mapping: dict[str, str]) -> None:
        self.journal_file.write_text(json.dumps(mapping), encoding="utf-8")

    def set_journal_raw(self, mapping: dict[str, bytes]) -> None:
        import base64

        encoded = {k: base64.b64encode(v).decode("ascii") for k, v in mapping.items()}
        self.journal_raw_file.write_text(json.dumps(encoded), encoding="utf-8")

    def set_journal_rcs(self, mapping: dict[str, int]) -> None:
        self.journal_rc_file.write_text(json.dumps(mapping), encoding="utf-8")

    def set_notify_rcs(self, rcs: list[int]) -> None:
        self.notify_rc_file.write_text(json.dumps(rcs), encoding="utf-8")

    def set_notify_sleeps(self, delays: list[float]) -> None:
        self.notify_sleep_file.write_text(json.dumps(delays), encoding="utf-8")

    def set_systemctl_rc(self, rc: int) -> None:
        self.systemctl_rc_file.write_text(str(rc), encoding="utf-8")

    @property
    def state_file(self) -> Path:
        return self.state_home / "dotfiles" / "systemd-failed-watch.json"

    def notifications(self) -> list[dict[str, object]]:
        if not self.notify_log.exists():
            return []
        return [
            json.loads(line)
            for line in self.notify_log.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def run(self, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": str(self.bindir),
            "HOME": str(self.home),
            "USER": "watch-fixture",
            "XDG_STATE_HOME": str(self.state_home),
            "FAKE_FIXTURE_DIR": str(self.fixture_dir),
        }
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [str(SCRIPT)],
            env=env,
            capture_output=True,
            text=True,
            timeout=15,
        )


def test_clean_host_sends_no_notice(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    result = host.run()
    assert result.returncode == 0, result.stderr
    assert host.notifications() == []


def test_newly_failed_unit_sends_one_critical_notice_and_deduplicates(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.set_failed(["records-backup.service"])
    host.set_show(
        {
            "records-backup.service": {
                "InvocationID": "aaaa1111bbbb2222cccc3333dddd4444",
                "ExecMainStartTimestamp": "Sun 2026-12-27 00:00:01 EST",
                "Result": "exit-code",
            }
        }
    )
    host.set_journal({"records-backup.service": "rclone returned exit status: 1"})

    first = host.run()
    assert first.returncode == 0, first.stderr
    sent = host.notifications()
    assert len(sent) == 1
    argv = sent[0]["argv"]
    assert isinstance(argv, list)
    assert "--app-name=systemd-failed-watch" in argv
    assert "--urgency=critical" in argv
    joined = "\n".join(str(item) for item in argv)
    assert "records-backup.service" in joined
    assert "rclone returned exit status: 1" in joined
    assert "journalctl --user -u records-backup.service" in joined

    second = host.run()
    assert second.returncode == 0, second.stderr
    assert len(host.notifications()) == 1


def test_recovery_clears_state_and_next_failure_notifies_again(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    episode = {
        "obs-index.service": {
            "InvocationID": "11112222333344445555666677778888",
            "ExecMainStartTimestamp": "Sun 2026-12-27 01:00:00 EST",
            "Result": "exit-code",
        }
    }
    host.set_failed(["obs-index.service"])
    host.set_show(episode)
    host.set_journal({"obs-index.service": "database locked"})
    assert host.run().returncode == 0
    assert len(host.notifications()) == 1

    # Unit recovers.
    host.set_failed([])
    assert host.run().returncode == 0
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {}

    # Same unit fails again later.
    host.set_failed(["obs-index.service"])
    assert host.run().returncode == 0
    assert len(host.notifications()) == 2


def test_new_invocation_id_while_still_failed_renotifies(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.set_failed(["records-publish.service"])
    host.set_show(
        {
            "records-publish.service": {
                "InvocationID": "aaaa0000000000000000000000000001",
                "ExecMainStartTimestamp": "Sun 2026-12-27 09:00:00 EST",
                "Result": "exit-code",
            }
        }
    )
    host.set_journal({"records-publish.service": "git push failed (128)"})
    assert host.run().returncode == 0
    assert len(host.notifications()) == 1

    host.set_show(
        {
            "records-publish.service": {
                "InvocationID": "bbbb0000000000000000000000000002",
                "ExecMainStartTimestamp": "Sun 2026-12-27 09:30:00 EST",
                "Result": "exit-code",
            }
        }
    )
    assert host.run().returncode == 0
    assert len(host.notifications()) == 2
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {
        "records-publish.service": "bbbb0000000000000000000000000002"
    }


def test_failing_notify_send_leaves_unit_unnotified_for_next_run(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.set_failed(["records-backup.service"])
    host.set_show(
        {
            "records-backup.service": {
                "InvocationID": "cccc0000000000000000000000000003",
                "ExecMainStartTimestamp": "Sun 2026-12-27 00:05:00 EST",
                "Result": "exit-code",
            }
        }
    )
    host.set_journal({"records-backup.service": "network unreachable"})
    host.set_notify_rcs([1, 0])

    first = host.run()
    assert first.returncode == 0
    assert not host.state_file.exists() or json.loads(host.state_file.read_text(encoding="utf-8")) == {}

    second = host.run()
    assert second.returncode == 0
    sent = host.notifications()
    assert [row["rc"] for row in sent] == [1, 0]
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {
        "records-backup.service": "cccc0000000000000000000000000003"
    }


def test_missing_notify_send_exits_cleanly_without_recording(tmp_path: Path) -> None:
    host = FakeHost(tmp_path, include_notify_send=False)
    host.set_failed(["records-backup.service"])
    host.set_show(
        {
            "records-backup.service": {
                "InvocationID": "dddd0000000000000000000000000004",
                "ExecMainStartTimestamp": "Sun 2026-12-27 00:05:00 EST",
                "Result": "exit-code",
            }
        }
    )
    host.set_journal({"records-backup.service": "offline"})

    result = host.run()
    assert result.returncode == 0
    assert not host.state_file.exists() or json.loads(host.state_file.read_text(encoding="utf-8")) == {}


def test_self_unit_ignored_and_zero_invocation_falls_back_to_timestamp(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.set_failed(["systemd-failed-watch.service", "fallback-job.service"])
    host.set_show(
        {
            "systemd-failed-watch.service": {
                "InvocationID": "eeee0000000000000000000000000005",
                "ExecMainStartTimestamp": "Sun 2026-12-27 10:00:00 EST",
                "Result": "exit-code",
            },
            "fallback-job.service": {
                "InvocationID": "00000000000000000000000000000000",
                "ExecMainStartTimestamp": "Sun 2026-12-27 10:05:00 EST",
                "Result": "resources",
            },
        }
    )
    host.set_journal({"fallback-job.service": "--leading-dash error line"})

    assert host.run().returncode == 0
    sent = host.notifications()
    assert len(sent) == 1
    argv = sent[0]["argv"]
    assert isinstance(argv, list)
    assert "fallback-job.service" in "\n".join(str(x) for x in argv)
    assert "--" in argv
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {
        "fallback-job.service": "Sun 2026-12-27 10:05:00 EST"
    }

    # Same fallback token stays deduplicated.
    assert host.run().returncode == 0
    assert len(host.notifications()) == 1


def test_corrupt_state_file_recovers_cleanly_and_notifies(tmp_path: Path) -> None:
    for bad_state in ("{not valid json", '["not", "an", "object"]'):
        sub = tmp_path / ("bad_json" if bad_state.startswith("{") else "non_dict")
        host = FakeHost(sub)
        host.state_file.parent.mkdir(parents=True, exist_ok=True)
        host.state_file.write_text(bad_state, encoding="utf-8")
        host.set_failed(["broken-state.service"])
        host.set_show(
            {
                "broken-state.service": {
                    "InvocationID": "",
                    "ExecMainStartTimestamp": "",
                    "Result": "timeout",
                }
            }
        )
        host.set_journal({})

        result = host.run()
        assert result.returncode == 0
        sent = host.notifications()
        assert len(sent) == 1
        argv = sent[0]["argv"]
        assert isinstance(argv, list)
        assert "Result: timeout" in "\n".join(str(x) for x in argv)
        assert json.loads(host.state_file.read_text(encoding="utf-8")) == {
            "broken-state.service": "result:timeout"
        }


def test_systemctl_show_failure_and_malformed_rows_handled_cleanly(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.state_file.parent.mkdir(parents=True, exist_ok=True)
    host.state_file.write_text(json.dumps({"known.service": "tok-1"}), encoding="utf-8")
    host.failed_file.write_text(
        json.dumps(["not-a-dict", {"unit": "known.service"}, {"unit": "flaky.service"}]),
        encoding="utf-8",
    )
    host.set_show_rcs({"known.service": 1, "flaky.service": 1})

    result = host.run()
    assert result.returncode == 0
    assert host.notifications() == []
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {"known.service": "tok-1"}

    # Non-list JSON from systemctl list-units also preserves state and exits 0.
    host.failed_file.write_text(json.dumps({"unexpected": True}), encoding="utf-8")
    assert host.run().returncode == 0
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {"known.service": "tok-1"}


def test_long_journal_line_truncates_and_journal_error_falls_back(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.set_failed(["noisy.service", "silent.service"])
    host.set_show(
        {
            "noisy.service": {"InvocationID": "11" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
            "silent.service": {"InvocationID": "22" * 16, "ExecMainStartTimestamp": "", "Result": ""},
        }
    )
    host.set_journal({"noisy.service": "x" * 400})
    host.set_journal_rcs({"silent.service": 1})

    assert host.run().returncode == 0
    sent = host.notifications()
    assert len(sent) == 2
    noisy_argv = sent[0]["argv"]
    silent_argv = sent[1]["argv"]
    assert isinstance(noisy_argv, list) and isinstance(silent_argv, list)
    noisy_body = str(noisy_argv[-1])
    first_line = noisy_body.splitlines()[0]
    assert len(first_line) == 300 and first_line.endswith("...")
    assert "(no journal output)" in str(silent_argv[-1])


def test_systemctl_failure_preserves_state_and_exits_cleanly(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.state_file.parent.mkdir(parents=True, exist_ok=True)
    host.state_file.write_text(json.dumps({"obs-index.service": "kept-token"}), encoding="utf-8")
    host.set_systemctl_rc(1)

    result = host.run()
    assert result.returncode == 0
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {
        "obs-index.service": "kept-token"
    }


def test_partial_notify_failure_records_delivered_and_prunes_recovered(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.state_file.parent.mkdir(parents=True, exist_ok=True)
    host.state_file.write_text(json.dumps({"recovered.service": "old-token"}), encoding="utf-8")
    host.set_failed(["alpha.service", "beta.service"])
    host.set_show(
        {
            "alpha.service": {"InvocationID": "a1" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
            "beta.service": {"InvocationID": "b2" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
        }
    )
    host.set_journal({"alpha.service": "alpha err", "beta.service": "beta err"})
    host.set_notify_rcs([0, 1])

    assert host.run().returncode == 0
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {
        "alpha.service": "a1" * 16
    }


def test_manifests_and_units_wire_systemd_failed_watch() -> None:
    common = tomllib.loads((ROOT / "install.toml").read_text(encoding="utf-8"))["links"]
    linux = tomllib.loads((ROOT / "install-linux.toml").read_text(encoding="utf-8"))["links"]
    assert common["~/bin/systemd-failed-watch"] == "bin/systemd-failed-watch"
    assert linux["$XDG_CONFIG_HOME/systemd/user/systemd-failed-watch.service"] == (
        "systemd/user/systemd-failed-watch.service"
    )
    assert linux["$XDG_CONFIG_HOME/systemd/user/systemd-failed-watch.timer"] == (
        "systemd/user/systemd-failed-watch.timer"
    )

    service = ConfigParser(interpolation=None)
    assert service.read(ROOT / "systemd/user/systemd-failed-watch.service")
    assert service["Service"]["Type"] == "oneshot"
    assert service["Service"]["ExecStart"] == "%h/bin/systemd-failed-watch"

    timer = ConfigParser(interpolation=None)
    assert timer.read(ROOT / "systemd/user/systemd-failed-watch.timer")
    assert timer["Timer"]["OnBootSec"] == "2min"
    assert timer["Timer"]["OnUnitActiveSec"] == "5min"
    assert timer["Timer"]["Unit"] == "systemd-failed-watch.service"
    assert timer["Install"]["WantedBy"] == "timers.target"

    setup_text = (ROOT / "setup.sh").read_text(encoding="utf-8")
    assert "run systemctl --user enable --now systemd-failed-watch.timer" in setup_text
    docs_text = (ROOT / "docs/setup.md").read_text(encoding="utf-8")
    watch_idx = docs_text.index("systemd-failed-watch.timer")
    watch_excerpt = docs_text[watch_idx : watch_idx + 500]
    assert "~/bin/systemd-failed-watch" in watch_excerpt
    assert "shell,systemd --enable-user-timers" in watch_excerpt


def test_binary_and_nul_journal_bytes_do_not_crash_or_drop_state(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.set_failed(["a-good.service", "b-binary.service", "c-nul.service", "d-after.service"])
    host.set_show(
        {
            "a-good.service": {"InvocationID": "a1" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
            "b-binary.service": {"InvocationID": "b2" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
            "c-nul.service": {"InvocationID": "c3" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
            "d-after.service": {"InvocationID": "d4" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
        }
    )
    host.set_journal({"a-good.service": "ok err", "d-after.service": "after err"})
    host.set_journal_raw(
        {
            "b-binary.service": b"bad utf8 \xff\xfe tail\n",
            "c-nul.service": b"before\x00after\n",
        }
    )

    result = host.run()
    assert result.returncode == 0, result.stderr
    sent = host.notifications()
    assert len(sent) == 4
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {
        "a-good.service": "a1" * 16,
        "b-binary.service": "b2" * 16,
        "c-nul.service": "c3" * 16,
        "d-after.service": "d4" * 16,
    }


def test_padded_self_unit_ignored_and_corrupt_state_rewritten_on_clean_host(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.state_file.parent.mkdir(parents=True, exist_ok=True)
    host.state_file.write_text("{corrupt", encoding="utf-8")
    host.set_failed([" systemd-failed-watch.service "])

    result = host.run()
    assert result.returncode == 0, result.stderr
    assert host.notifications() == []
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {}


def test_notify_timeout_aborts_remaining_deliveries_and_preserves_state(tmp_path: Path) -> None:
    host = FakeHost(tmp_path)
    host.state_file.parent.mkdir(parents=True, exist_ok=True)
    host.state_file.write_text(json.dumps({"kept.service": "k1" * 16}), encoding="utf-8")
    host.set_failed(["a-sent.service", "b-hang.service", "c-deferred.service", "kept.service"])
    host.set_show(
        {
            "a-sent.service": {"InvocationID": "a1" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
            "b-hang.service": {"InvocationID": "b2" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
            "c-deferred.service": {"InvocationID": "c3" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
            "kept.service": {"InvocationID": "k1" * 16, "ExecMainStartTimestamp": "", "Result": "exit-code"},
        }
    )
    host.set_journal({"a-sent.service": "a err", "b-hang.service": "b err", "c-deferred.service": "c err"})
    host.set_notify_sleeps([0, 2.0, 0])

    result = host.run(extra_env={"SYSTEMD_FAILED_WATCH_NOTIFY_TIMEOUT": "0.2"})
    assert result.returncode == 0, result.stderr
    # Only a-sent and b-hang attempted; c-deferred skipped after b-hang timed out.
    assert len(host.notifications()) == 2
    assert json.loads(host.state_file.read_text(encoding="utf-8")) == {
        "a-sent.service": "a1" * 16,
        "kept.service": "k1" * 16,
    }
