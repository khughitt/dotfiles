"""niri/scripts/backburner against a fake niri that keeps its windows and workspaces."""

import json
from pathlib import Path
import subprocess

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "niri" / "scripts" / "backburner"

# Enough of niri's behaviour to matter here: every output ends in an empty unnamed
# workspace, and an unnamed workspace that is empty and unfocused disappears.
FAKE_NIRI = r'''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
path = Path(os.environ["FAKE_NIRI_STATE"])
state = json.loads(path.read_text())
windows, spaces = state["windows"], state["workspaces"]
args = sys.argv[1:]
focused = next(w for w in spaces if w["is_focused"])

def find(ref):
    if ref.isdigit():
        return next((w for w in spaces if w["output"] == focused["output"] and w["idx"] == int(ref)), None)
    return next((w for w in spaces if w["name"] == ref), None)

def settle():
    used = {w["workspace_id"] for w in windows}
    for output in {w["output"] for w in spaces}:
        mine = sorted((w for w in spaces if w["output"] == output), key=lambda w: w["idx"])
        kept = [w for w in mine if w["id"] in used or w["name"] or w["is_focused"]]
        tail = next((w for w in mine[-1:] if w not in kept), None)
        if tail is None:
            state["next"] += 1
            tail = {"id": state["next"], "name": None, "output": output, "is_focused": False}
        for w in mine:
            spaces.remove(w)
        for idx, w in enumerate([*kept, tail], 1):
            spaces.append({**w, "idx": idx})

if args == ["msg", "-j", "windows"]:
    print(json.dumps(windows))
elif args == ["msg", "-j", "workspaces"]:
    print(json.dumps(spaces))
elif args[:2] == ["msg", "action"]:
    state["actions"].append(args[2:])
    match args[2:]:
        case ["set-workspace-name", "--workspace", ref, name]:
            find(ref)["name"] = name
        case ["unset-workspace-name", ref]:
            find(ref)["name"] = None
        case ["move-window-to-workspace", "--window-id", wid, "--focus", "false", ref]:
            window = next(w for w in windows if w["id"] == int(wid))
            window["workspace_id"] = find(ref)["id"]
            if window["is_focused"]:
                window["is_focused"] = False
                rest = [w for w in windows if w["workspace_id"] == focused["id"]]
                if rest:
                    rest[0]["is_focused"] = True
        case other:
            sys.exit(f"unexpected action: {other}")
    settle()
    path.write_text(json.dumps(state))
else:
    sys.exit(f"unexpected niri call: {args}")
'''

FAKE_NOTIFY = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$FAKE_NOTIFY_LOG"
"""


class Desktop:
    def __init__(self, tmp_path):
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for name, body in {"niri": FAKE_NIRI, "notify-send": FAKE_NOTIFY}.items():
            (self.bin / name).write_text(body)
            (self.bin / name).chmod(0o755)
        self.state = tmp_path / "state.json"
        self.notes = tmp_path / "notes"
        self.runtime = tmp_path / "runtime"
        self.runtime.mkdir()
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.socket = "niri.wayland-1.100.sock"
        self.write(
            windows=[
                {"id": 11, "workspace_id": 1, "is_focused": True},
                {"id": 12, "workspace_id": 1, "is_focused": False},
                {"id": 21, "workspace_id": 2, "is_focused": False},
            ],
            workspaces=[
                {"id": 1, "idx": 1, "name": None, "output": "DP-1", "is_focused": True},
                {"id": 2, "idx": 2, "name": None, "output": "DP-1", "is_focused": False},
                {"id": 3, "idx": 3, "name": None, "output": "DP-1", "is_focused": False},
            ],
            next=3,
            actions=[],
        )

    def write(self, **state):
        self.state.write_text(json.dumps(state))

    def read(self):
        return json.loads(self.state.read_text())

    def run(self, *args):
        env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.home),
            "XDG_RUNTIME_DIR": str(self.runtime),
            "NIRI_SOCKET": str(self.runtime / self.socket),
            "FAKE_NIRI_STATE": str(self.state),
            "FAKE_NOTIFY_LOG": str(self.notes),
        }
        return subprocess.run([str(SCRIPT), *args], env=env, capture_output=True, text=True, timeout=10)

    def ok(self, *args):
        result = self.run(*args)
        assert result.returncode == 0, result.stderr
        return result

    def refused(self, *args):
        """A keybind has no terminal: the reason must reach a notification too."""
        before = self.read()
        result = self.run(*args)
        assert result.returncode == 1
        reason = result.stderr.strip().removeprefix("backburner: ")
        assert reason and reason in self.notes.read_text()
        after = self.read()
        assert after["windows"] == before["windows"]
        return reason

    def focus(self, window_id):
        state = self.read()
        window = next(w for w in state["windows"] if w["id"] == window_id)
        for w in state["windows"]:
            w["is_focused"] = w["id"] == window_id
        for w in state["workspaces"]:
            w["is_focused"] = w["id"] == window["workspace_id"]
        self.write(**state)

    def close(self, window_id):
        state = self.read()
        state["windows"] = [w for w in state["windows"] if w["id"] != window_id]
        self.write(**state)

    def drop_workspace(self, workspace_id):
        state = self.read()
        state["workspaces"] = [w for w in state["workspaces"] if w["id"] != workspace_id]
        self.write(**state)

    def where(self, window_id):
        """The id and name of the window's workspace."""
        state = self.read()
        window = next(w for w in state["windows"] if w["id"] == window_id)
        space = next(w for w in state["workspaces"] if w["id"] == window["workspace_id"])
        return space["id"], space["name"]

    def names(self):
        return {w["name"] for w in self.read()["workspaces"] if w["name"]}


