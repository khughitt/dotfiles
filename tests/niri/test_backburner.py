"""niri/scripts/backburner against a fake niri socket that keeps windows and workspaces."""

import copy
import fcntl
import json
from pathlib import Path
import socketserver
import subprocess
import threading

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "niri" / "scripts" / "backburner"

FAKE_NOTIFY = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$FAKE_NOTIFY_LOG"
"""


class FakeNiri:
    """The parts of niri's behaviour that matter here.

    Every output ends in an empty unnamed workspace. An unnamed workspace that is empty and
    unfocused disappears, and those after it are renumbered. An action that matches nothing
    succeeds. As a precaution, since real niri was not seen to do it, the query right after an
    action still answers with the state before it.
    """

    def __init__(self, windows, spaces):
        self.windows, self.spaces = windows, spaces
        self.next = max(w["id"] for w in spaces)
        self.ignores_moves = False
        self.before_move = lambda: None
        self.actions = []
        self.stale = None

    def answer(self, message):
        if message in ("Windows", "Workspaces"):
            view, self.stale = self.stale or (self.windows, self.spaces), None
            return {message: view[message == "Workspaces"]}
        (action, args), = message["Action"].items()
        self.actions.append(action)
        self.stale = copy.deepcopy((self.windows, self.spaces))
        self.settle()  # the switch animation ends between the query and the action
        target = next((w for w in self.spaces if {"Id": w["id"]} in args.values()), None)
        if action == "SetWorkspaceName":
            if target and all((w["name"] or "").lower() != args["name"].lower() for w in self.spaces):
                target["name"] = args["name"]
        elif action == "UnsetWorkspaceName":
            if target:
                target["name"] = None
        elif action == "MoveWindowToWorkspace":
            assert args["focus"] is False
            self.before_move()
            there = any(w["id"] == args["window_id"] for w in self.windows)
            if target and there and not self.ignores_moves:
                self.move(args["window_id"], target["id"])
        else:
            raise AssertionError(f"unexpected action: {message}")
        self.settle()
        return "Handled"

    def move(self, window_id, workspace_id):
        window = self.window(window_id)
        left = window["workspace_id"]
        window["workspace_id"] = workspace_id
        if window["is_focused"]:
            window["is_focused"] = False
            for other in [w for w in self.windows if w["workspace_id"] == left][:1]:
                other["is_focused"] = True

    def window(self, window_id):
        return next(w for w in self.windows if w["id"] == window_id)

    def settle(self):
        used = {w["workspace_id"] for w in self.windows}
        settled = []
        for output in sorted({w["output"] for w in self.spaces}):
            mine = sorted((w for w in self.spaces if w["output"] == output), key=lambda w: w["idx"])
            kept = [w for w in mine if w["id"] in used or w["name"] or w["is_focused"]]
            if mine[-1] in kept:
                self.next += 1
                mine.append({"id": self.next, "name": None, "output": output, "is_focused": False})
            for idx, w in enumerate([*kept, mine[-1]], 1):
                w["idx"] = idx
                settled.append(w)
        self.spaces = settled


class Desktop:
    def __init__(self, tmp_path):
        self.bin = tmp_path / "bin"
        self.runtime = tmp_path / "runtime"
        self.home = tmp_path / "home"
        for directory in (self.bin, self.runtime, self.home):
            directory.mkdir()
        (self.bin / "notify-send").write_text(FAKE_NOTIFY)
        (self.bin / "notify-send").chmod(0o755)
        self.notes = tmp_path / "notes"
        self.niri = FakeNiri(
            windows=[
                {"id": 11, "workspace_id": 1, "is_focused": True},
                {"id": 12, "workspace_id": 1, "is_focused": False},
                {"id": 21, "workspace_id": 2, "is_focused": False},
            ],
            spaces=[
                {"id": 1, "idx": 1, "name": None, "output": "DP-1", "is_focused": True},
                {"id": 2, "idx": 2, "name": None, "output": "DP-1", "is_focused": False},
                {"id": 3, "idx": 3, "name": None, "output": "DP-1", "is_focused": False},
            ],
        )
        self.servers = []
        self.start_session("niri.1.sock")

    def start_session(self, name):
        niri = self.niri

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                reply = {"Ok": niri.answer(json.loads(self.rfile.readline()))}
                self.wfile.write(json.dumps(reply).encode() + b"\n")

        self.socket = self.runtime / name
        self.servers.append(socketserver.UnixStreamServer(str(self.socket), Handler))
        threading.Thread(target=self.servers[-1].serve_forever, args=(0.01,), daemon=True).start()

    def stop(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()

    def start(self, *args):
        env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.home),
            "XDG_RUNTIME_DIR": str(self.runtime),
            "NIRI_SOCKET": str(self.socket),
            "FAKE_NOTIFY_LOG": str(self.notes),
        }
        return subprocess.Popen([str(SCRIPT), *args], env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def run(self, *args):
        process = self.start(*args)
        _, errors = process.communicate(timeout=10)
        return process.returncode, errors

    def ok(self, *args):
        assert self.run(*args) == (0, "")

    def refused(self, *args):
        """A keybind has no terminal: the reason must reach a notification too."""
        before = copy.deepcopy(self.niri.windows)
        code, errors = self.run(*args)
        assert code == 1
        reason = errors.strip().removeprefix("backburner: ")
        assert reason and reason in self.notes.read_text()
        assert self.niri.windows == before
        return reason

    def focus(self, window_id):
        for w in self.niri.windows:
            w["is_focused"] = w["id"] == window_id
        for w in self.niri.spaces:
            w["is_focused"] = w["id"] == self.niri.window(window_id)["workspace_id"]
        self.niri.settle()

    def close(self, window_id):
        self.niri.windows.remove(self.niri.window(window_id))

    def where(self, window_id):
        """The id and name of the window's workspace."""
        home = self.niri.window(window_id)["workspace_id"]
        return home, next(w["name"] for w in self.niri.spaces if w["id"] == home)

    def names(self):
        return {w["name"] for w in self.niri.spaces if w["name"]}


