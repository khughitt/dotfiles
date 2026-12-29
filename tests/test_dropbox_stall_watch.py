"""bin/dropbox-stall-watch against a fake client on a socket, with the time passed in."""

from configparser import ConfigParser
import contextlib
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import tomllib

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "bin" / "dropbox-stall-watch"
MINUTE, HOUR = 60, 3600


def load_script():
    loader = SourceFileLoader("dropbox_stall_watch", str(SCRIPT))
    module = module_from_spec(spec_from_loader(loader.name, loader))
    sys.modules[loader.name] = module  # dataclasses look their module up
    sys.dont_write_bytecode = True
    loader.exec_module(module)
    return module


watch = load_script()


class Dropbox:
    """A folder tree, a client that answers for it, and the watcher's state and alerts."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.root = home / "Dropbox"
        self.root.mkdir()
        (home / ".dropbox").mkdir()
        (home / ".dropbox" / "info.json").write_text(json.dumps({"personal": {"path": str(self.root)}}))
        self.socket_path = home / ".dropbox" / "command_socket"
        self.waiting: set[str] = set()
        self.says = "Up to date"
        self.answer = None  # replaces the answer for a path when it returns one
        self.noticed: set[str] | None = None  # when set, a file not in it reads syncing by itself
        self.asked: list[str] = []
        self.now = 1_000_000.0
        self.state = watch.State()
        self.alerts: list[tuple[str, str]] = []
        self.can_alert = True
        self.server = None
        self.start()

    def start(self) -> None:
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(self.socket_path))
        self.server.listen()
        threading.Thread(target=self.accept, args=[self.server], daemon=True).start()

    def stop(self) -> None:
        if self.server:
            self.server.shutdown(socket.SHUT_RDWR)
            self.server.close()
            self.server = None

    def accept(self, server) -> None:
        while True:
            try:
                connection, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=self.serve, args=[connection], daemon=True).start()

    def serve(self, connection) -> None:
        with connection, connection.makefile("rb") as lines, contextlib.suppress(OSError):
            request = []
            for line in lines:
                if line != b"done\n":
                    request.append(os.fsdecode(line).rstrip("\n"))
                    continue
                connection.sendall(self.reply(request).encode() + b"done\n")
                request = []

    def reply(self, request: list[str]) -> str:
        if request[0] == "get_dropbox_status":
            special = self.answer and self.answer("client")
            return special or f"ok\nstatus\t{self.says}\n"
        path = Path(request[1].removeprefix("path\t"))
        name = str(path.relative_to(self.root))
        self.asked.append(name)
        if special := self.answer and self.answer(name):
            return special
        if not os.path.lexists(path):
            return "notok\nThe 'path' argument does not exist\n"
        syncing = any(name in (item, ".") or item.startswith(f"{name}/") for item in self.waiting)
        if self.noticed is not None and (path.is_symlink() or not path.is_dir()) and name not in self.noticed:
            syncing = True
        return f"ok\nstatus\t{'syncing' if syncing else 'up to date'}\n"

    def write(self, name: str, text: str = "x") -> str:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        os.utime(path, (self.now - 1, self.now - 1))  # just before the last check
        return name

    def stop_noticing(self) -> None:
        """From now on a new file reads syncing while its folders and the client look finished."""
        self.noticed = {str(path.relative_to(self.root)) for path in self.root.rglob("*") if not path.is_dir()}

    def test_files(self) -> list[str]:
        return sorted(path.name for path in (self.root / watch.TEST_FOLDER).glob("*"))

    def wait_for(self, *names: str) -> None:
        self.waiting = {self.write(name) if not (self.root / name).exists() else name for name in names}

    def check(self, after: float = 15 * MINUTE, limit: float = 60.0) -> None:
        self.now += after
        self.asked.clear()
        self.state = watch.check(self.state, self.socket_path, str(self.root), self.now, limit)
        watch.alert(self.state, self.send)

    def checks(self, hours: float) -> None:
        for _ in range(int(hours * 4)):
            self.check()

    def send(self, summary: str, body: str) -> bool:
        if self.can_alert:
            self.alerts.append((summary, body))
        return self.can_alert

    def stuck(self) -> set[str]:
        return set(self.state.stuck())

    def asked_about(self) -> list[str]:
        """What the last check asked about, without its test file."""
        return [name for name in self.asked if not name.startswith(watch.TEST_FOLDER)]


@pytest.fixture
def dropbox(monkeypatch):
    # An inode's change time cannot be set, so the modification time stands in for it.
    monkeypatch.setattr(watch, "changed_at", lambda info: info.st_mtime_ns, raising=False)
    # A socket's path must stay under 108 bytes, which pytest's own directories can exceed.
    with tempfile.TemporaryDirectory(prefix="dbx-", dir="/tmp") as home:
        fake = Dropbox(Path(home).resolve())
        yield fake
        fake.stop()


def test_each_file_is_asked_about_once_when_it_is_fifteen_minutes_old(dropbox) -> None:
    dropbox.checks(0.5)
    dropbox.write("a/file")
    dropbox.check(after=14 * MINUTE)
    assert dropbox.asked_about() == ["."]
    dropbox.check(after=2 * MINUTE)
    assert dropbox.asked_about() == [".", "a/file"]
    dropbox.check()
    assert dropbox.asked_about() == ["."]
    assert dropbox.state.items == {} and dropbox.alerts == [] and dropbox.state.complete


def test_forgotten_files_raise_one_alert_after_an_hour_and_one_reminder_a_day(dropbox) -> None:
    dropbox.wait_for("records/.git/objects/aa/one", "records/.git/objects/bb/two")
    dropbox.check()
    dropbox.checks(0.75)
    assert dropbox.stuck() == set() and dropbox.alerts == []
    dropbox.check()
    assert dropbox.stuck() == dropbox.waiting
    [(summary, body)] = dropbox.alerts
    assert summary == f"Dropbox has not finished syncing 2 items for 1 hour ({socket.gethostname()})"
    assert body.startswith('In records/.git/objects. The client says "Up to date".\n')
    dropbox.checks(23.75)
    assert len(dropbox.alerts) == 1
    dropbox.check()
    assert len(dropbox.alerts) == 2 and "for 25 hours" in dropbox.alerts[1][0]


def test_a_queue_that_never_moves_is_reported_after_twelve_hours(dropbox) -> None:
    dropbox.says = "Uploading 3500 files..."
    dropbox.wait_for("photos/one")
    dropbox.check()
    dropbox.checks(11.75)
    assert dropbox.alerts == []
    dropbox.check()
    assert "for 12 hours" in dropbox.alerts[0][0] and "Uploading 3500 files..." in dropbox.alerts[0][1]


def test_a_stuck_item_stays_stuck_while_the_client_reports_other_work(dropbox) -> None:
    dropbox.wait_for("a/one")
    dropbox.checks(1.25)
    for says in ("Syncing...", "Up to date", "Indexing...", "Up to date"):
        dropbox.says = says
        dropbox.check()
        assert dropbox.stuck() == {"a/one"}
    assert len(dropbox.alerts) == 1


def test_an_hour_of_waiting_counts_only_once_the_client_says_it_is_done(dropbox) -> None:
    dropbox.says = "Syncing..."
    dropbox.wait_for("a/one")
    dropbox.checks(3)
    assert dropbox.stuck() == set()
    dropbox.says = "Up to date"
    dropbox.check()
    assert dropbox.stuck() == {"a/one"}


def test_a_folder_stuck_by_itself_is_an_item(dropbox) -> None:
    dropbox.write("a/folder/done")
    dropbox.wait_for("a/folder")
    dropbox.checks(1.25)
    assert dropbox.stuck() == {"a/folder"}
    assert dropbox.alerts[0][1].startswith("In a. ")


def test_a_remembered_folder_gives_way_to_the_file_syncing_inside_it(dropbox) -> None:
    dropbox.write("a/folder/one")
    dropbox.wait_for("a/folder")
    dropbox.checks(0.75)
    dropbox.wait_for("a/folder/one")
    dropbox.check()
    assert set(dropbox.state.items) == {"a/folder/one"}
    assert dropbox.state.items["a/folder/one"].waited == 0


def test_a_busy_folder_whose_files_come_and_go_never_counts_as_stuck(dropbox) -> None:
    folder = dropbox.root / "objects"
    folder.mkdir()
    for number in range(12):
        (folder / f"f{number}").write_text("x")
        dropbox.waiting = {"objects"} if number % 2 else {f"objects/f{number}"}
        dropbox.check()
        assert dropbox.stuck() == set()


def test_a_file_that_changes_starts_over(dropbox) -> None:
    dropbox.wait_for("a/one")
    dropbox.checks(1)
    dropbox.write("a/one", "longer than before")
    dropbox.check()
    assert dropbox.state.items["a/one"].waited == 0 and dropbox.alerts == []


def test_items_that_finish_leave_and_the_last_one_closes_the_stall(dropbox) -> None:
    dropbox.wait_for("a/one", "b/two")
    dropbox.checks(1.25)
    dropbox.wait_for("b/two", "c/new")
    dropbox.check()
    assert dropbox.stuck() == {"b/two"} and len(dropbox.alerts) == 1
    dropbox.wait_for("c/new")
    dropbox.check()
    assert not dropbox.state.stall
    dropbox.waiting = set()
    dropbox.check()
    assert dropbox.state.items == {}
    dropbox.wait_for("a/one")
    dropbox.checks(1.25)
    assert len(dropbox.alerts) == 2


@pytest.mark.parametrize("missing", [False, True], ids=["refused", "no socket"])
def test_a_stopped_client_closes_the_stall_and_starts_the_waits_over(dropbox, missing: bool) -> None:
    dropbox.wait_for("a/one")
    dropbox.checks(1.25)
    position = dropbox.state.position
    tests = dropbox.test_files()
    dropbox.stop()
    if missing:
        dropbox.socket_path.unlink()
    dropbox.check()
    assert dropbox.state.items["a/one"].waited == 0 and not dropbox.state.stall
    assert dropbox.stuck() == set() and len(dropbox.alerts) == 1
    assert dropbox.state.position == position and dropbox.test_files() == tests


@pytest.mark.parametrize("answer", ["ok\n", "ok\nstatus\tunwatched\n", "notok\nnot ready\n", "slow"])
def test_a_client_that_does_not_answer_for_the_root_changes_nothing(dropbox, monkeypatch, answer: str) -> None:
    monkeypatch.setattr(watch, "QUERY_TIMEOUT_S", 0.05)
    dropbox.wait_for("a/one")
    dropbox.checks(1.25)

    def reply(name: str) -> str | None:
        if answer == "slow":
            time.sleep(0.1)
        return None if answer == "slow" or name != "." else answer

    dropbox.answer = reply
    dropbox.check()
    assert dropbox.state.stall and dropbox.stuck() == {"a/one"} and not dropbox.state.complete
    assert dropbox.state.items["a/one"].waited == 75 * MINUTE


def test_a_connection_that_would_block_is_busy_not_stopped(dropbox) -> None:
    dropbox.wait_for("a/one")
    dropbox.checks(1.25)
    dropbox.stop()
    dropbox.socket_path.unlink()
    with socket.socket(socket.AF_UNIX) as full, socket.socket(socket.AF_UNIX) as first:
        full.bind(str(dropbox.socket_path))
        full.listen(0)
        first.connect(str(dropbox.socket_path))
        dropbox.check(limit=0.2)
    assert dropbox.state.stall and not dropbox.state.complete


def test_an_unread_overall_status_makes_nothing_newly_stuck_after_an_hour(dropbox, monkeypatch) -> None:
    monkeypatch.setattr(watch, "QUERY_TIMEOUT_S", 0.05)
    dropbox.wait_for("a/one")
    dropbox.answer = lambda name: time.sleep(0.1) if name == "client" else None
    dropbox.checks(2)
    assert dropbox.stuck() == set() and dropbox.state.items["a/one"].waited == 105 * MINUTE
    dropbox.answer = None
    dropbox.check()
    assert dropbox.stuck() == {"a/one"}


def test_sleep_adds_at_most_half_an_hour_and_keeps_an_open_stall(dropbox) -> None:
    dropbox.wait_for("a/one")
    dropbox.check()
    dropbox.check(after=9 * HOUR)
    assert dropbox.state.items["a/one"].waited == 30 * MINUTE and dropbox.alerts == []
    dropbox.checks(0.5)
    assert len(dropbox.alerts) == 1
    dropbox.check(after=9 * HOUR)
    assert dropbox.stuck() == {"a/one"} and len(dropbox.alerts) == 1


def test_a_check_cut_short_keeps_what_it_did_not_reach(dropbox) -> None:
    names = [f"a/{number:02}" for number in range(12)]
    dropbox.wait_for(*names)
    dropbox.checks(1.25)
    assert len(dropbox.stuck()) == 12
    dropbox.answer = lambda name: time.sleep(0.02)
    dropbox.now += watch.REMIND_AFTER_S
    dropbox.check(limit=0.1)
    assert not dropbox.state.complete and dropbox.stuck() == set(names)
    assert "at least 12 items" in dropbox.alerts[-1][0]


def test_an_item_not_reached_is_kept_but_does_not_become_stuck(dropbox) -> None:
    dropbox.wait_for("a/one")
    dropbox.checks(1)
    dropbox.answer = lambda name: time.sleep(0.2) if name == "a/one" else None
    dropbox.check(limit=0.1)
    assert dropbox.state.items["a/one"].waited == HOUR
    assert dropbox.stuck() == set() and dropbox.alerts == []


def test_a_folder_whose_children_were_not_all_asked_is_not_an_item(dropbox) -> None:
    dropbox.write("a/folder/one")
    dropbox.wait_for("a/folder")
    dropbox.answer = lambda name: time.sleep(0.2) if name == "a/folder/one" else None
    dropbox.check(limit=0.1)
    assert dropbox.state.items == {} and not dropbox.state.complete


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every folder")
def test_a_folder_that_cannot_be_read_keeps_the_stall_open(dropbox) -> None:
    dropbox.write("a/folder/one")
    dropbox.wait_for("a/folder")
    dropbox.checks(1.25)
    (dropbox.root / "a/folder").chmod(0)
    try:
        dropbox.check()
    finally:
        (dropbox.root / "a/folder").chmod(0o755)
    assert dropbox.stuck() == {"a/folder"} and not dropbox.state.complete


@pytest.mark.parametrize("stuck", ["a/one", "a/sub/one"])
def test_a_folder_too_large_for_one_check_still_raises_an_alert(dropbox, stuck: str) -> None:
    for number in range(60):
        dropbox.write(f"a/done{number}")
    dropbox.wait_for(stuck)
    dropbox.answer = lambda name: time.sleep(0.002)
    for _ in range(60):  # a check reaches roughly half of the folder
        dropbox.check(limit=0.07)
        assert not dropbox.state.complete
        if dropbox.alerts:
            break
    assert dropbox.stuck() == {stuck}


def test_the_longest_waiting_items_are_asked_first(dropbox) -> None:
    dropbox.wait_for("z/old")
    dropbox.check()
    dropbox.wait_for("z/old", "a/new")
    dropbox.check()
    dropbox.check()
    assert dropbox.asked_about()[:3] == [".", "z/old", "a/new"]
    dropbox.write("b/file")
    dropbox.check()
    asked = dropbox.asked_about()
    assert asked[:4] == [".", "z/old", "a/new", "b/file"] and "z" in asked[4:]  # the walk comes last


def test_a_stall_that_closes_beside_other_work_can_open_again_with_an_alert(dropbox) -> None:
    dropbox.wait_for("a/one")
    dropbox.checks(1.25)
    dropbox.wait_for("b/other")
    dropbox.check()
    assert not dropbox.state.stall
    dropbox.checks(1)
    assert dropbox.stuck() == {"b/other"} and len(dropbox.alerts) == 2


def test_an_incomplete_check_does_not_close_the_stall(dropbox) -> None:
    dropbox.wait_for("a/one")
    dropbox.checks(1.25)
    dropbox.waiting = {"b/slow"}
    dropbox.write("b/slow")
    dropbox.answer = lambda name: time.sleep(0.2) if name == "b/slow" else None
    dropbox.check(limit=0.1)
    assert dropbox.stuck() == set() and dropbox.state.stall
    dropbox.answer = None
    dropbox.check()
    assert not dropbox.state.stall


def test_the_root_by_itself_is_never_an_item(dropbox) -> None:
    dropbox.waiting = {"."}
    dropbox.check()
    assert dropbox.state.items == {} and dropbox.state.complete


def test_a_name_with_a_line_break_is_not_asked_about(dropbox) -> None:
    dropbox.wait_for("a/two\nlines")
    dropbox.check()
    assert not any(name.startswith("a/") for name in dropbox.asked)
    assert dropbox.state.items == {} and not dropbox.state.complete


def test_a_refused_overall_status_is_not_taken_for_idle(dropbox) -> None:
    dropbox.wait_for("a/one")
    dropbox.answer = lambda name: "notok\nnot now\n" if name == "client" else None
    dropbox.checks(12.25)
    assert "The client's own status could not be read." in dropbox.alerts[0][1]


def test_the_message_for_items_at_the_top_and_an_idle_client(dropbox) -> None:
    dropbox.says = ""
    dropbox.wait_for("one", "b/two")
    dropbox.checks(12.25)
    assert dropbox.alerts[0][1].startswith('In Dropbox itself. The client says "Idle".')


def test_symlinks_are_not_followed(dropbox) -> None:
    outside = dropbox.home / "outside"
    outside.mkdir()
    (outside / "file").write_text("x")
    (dropbox.root / "link").symlink_to(outside)
    dropbox.waiting = {"link/file", "link"}
    dropbox.check()
    assert set(dropbox.state.items) == {"link"}

    dropbox.wait_for("folder/file")
    dropbox.check()
    (dropbox.root / "folder/file").unlink()
    (dropbox.root / "folder").rmdir()
    (dropbox.root / "folder").symlink_to(outside)
    dropbox.waiting = {"folder/file"}
    dropbox.check()
    assert "folder/file" not in dropbox.asked


def test_an_item_that_vanishes_during_the_check_is_forgotten(dropbox) -> None:
    dropbox.wait_for("a/one", "a/two")
    dropbox.checks(0.5)

    def reply(name: str) -> None:
        if name == "a/one":
            (dropbox.root / "a/one").unlink(missing_ok=True)

    dropbox.answer = reply
    dropbox.check()
    assert "a/one" not in dropbox.state.items and "a/two" in dropbox.state.items


def test_forgotten_files_are_found_beside_a_test_file_that_syncs(dropbox) -> None:
    dropbox.checks(0.5)
    names = {dropbox.write(f"records/.git/objects/{number:02x}/x") for number in range(16)}
    dropbox.answer = lambda name: "ok\nstatus\tsyncing\n" if name in names else None
    dropbox.checks(1)
    assert dropbox.alerts == []
    dropbox.check()
    [(summary, body)] = dropbox.alerts
    assert summary.startswith("Dropbox has not finished syncing 16 items for 1 hour")
    assert body.startswith("In records/.git/objects.") and dropbox.state.test.waited == 0


def test_forgotten_files_are_reported_again_after_a_restart_that_does_not_help(dropbox) -> None:
    dropbox.checks(0.5)
    dropbox.stop_noticing()
    dropbox.write("a/one")
    dropbox.checks(1.25)
    assert dropbox.stuck() == {"a/one"} and len(dropbox.alerts) == 1
    dropbox.stop()
    dropbox.check()
    assert not dropbox.state.stall
    dropbox.socket_path.unlink()
    dropbox.start()
    dropbox.checks(0.75)
    assert len(dropbox.alerts) == 1
    dropbox.check()
    assert dropbox.stuck() == {"a/one"} and len(dropbox.alerts) == 2


def test_files_from_before_a_long_sleep_are_still_asked_about(dropbox) -> None:
    dropbox.checks(0.5)
    dropbox.stop_noticing()
    dropbox.write("a/one")
    dropbox.check(after=5 * 24 * HOUR)
    assert set(dropbox.state.items) == {"a/one"} and dropbox.state.items["a/one"].waited == 0


def test_a_client_that_notices_nothing_is_reported_by_the_test_file(dropbox) -> None:
    dropbox.check()
    dropbox.stop_noticing()
    dropbox.noticed -= {f"{watch.TEST_FOLDER}/{name}" for name in dropbox.test_files()}
    dropbox.checks(0.75)
    assert dropbox.alerts == [] and watch.report(dropbox.state).endswith("; 0 items syncing).")
    dropbox.check()
    [(summary, body)] = dropbox.alerts
    assert summary == f"Dropbox has not synced a test file for 1 hour ({socket.gethostname()})"
    assert body == (
        'New files on this host are probably not reaching your others. The client says "Up to date".\n'
        "Try restarting the client. Details: dropbox-stall-watch --report"
    )
    report = watch.report(dropbox.state)
    assert report.startswith("Dropbox has not synced a test file for 1 hour")
    assert "app-dropbox@autostart.service" in report and "lsof" not in report
    dropbox.noticed = None
    dropbox.check()
    assert not dropbox.state.stall and len(dropbox.alerts) == 1


def test_a_test_file_in_a_busy_queue_waits_twelve_hours(dropbox) -> None:
    dropbox.says = "Uploading 3500 files..."
    dropbox.stop_noticing()
    dropbox.check()
    dropbox.checks(11.75)
    assert dropbox.alerts == []
    dropbox.check()
    assert "a test file for 12 hours" in dropbox.alerts[0][0]


def test_files_stuck_beside_the_test_file_are_named_without_it(dropbox) -> None:
    dropbox.checks(0.5)
    dropbox.stop_noticing()
    dropbox.write("a/b/one")
    dropbox.checks(1.5)
    summary, body = watch.message(dropbox.state)
    assert "1 item for 1 hour" in summary and body.startswith("In a/b. ") and dropbox.state.test.stuck


def test_a_test_file_that_synced_is_replaced_and_leftovers_go(dropbox) -> None:
    host = socket.gethostname()
    for name in (f"{host}-1", f"{host}-2", "other-1", f"{host}-x", f"{host}-2-1"):
        dropbox.write(f"{watch.TEST_FOLDER}/{name}")
    dropbox.check()
    others = {"other-1", f"{host}-x", f"{host}-2-1"}
    assert set(dropbox.test_files()) == others | {f"{host}-{int(dropbox.now)}"}
    assert f"{watch.TEST_FOLDER}/{host}-2" in dropbox.asked
    assert host in (dropbox.root / watch.TEST_FOLDER / f"{host}-{int(dropbox.now)}").read_text()
    dropbox.check(after=0)
    dropbox.check(after=-60)
    assert set(dropbox.test_files()) == others | {f"{host}-{int(dropbox.now) + 62}"}


def test_a_waiting_test_file_stays_and_a_deleted_one_is_written_again(dropbox) -> None:
    dropbox.stop_noticing()
    dropbox.check()
    [name] = dropbox.test_files()
    dropbox.checks(0.5)
    assert dropbox.test_files() == [name] and dropbox.state.test.waited == 30 * MINUTE
    (dropbox.root / watch.TEST_FOLDER / name).unlink()
    dropbox.check()
    assert dropbox.test_files() != [name] and dropbox.state.test.waited == 0


def test_leftovers_go_while_the_newest_test_file_waits(dropbox) -> None:
    host = socket.gethostname()
    for number in (8, 9, 10):
        dropbox.write(f"{watch.TEST_FOLDER}/{host}-{number}")
    dropbox.wait_for(f"{watch.TEST_FOLDER}/{host}-10")
    dropbox.check()
    assert dropbox.test_files() == [f"{host}-10"]


def test_a_test_file_not_reached_waits_on_but_does_not_become_stuck(dropbox) -> None:
    dropbox.stop_noticing()
    dropbox.checks(1)
    dropbox.answer = lambda name: time.sleep(0.2) if name.startswith(watch.TEST_FOLDER) else None
    dropbox.check(limit=0.1)
    assert dropbox.state.test.waited == HOUR and not dropbox.state.test.stuck and dropbox.alerts == []


def test_a_test_file_the_client_refuses_is_kept_and_reported(dropbox, capsys) -> None:
    dropbox.check()
    dropbox.answer = lambda name: "notok\nnot known\n" if name.startswith(watch.TEST_FOLDER) else None
    kept = dropbox.test_files()
    dropbox.check()
    assert dropbox.test_files() == kept and dropbox.state.test is None and dropbox.state.complete
    assert "the client does not know it" in watch.report(dropbox.state)
    assert "the test file is of no use" in capsys.readouterr().err


def test_an_ignored_test_file_counts_for_nothing_and_is_reported(dropbox) -> None:
    dropbox.wait_for("a/one")
    dropbox.checks(1.25)
    ignored = lambda name: "ok\nstatus\tignored\n" if name.startswith(watch.TEST_FOLDER) else None
    dropbox.answer = ignored
    dropbox.waiting = set()
    dropbox.check()
    assert dropbox.state.complete and not dropbox.state.stall and dropbox.state.test is None
    kept = dropbox.test_files()
    dropbox.check()
    assert dropbox.test_files() == kept and not dropbox.state.failed
    report = watch.report(dropbox.state)
    assert report.startswith("No stall on record") and 'The test file is of no use: it reads "ignored".' in report


def test_a_busy_client_leaves_the_test_file_and_the_list_alone(dropbox) -> None:
    dropbox.stop_noticing()
    dropbox.checks(0.5)
    tests, position = dropbox.test_files(), dropbox.state.position
    dropbox.answer = lambda name: "ok\nstatus\tunwatched\n"
    dropbox.check()
    assert dropbox.test_files() == tests and dropbox.state.position == position
    assert dropbox.state.test.waited == 30 * MINUTE and not dropbox.state.complete


def test_no_test_file_is_written_for_a_client_that_is_stopped_or_busy(dropbox) -> None:
    dropbox.answer = lambda name: "ok\nstatus\tunwatched\n"
    dropbox.check()
    dropbox.stop()
    dropbox.check()
    assert not (dropbox.root / watch.TEST_FOLDER).exists()


def test_the_list_passes_over_the_test_folder(dropbox) -> None:
    dropbox.checks(0.5)
    other = dropbox.write(f"{watch.TEST_FOLDER}/other-7")
    dropbox.check()
    assert other not in dropbox.asked


def test_the_walk_passes_over_the_test_folder(dropbox) -> None:
    dropbox.check()
    dropbox.wait_for(*(f"{watch.TEST_FOLDER}/{name}" for name in (*dropbox.test_files(), "other-7")), "a/one")
    dropbox.checks(0.5)
    assert set(dropbox.state.items) == {"a/one"}
    assert watch.TEST_FOLDER not in dropbox.asked and f"{watch.TEST_FOLDER}/other-7" not in dropbox.asked
    dropbox.waiting -= {"a/one"}
    dropbox.check()
    assert dropbox.state.items == {} and dropbox.state.complete


def test_sockets_and_pipes_are_never_items(dropbox) -> None:
    dropbox.checks(0.5)
    dropbox.stop_noticing()
    os.mkfifo(dropbox.root / "pipe")
    os.utime(dropbox.root / "pipe", (dropbox.now - 1, dropbox.now - 1))
    dropbox.wait_for("a/one")
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(dropbox.root / "a/server"))
        os.utime(dropbox.root / "a/server", (dropbox.now - 1, dropbox.now - 1))
        dropbox.state.items["pipe"] = watch.Item(0, (dropbox.root / "pipe").lstat().st_mtime_ns, HOUR, True)
        for _ in range(3):
            dropbox.check()
            assert set(dropbox.state.items) == {"a/one"}
            assert not {"pipe", "a/server"} & set(dropbox.asked)


def test_ignored_folders_are_not_listed_and_symlinks_are(dropbox) -> None:
    dropbox.checks(0.5)
    dropbox.stop_noticing()
    dropbox.write("cache/deep/file")
    os.setxattr(dropbox.root / "cache", watch.IGNORED, b"1")
    outside = dropbox.home / "outside"
    outside.mkdir()
    (outside / "file").write_text("x")
    (dropbox.root / "link").symlink_to(outside)
    os.utime(dropbox.root / "link", (dropbox.now - 1, dropbox.now - 1), follow_symlinks=False)
    dropbox.check()
    assert set(dropbox.state.items) == {"link"} and dropbox.asked_about() == [".", "link"]


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every folder")
def test_what_cannot_be_listed_does_not_hold_the_list(dropbox, capsys) -> None:
    dropbox.checks(0.5)
    dropbox.stop_noticing()
    dropbox.write("shut/file")
    dropbox.write("two\nlines")
    dropbox.write("one")
    (dropbox.root / "shut").chmod(0)
    try:
        dropbox.check()
    finally:
        (dropbox.root / "shut").chmod(0o755)
    assert set(dropbox.state.items) == {"one"} and dropbox.state.complete
    assert dropbox.state.position == (int((dropbox.now - 15 * MINUTE) * 1e9), "")
    assert "shut" in capsys.readouterr().err


def test_a_list_cut_short_goes_on_where_it_stopped(dropbox) -> None:
    dropbox.checks(0.5)
    dropbox.stop_noticing()
    names = [dropbox.write(f"a/{number:02}") for number in range(20)]  # all at one time
    dropbox.answer = lambda name: time.sleep(0.02)
    checks = 0
    while dropbox.state.position[1] or not checks:
        dropbox.check(limit=0.25 + 0.021 * len(dropbox.state.items))
        checks += 1
        assert checks < 30
    assert checks > 1 and set(dropbox.state.items) == set(names)


def test_running_out_of_time_while_listing_keeps_the_position(dropbox, monkeypatch) -> None:
    dropbox.checks(0.5)
    position = dropbox.state.position
    for name in ("a/one", "b/one"):
        os.utime(dropbox.root / dropbox.write(name), (0, 0))  # nothing to ask about
    monkeypatch.setattr(watch, "changed_at", lambda info: time.sleep(0.3) or info.st_mtime_ns)
    dropbox.check(limit=0.2)
    assert dropbox.state.position == position and not dropbox.state.complete


def test_a_position_in_the_future_starts_over(dropbox) -> None:
    dropbox.checks(0.5)
    dropbox.write("a/one")
    dropbox.state.position = (int((dropbox.now + 24 * HOUR) * 1e9), "")
    dropbox.check()
    assert "a/one" in dropbox.asked


def test_a_stall_too_large_to_remember_stays_open_until_it_is_over(dropbox, monkeypatch) -> None:
    monkeypatch.setattr(watch, "MAX_ITEMS", 5)
    dropbox.checks(0.5)
    dropbox.stop_noticing()
    names = [dropbox.write(f"a/{number:02}") for number in range(12)]
    dropbox.checks(1.25)
    assert len(dropbox.state.items) == 5 and not dropbox.state.complete
    assert "at least 5 items" in dropbox.alerts[0][0]
    assert not set(names[5:]) & set(dropbox.asked)
    dropbox.noticed |= set(names[:5])
    dropbox.check()
    assert set(dropbox.state.items) == set(names[5:10]) and dropbox.state.stall
    dropbox.noticed = None
    dropbox.check()
    assert dropbox.state.complete and dropbox.state.items == {} and not dropbox.state.stall


def test_a_walk_that_meets_the_limit_is_incomplete(dropbox, monkeypatch, capsys) -> None:
    monkeypatch.setattr(watch, "MAX_ITEMS", 5)
    dropbox.wait_for(*(f"a/{number:02}" for number in range(12)))
    for name in dropbox.waiting:
        os.utime(dropbox.root / name, (0, 0))  # too old for the list
    dropbox.checks(1.25)
    assert len(dropbox.state.items) == 5 and "at least 5 items" in dropbox.alerts[0][0]
    assert "more than 5 items are waiting" in capsys.readouterr().err
    dropbox.wait_for(*sorted(dropbox.state.items))
    dropbox.check()
    assert dropbox.state.complete


def test_remembered_folders_stay_when_the_limit_is_met_before_them(dropbox, monkeypatch) -> None:
    monkeypatch.setattr(watch, "MAX_ITEMS", 6)
    folders = {"a/f1", "a/f2", "a/f3"}
    for folder in folders:
        dropbox.write(f"{folder}/one")
        dropbox.write(f"{folder}/two")
    dropbox.wait_for(*folders, "b/one", "b/two", "b/three")
    dropbox.checks(1.25)
    assert folders < dropbox.stuck()
    first = min(folders, key=lambda name: list(dropbox.state.items).index(name))
    dropbox.waiting |= {f"{first}/one", f"{first}/two"}
    dropbox.check()
    assert folders - {first} < dropbox.stuck() and not dropbox.state.complete
    dropbox.waiting = folders - {first}
    dropbox.check()
    assert dropbox.stuck() == folders - {first} and dropbox.state.stall


def test_more_items_saved_than_the_limit_are_all_kept(dropbox, monkeypatch) -> None:
    dropbox.wait_for(*(f"a/{number:02}" for number in range(8)))
    dropbox.check()
    monkeypatch.setattr(watch, "MAX_ITEMS", 5)
    dropbox.check()
    assert len(dropbox.state.items) == 8 and dropbox.state.complete
    dropbox.checks(0.75)
    assert len(dropbox.stuck()) == 8


def test_the_list_goes_by_the_inode_change_time(tmp_path) -> None:
    script = load_script()
    (tmp_path / "old").write_text("x")
    os.utime(tmp_path / "old", (0, 0))
    assert abs(script.changed_at((tmp_path / "old").lstat()) / 1e9 - time.time()) < 60


def test_an_alert_that_cannot_be_sent_is_tried_again(dropbox) -> None:
    dropbox.can_alert = False
    dropbox.wait_for("a/one")
    dropbox.checks(1.5)
    dropbox.can_alert = True
    dropbox.check()
    dropbox.check()
    assert len(dropbox.alerts) == 1


def run(dropbox, *arguments: str, notify_status: int | None = 0, status: int = 0) -> subprocess.CompletedProcess[str]:
    """The installed command itself, with an environment of its own."""
    programs = dropbox.home / "bin"
    programs.mkdir(exist_ok=True)
    (programs / "notify-send").unlink(missing_ok=True)
    if notify_status is not None:
        (programs / "notify-send").write_text(
            f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{dropbox.home}/sent"\nexit {notify_status}\n'
        )
        (programs / "notify-send").chmod(0o755)
    done = subprocess.run(
        [sys.executable, "-B", str(SCRIPT), *arguments],
        env={"PATH": str(programs), "HOME": str(dropbox.home), "LANG": "C.UTF-8", "TZ": "UTC"},
        capture_output=True, text=True, timeout=20, check=False,
    )
    assert done.returncode == status, done.stderr
    return done


def state_file(dropbox) -> Path:
    return dropbox.home / ".local/state/dotfiles/dropbox-stall-watch.json"


def test_the_command_saves_alerts_and_reports(dropbox) -> None:
    assert run(dropbox, "--report").stdout == "No check has run yet.\n"
    odd = os.fsdecode(b"a/caf\xe9 & <b>")
    dropbox.wait_for("a/one")
    run(dropbox)
    assert run(dropbox, "--report").stdout.startswith("No stall on record (last check ")

    saved = json.loads(state_file(dropbox).read_text()) | {"stall": True}
    saved["items"]["a/one"]["waited"] = 3 * HOUR
    (dropbox.root / odd).touch()
    saved["items"][odd] = {"size": 0, "mtime_ns": 0, "waited": 5 * HOUR, "stuck": True}
    state_file(dropbox).write_text(json.dumps(saved))
    assert "a/caf\\udce9 & <b>" in run(dropbox, "--report").stdout

    failed = run(dropbox, notify_status=1)
    assert "trying again" in failed.stderr
    assert "trying again" in run(dropbox, notify_status=None).stderr
    (dropbox.home / "sent").unlink()
    run(dropbox)
    run(dropbox)
    sent = (dropbox.home / "sent").read_text()
    assert sent.count("Dropbox has not finished syncing 1 item for 3 hours") == 1
    assert "--urgency=critical" in sent

    dropbox.stop()  # the report must not need the client
    report = run(dropbox, "--report").stdout
    assert report.startswith("Dropbox has not finished syncing 1 item for 3 hours")
    assert "Never move the whole Dropbox" in report
    assert "a/one" in report and "app-dropbox@autostart.service" in report and "lsof +D" in report
    run(dropbox)
    assert run(dropbox, "--report").stdout.startswith("No stall on record")


def test_the_report_says_when_the_last_check_was_incomplete(dropbox) -> None:
    dropbox.check()
    assert "incomplete" not in watch.report(dropbox.state)
    dropbox.answer = lambda name: "ok\nstatus\tunsyncable\n"
    dropbox.check()
    line = watch.report(dropbox.state)
    assert line.startswith("No stall on record (last check ")
    assert "was incomplete, see journalctl --user -u dropbox-stall-watch" in line


def test_a_folder_name_that_is_not_utf8_is_escaped_in_the_alert(dropbox) -> None:
    dropbox.wait_for(os.fsdecode(b"caf\xe9/one"))
    run(dropbox)
    saved = json.loads(state_file(dropbox).read_text())
    for item in saved["items"].values():
        item["waited"] = 3 * HOUR
    state_file(dropbox).write_text(json.dumps(saved))
    run(dropbox)
    assert "In caf\\udce9. " in (dropbox.home / "sent").read_bytes().decode()


def test_a_damaged_state_starts_afresh(dropbox) -> None:
    run(dropbox)
    saved = json.loads(state_file(dropbox).read_text())
    wrong_type = json.dumps(saved | {"checked_at": "yesterday"})
    for text in ("{", "[]", '{"items": {"a": {"nonsense": 1}}}', '{"items": []}', wrong_type):
        state_file(dropbox).write_text(text)
        assert "starting afresh" in run(dropbox).stderr
        assert run(dropbox, "--report").stdout.startswith("No stall on record")


@pytest.mark.skipif(os.geteuid() == 0, reason="root writes everywhere")
def test_a_test_file_that_cannot_be_written_fails_the_run_after_the_alert(dropbox) -> None:
    dropbox.wait_for("a/one")
    run(dropbox)
    saved = json.loads(state_file(dropbox).read_text())
    saved["items"]["a/one"]["waited"] = 3 * HOUR
    state_file(dropbox).write_text(json.dumps(saved))
    folder = dropbox.root / watch.TEST_FOLDER
    folder.chmod(0o500)  # the synced test file can be neither replaced nor deleted
    try:
        failed = run(dropbox, status=1)
    finally:
        folder.chmod(0o700)
    assert "test file" in failed.stderr and "Permission denied" in failed.stderr
    assert (dropbox.home / "sent").read_text().count("1 item for 3 hours") == 1
    assert "The test file is of no use" in run(dropbox, "--report").stdout
    run(dropbox)
    assert "of no use" not in run(dropbox, "--report").stdout

    for path in folder.iterdir():
        path.unlink()
    folder.rmdir()
    folder.write_text("in the way")
    assert "test file" in run(dropbox, status=1).stderr


def test_state_from_before_the_test_file_is_still_read(dropbox) -> None:
    dropbox.wait_for("a/one")
    info = (dropbox.root / "a/one").lstat()
    state_file(dropbox).parent.mkdir(parents=True)
    state_file(dropbox).write_text(json.dumps({
        "checked_at": time.time() - 900, "complete": True, "client": ["Up to date"], "stall": True, "notified_at": 1.0,
        "items": {"a/one": {"size": info.st_size, "mtime_ns": info.st_mtime_ns, "waited": 9000.0, "stuck": True}},
    }))
    done = run(dropbox)
    assert "damaged" not in done.stderr
    saved = json.loads(state_file(dropbox).read_text())
    assert saved["items"]["a/one"]["waited"] > 9000 and saved["test"]["waited"] == 0 and saved["position"][1] == ""


def test_everything_remembered_is_saved(tmp_path) -> None:
    state = watch.State(
        5.0, False, ["Up to date"], {"a": watch.Item(1, 2, 3.0, True)}, True, 4.0,
        watch.TestFile("host-1", 6.0, True), "why", False, (7, "b/c"),
    )
    watch.save(tmp_path / "state.json", state)
    assert watch.load(tmp_path / "state.json") == state


def test_the_test_file_and_the_list_position_survive_between_runs(dropbox) -> None:
    dropbox.stop_noticing()
    run(dropbox)
    first = json.loads(state_file(dropbox).read_text())
    first["test"]["waited"] = 7200.0
    first["checked_at"] -= 900
    state_file(dropbox).write_text(json.dumps(first))
    run(dropbox)
    second = json.loads(state_file(dropbox).read_text())
    assert second["test"]["name"] == first["test"]["name"] and second["test"]["waited"] > 8000
    assert "a test file for 2 hours" in (dropbox.home / "sent").read_text()


def test_a_host_without_dropbox_does_nothing(dropbox) -> None:
    (dropbox.home / ".dropbox/info.json").unlink()
    done = run(dropbox)
    assert done.stdout == done.stderr == "" and not state_file(dropbox).exists()


def test_the_units_and_links_are_declared_and_setup_leaves_the_timer_off() -> None:
    common = tomllib.loads((ROOT / "install.toml").read_text())["links"]
    linux = tomllib.loads((ROOT / "install-linux.toml").read_text())["links"]
    assert common["~/bin/dropbox-stall-watch"] == "bin/dropbox-stall-watch"
    for unit in ("dropbox-stall-watch.service", "dropbox-stall-watch.timer"):
        assert linux[f"$XDG_CONFIG_HOME/systemd/user/{unit}"] == f"systemd/user/{unit}"

    service = ConfigParser(interpolation=None)
    assert service.read(ROOT / "systemd/user/dropbox-stall-watch.service")
    assert dict(service["Service"]) == {
        "type": "oneshot", "execstart": "%h/bin/dropbox-stall-watch", "timeoutstartsec": "120s",
        "nice": "19", "ioschedulingclass": "idle",
    }
    timer = ConfigParser(interpolation=None)
    assert timer.read(ROOT / "systemd/user/dropbox-stall-watch.timer")
    assert timer["Timer"]["OnBootSec"] == "5min" and timer["Timer"]["OnUnitActiveSec"] == "15min"
    assert timer["Install"]["WantedBy"] == "timers.target"
    assert "dropbox-stall-watch" not in (ROOT / "setup.sh").read_text()