@pytest.fixture
def desktop(tmp_path):
    return Desktop(tmp_path)


def test_park_moves_the_focused_window_and_leaves_focus_behind(desktop):
    desktop.ok("park")
    assert desktop.where(11)[1] == "backburner"
    state = desktop.read()
    assert next(w["id"] for w in state["workspaces"] if w["is_focused"]) == 1
    assert next(w["id"] for w in state["windows"] if w["is_focused"]) == 12


def test_the_backburner_does_not_renumber_the_workspaces_in_use(desktop):
    desktop.ok("park")
    idx = {w["id"]: w["idx"] for w in desktop.read()["workspaces"]}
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
    state = desktop.read()
    state["workspaces"][0]["name"] = "mail"
    desktop.write(**state)
    desktop.ok("park")
    desktop.ok("recall")
    assert desktop.where(11) == (1, "mail")


def test_an_existing_backburner_workspace_is_used(desktop):
    state = desktop.read()
    state["workspaces"].append({"id": 9, "idx": 1, "name": "backburner", "output": "DP-2", "is_focused": False})
    desktop.write(**state)
    desktop.ok("park")
    assert desktop.where(11) == (9, "backburner")


@pytest.mark.parametrize("gone", ["closed", "moved away"])
def test_recall_skips_a_window_that_left_the_backburner(desktop, gone):
    desktop.ok("park")
    desktop.focus(21)
    desktop.ok("park")
    desktop.focus(12)
    if gone == "closed":
        desktop.close(21)
    else:
        state = desktop.read()
        next(w for w in state["windows"] if w["id"] == 21)["workspace_id"] = 1
        desktop.write(**state)
    desktop.ok("recall")
    assert desktop.where(11) == (1, None)
    assert desktop.names() == set()


def test_a_missing_origin_is_reported_and_blocks_nothing(desktop):
    desktop.ok("park")
    desktop.focus(21)
    desktop.ok("park")
    desktop.focus(12)
    desktop.drop_workspace(2)
    assert "origin" in desktop.refused("recall")
    assert desktop.where(21)[1] == "backburner"
    desktop.ok("recall")
    assert desktop.where(11) == (1, None)
    # The window left behind still needs its workspace, and the name to find it by.
    assert desktop.where(21)[1] == "backburner"


def test_recall_with_nothing_parked_says_so(desktop):
    assert "nothing" in desktop.refused("recall")


def test_park_refuses_without_a_focused_window(desktop):
    state = desktop.read()
    for window in state["windows"]:
        window["is_focused"] = False
    desktop.write(**state)
    assert "no focused window" in desktop.refused("park")


def test_park_refuses_a_window_already_parked(desktop):
    desktop.ok("park")
    desktop.focus(11)
    assert "already" in desktop.refused("park")


def test_a_new_compositor_session_starts_with_nothing_parked(desktop):
    # Window ids restart with niri, so an old stack could name an unrelated window.
    desktop.ok("park")
    desktop.socket = "niri.wayland-1.200.sock"
    assert "nothing" in desktop.refused("recall")


@pytest.mark.parametrize("args", [[], ["toggle"], ["park", "extra"]])
def test_usage(desktop, args):
    result = desktop.run(*args)
    assert result.returncode == 2
    assert "usage" in result.stderr
    assert desktop.read()["actions"] == []