@pytest.fixture
def desktop(tmp_path):
    desktop = Desktop(tmp_path)
    yield desktop
    desktop.stop()


def test_park_moves_the_focused_window_and_leaves_focus_behind(desktop):
    desktop.ok("park")
    assert desktop.where(11)[1] == "backburner"
    assert [w["id"] for w in desktop.niri.spaces if w["is_focused"]] == [1]
    assert [w["id"] for w in desktop.niri.windows if w["is_focused"]] == [12]


def test_the_backburner_does_not_renumber_the_workspaces_in_use(desktop):
    desktop.ok("park")
    idx = {w["id"]: w["idx"] for w in desktop.niri.spaces}
    assert (idx[1], idx[2]) == (1, 2)


def test_recall_returns_the_window_and_releases_both_names(desktop):
    desktop.ok("park")
    desktop.ok("recall")
    assert desktop.where(11) == (1, None)
    assert desktop.names() == set()


def test_the_last_window_parked_is_recalled_first(desktop):
    desktop.ok("park")
    desktop.focus(21)
    desktop.ok("park")
    assert desktop.where(11) == desktop.where(21)
    desktop.focus(12)
    desktop.ok("recall")
    assert desktop.where(21) == (2, None)
    assert desktop.where(11)[1] == "backburner"
    desktop.ok("recall")
    assert desktop.where(11) == (1, None)


def test_an_origin_emptied_by_parking_is_still_there_to_return_to(desktop):
    desktop.focus(21)
    desktop.ok("park")
    desktop.focus(12)
    desktop.ok("recall")
    assert desktop.where(21) == (2, None)


def test_a_workspace_dropped_while_parking_misdirects_nothing(desktop):
    # Its last window closed, the user moved on, and niri still lists it for a moment.
    desktop.close(11)
    desktop.close(12)
    desktop.niri.spaces[0]["is_focused"] = False
    desktop.niri.spaces[1]["is_focused"] = True
    desktop.niri.window(21)["is_focused"] = True
    desktop.ok("park")
    assert desktop.where(21)[1] == "backburner"
    desktop.ok("recall")
    assert desktop.where(21) == (2, None)


def test_a_move_niri_ignores_is_reported(desktop):
    desktop.niri.ignores_moves = True
    assert "did not move" in desktop.refused("park")
    desktop.niri.ignores_moves = False
    assert "nothing" in desktop.refused("recall")
    assert desktop.names() == set()


def test_a_window_that_closes_while_being_parked_leaves_no_name_behind(desktop):
    desktop.niri.before_move = lambda: desktop.close(11)
    code, errors = desktop.run("park")
    assert code == 1 and "did not move" in errors
    assert desktop.names() == set()


