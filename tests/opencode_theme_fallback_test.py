#!/usr/bin/env python3
"""OpenCode keeps a working prompt when the Noctalia theme link is unusable.

The built-in palette changes between OpenCode releases, so nothing here names a
colour. The same installed binary is rendered with no theme configured, and a
dangling or malformed theme must give that same palette. A valid theme must give
a different one; otherwise the comparison would pass with themes ignored.
"""

import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

OPENCODE = shutil.which("opencode")
TMUX = shutil.which("tmux")
pytestmark = [
    pytest.mark.skipif(OPENCODE is None, reason="opencode is not installed"),
    pytest.mark.skipif(TMUX is None, reason="tmux is not installed"),
]

CASES = ["unthemed", "valid", "dangling", "malformed"]
PROMPT = "Ask anything"
# Backgrounds only: foreground colours fade in while the session loads.
BACKGROUND = re.compile(r"48;2;\d+;\d+;\d+")
VALID_BACKGROUND = "#123456"
# OpenCode rejects a theme that omits a role, so the control names them all.
THEME_ROLES = """
    primary secondary accent error warning success info text textMuted
    selectedListItemText background backgroundPanel backgroundElement
    backgroundMenu border borderActive borderSubtle diffAdded diffRemoved
    diffContext diffHunkHeader diffHighlightAdded diffHighlightRemoved
    diffAddedBg diffRemovedBg diffContextBg diffLineNumber
    diffAddedLineNumberBg diffRemovedLineNumberBg markdownText markdownHeading
    markdownLink markdownLinkText markdownCode markdownBlockQuote markdownEmph
    markdownStrong markdownHorizontalRule markdownListItem
    markdownListEnumeration markdownImage markdownImageText markdownCodeBlock
    syntaxComment syntaxKeyword syntaxFunction syntaxVariable syntaxString
    syntaxNumber syntaxType syntaxOperator syntaxPunctuation
""".split()


def wait_gone(pid, seconds=5.0):
    """Block until pid has exited (gone or zombie): it can no longer write.

    kill-server only signals the pane process and returns immediately;
    opencode then runs its exit writes (db, log) into the temp HOME for
    ~0.5s. Without this wait, TemporaryDirectory's rmtree races that live
    writer and fails with Errno 39 (Directory not empty) under suite load.
    On timeout the wait gives up and rmtree surfaces whatever is still being
    written.
    """
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            stat = Path(f"/proc/{pid}/stat").read_text()
        except (FileNotFoundError, ProcessLookupError):
            return
        # The state follows the comm paren; a zombie has already exited.
        if stat[stat.rindex(")") + 2:].split()[0] == "Z":
            return
        time.sleep(0.02)


def configure(case, root):
    config = root / "home/.config/opencode"
    (config / "themes").mkdir(parents=True)
    if case == "unthemed":
        return
    (config / "cli.json").write_text('{"theme":{"name":"noctalia"}}\n')
    theme = config / "themes/noctalia.json"
    if case == "valid":
        colours = dict.fromkeys(THEME_ROLES, "#cad7e4") | {"background": VALID_BACKGROUND}
        theme.write_text(json.dumps({"$schema": "https://opencode.ai/theme.json", "theme": colours}))
    elif case == "dangling":
        theme.symlink_to(root / "missing-theme.json")
    else:
        theme.write_text("{ broken\n")


def render(case):
    """The first settled frame showing the prompt, or the last frame seen."""
    # tmux's socket path must stay under 108 bytes, whatever TMPDIR is.
    with (tempfile.TemporaryDirectory(prefix="oc-") as tmp,
          tempfile.TemporaryDirectory(prefix="oc-", dir="/tmp") as sockets):
        root = Path(tmp)
        home = root / "home"
        project = root / "project"
        project.mkdir()
        configure(case, root)
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "USER": "fixture",
            "LANG": "C.UTF-8",
            "TERM": "tmux-256color",
            "TMUX_TMPDIR": sockets,
            "XDG_CONFIG_HOME": str(home / ".config"),
            "XDG_DATA_HOME": str(home / ".local/share"),
            "XDG_STATE_HOME": str(home / ".local/state"),
            "XDG_CACHE_HOME": str(home / ".cache"),
        }

        def tmux(*args, check=True):
            return subprocess.run(
                [TMUX, "-f", "/dev/null", *args], env=env, check=check, text=True,
                timeout=5, stdin=subprocess.DEVNULL, capture_output=True).stdout

        # --standalone keeps the probe off the shared background service.
        # stderr goes to a file so an exit before the first frame is reported.
        stderr = root / "stderr.txt"
        command = shlex.join([OPENCODE, "--standalone", str(project)])
        pane = tmux("new-session", "-d", "-x", "100", "-y", "30", "-P", "-F", "#{pane_pid}",
                    f"exec {command} 2>{shlex.quote(str(stderr))}")
        frame = previous = ""
        try:
            # A fully loaded host needs over 20 s to draw four at once.
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                previous, frame = frame, tmux("capture-pane", "-p", "-e", check=False)
                if PROMPT in frame and frame == previous:
                    break
                time.sleep(0.5)
        finally:
            tmux("kill-server", check=False)
            wait_gone(int(pane))
        settled = PROMPT in frame and frame == previous
        errors = stderr.read_text() if stderr.exists() else ""
        return {"settled": settled, "frame": frame, "stderr": errors[:500],
                "backgrounds": set(BACKGROUND.findall(frame))}


def test_waiting_accepts_a_process_that_exits_mid_read(monkeypatch):
    def vanished(path):
        raise ProcessLookupError(3, "No such process")

    monkeypatch.setattr(Path, "read_text", vanished)
    wait_gone(1)


@pytest.fixture(scope="module")
def frames():
    with ThreadPoolExecutor(len(CASES)) as pool:
        return dict(zip(CASES, pool.map(render, CASES)))


@pytest.mark.parametrize("case", CASES)
def test_the_prompt_renders(frames, case):
    got = frames[case]
    assert got["settled"], f"{case}: {got['frame']!r}\nstderr: {got['stderr']!r}"


def test_a_valid_theme_changes_the_palette(frames):
    background = "48;2;" + ";".join(str(c) for c in bytes.fromhex(VALID_BACKGROUND[1:]))
    assert background in frames["valid"]["backgrounds"]
    assert background not in frames["unthemed"]["backgrounds"]


@pytest.mark.parametrize("case", ["dangling", "malformed"])
def test_an_unusable_theme_falls_back_to_the_built_in_palette(frames, case):
    assert frames["unthemed"]["backgrounds"]
    assert frames[case]["backgrounds"] == frames["unthemed"]["backgrounds"]