def test_an_origins_temporary_name_shows_its_number(desktop):
    desktop.niri.spaces[1]["name"] = "1*"
    desktop.ok("park")
    assert desktop.where(12) == (1, "1**")


def test_two_windows_from_one_origin_share_its_name_until_both_are_back(desktop):
    desktop.ok("park")
    desktop.ok("park")
    desktop.focus(21)
    desktop.ok("recall")
    assert desktop.where(12)[0] == 1 and desktop.where(12)[1] is not None
    desktop.ok("recall")
    assert desktop.where(11) == (1, None)
    assert desktop.names() == set()


def test_a_name_the_user_gave_survives_park_and_recall(desktop):
    desktop.niri.spaces[0]["name"] = "mail"
    desktop.ok("park")
    desktop.ok("recall")
    assert desktop.where(11) == (1, "mail")


@pytest.mark.parametrize("name", ["backburner", "Backburner"])
def test_a_backburner_workspace_the_user_made_is_used_and_kept(desktop, name):
    desktop.niri.spaces.append({"id": 9, "idx": 1, "name": name, "output": "DP-2", "is_focused": False})
    desktop.ok("park")
    assert desktop.where(11) == (9, name)
    desktop.ok("recall")
    assert desktop.where(11) == (1, None)
    assert desktop.names() == {name}


@pytest.mark.parametrize("gone", ["closed", "moved away"])
def test_recall_skips_a_window_that_left_the_backburner(desktop, gone):
    desktop.ok("park")
    desktop.focus(21)
    desktop.ok("park")
    desktop.focus(12)
    if gone == "closed":
        desktop.close(21)
    else:
        desktop.niri.window(21)["workspace_id"] = 1
    desktop.ok("recall")
    assert desktop.where(11) == (1, None)
    assert desktop.names() == set()


def test_parking_releases_the_origin_of_a_window_closed_while_parked(desktop):
    desktop.focus(21)
    desktop.ok("park")
    desktop.focus(12)
    desktop.close(21)
    desktop.ok("park")
    assert desktop.names() == {"backburner", "1*"}


def test_a_missing_origin_is_reported_and_blocks_nothing(desktop):
    desktop.ok("park")
    desktop.focus(21)
    desktop.ok("park")
    desktop.focus(12)
    desktop.niri.spaces = [w for w in desktop.niri.spaces if w["id"] != 2]
    assert "origin" in desktop.refused("recall")
    assert desktop.where(21)[1] == "backburner"
    desktop.ok("recall")
    assert desktop.where(11) == (1, None)
    # The window left behind still needs its workspace, and the name to find it by.
    assert desktop.where(21)[1] == "backburner"


def test_a_press_waits_for_the_one_before_it(desktop):
    with (desktop.runtime / "backburner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        press = desktop.start("park")
        with pytest.raises(subprocess.TimeoutExpired):
            press.wait(0.5)
        assert desktop.niri.actions == []
    assert press.communicate(timeout=10)[1] == ""
    assert desktop.where(11)[1] == "backburner"


def test_a_park_is_on_record_before_the_window_moves(desktop):
    # An interrupted press must not leave a window that recall does not know.
    record = desktop.runtime / f"backburner.{desktop.socket.name}.json"
    seen = []
    desktop.niri.before_move = lambda: seen.append(json.loads(record.read_text())["stack"])
    desktop.ok("park")
    assert seen == [[[11, 1]]]


def test_recall_with_nothing_parked_says_so(desktop):
    assert "nothing" in desktop.refused("recall")


def test_park_refuses_without_a_focused_window(desktop):
    desktop.niri.window(11)["is_focused"] = False
    assert "no focused window" in desktop.refused("park")


def test_park_refuses_a_window_already_parked(desktop):
    desktop.ok("park")
    desktop.focus(11)
    assert "already" in desktop.refused("park")


def test_a_new_compositor_session_starts_with_nothing_parked(desktop):
    # Window ids restart with niri, so an old stack could name an unrelated window.
    desktop.ok("park")
    desktop.start_session("niri.2.sock")
    assert "nothing" in desktop.refused("recall")


@pytest.mark.parametrize("args", [[], ["toggle"], ["park", "extra"]])
def test_usage(desktop, args):
    code, errors = desktop.run(*args)
    assert code == 2
    assert "usage" in errors
    assert desktop.niri.actions == []
