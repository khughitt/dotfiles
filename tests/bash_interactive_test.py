"""Interactive Bash on a real terminal: the prompt, the exit notice and shared history.

Every shell runs with a temporary HOME and history file, never the user's.
"""
import os
import pty
import re
import select
import signal
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BASHRC = ROOT / "bashrc"
PROMPT = "@prompt@ "
ESCAPES = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[=>]|[\r\x07]")
UP = "\x1b[A"
CTRL_D = "\x04"


def environment(home, **changes):
    return {"PATH": "/usr/bin:/bin", "HOME": str(home), "TERM": "xterm-256color",
            "LANG": "C.UTF-8", "HISTFILE": str(home / "history"), **changes}


class Shell:
    """One interactive Bash whose prompt is a marker the tests can wait for."""

    def __init__(self, home, prompt=PROMPT, **changes):
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.chdir(home)
            os.execve("/usr/bin/bash", ["bash", "--rcfile", str(BASHRC), "-i"], environment(home, **changes))
        self.status = None
        self.unread = ""
        try:
            self.started = self.read_until("$ ")
            if prompt:
                # Quoted in two parts, so the history never holds the marker itself.
                self.run(f"PS1='{prompt[:3]}''{prompt[3:]}'")
        except BaseException:
            self.close()
            raise

    def read_until(self, text, timeout=10):
        """Output up to and including text; None reads until the shell exits."""
        deadline = time.monotonic() + timeout
        while text is None or text not in self.unread:
            assert time.monotonic() < deadline, f"no {text!r} in {self.unread!r}"
            if not select.select([self.fd], [], [], 0.1)[0]:
                continue
            try:
                chunk = os.read(self.fd, 65536)
            except OSError:  # the shell closed the terminal
                chunk = b""
            if not chunk:
                assert text is None, f"shell exited before {text!r}: {self.unread!r}"
                break
            self.unread = ESCAPES.sub("", self.unread + chunk.decode(errors="replace"))
        end = len(self.unread) if text is None else self.unread.index(text) + len(text)
        seen, self.unread = self.unread[:end], self.unread[end:]
        return seen

    def send(self, keys):
        os.write(self.fd, keys.encode())

    def run(self, command):
        """What a command printed, without its echo and the next prompt."""
        self.send(command + "\n")
        self.read_until("\n")
        return self.read_until(PROMPT).removesuffix(PROMPT)

    def finish(self, keys):
        """Send the last keys; return the rest of the output and the exit status."""
        self.send(keys)
        rest = self.read_until(None)
        self.status = os.waitstatus_to_exitcode(os.waitpid(self.pid, 0)[1])
        return rest, self.status

    def close(self):
        if self.status is None:
            os.kill(self.pid, signal.SIGKILL)
            os.waitpid(self.pid, 0)
        os.close(self.fd)


@pytest.fixture
def shell(tmp_path):
    shells = []

    def start(**options):
        shells.append(Shell(tmp_path, **options))
        return shells[-1]

    yield start
    for each in shells:
        each.close()


def remembered(shell, word):
    """The commands in the shell's memory that end in word."""
    return [line for line in shell.run("history").splitlines()
            if re.fullmatch(rf"\s*\d+\s+: {word}", line)]


def test_the_prompt_says_it_is_bash(shell):
    assert re.search(r"^bash \S+\$ $", shell(prompt=None).started, re.M)


@pytest.mark.parametrize("before, keys, status", [
    ("set -euo pipefail", "no-such-command\n", 127),
    ("true", "exit 7\n", 7),
    ("false", CTRL_D, 1),
])
def test_a_failing_exit_is_announced_and_keeps_its_status(shell, before, keys, status):
    bash = shell()
    bash.run(before)
    rest, code = bash.finish(keys)
    assert code == status
    assert rest.count(f"bash: this shell ended with status {status}\n") == 1


@pytest.mark.parametrize("keys", ["exit\n", CTRL_D])
def test_a_clean_exit_is_quiet(shell, keys):
    rest, code = shell().finish(keys)
    assert code == 0
    assert "this shell ended" not in rest


def test_only_the_shell_itself_announces_its_exit(shell):
    bash = shell()
    assert bash.run("(exit 3); false | false; bash --norc -c 'exit 4'") == ""


def test_the_last_status_survives_the_prompt(shell):
    bash = shell()
    bash.run("(exit 5)")
    assert bash.run("echo $?") == "5\n"


def test_two_shells_see_each_command_once(shell, tmp_path):
    first, second = shell(), shell()
    first.run(": a1")
    second.run(": b1")
    first.run(": a2")
    for bash in (first, second):
        bash.run("")  # a new prompt picks up the other shell's commands
        assert [len(remembered(bash, word)) for word in ("a1", "b1", "a2")] == [1, 1, 1]
    saved = (tmp_path / "history").read_text().splitlines()
    assert [saved.count(f": {word}") for word in ("a1", "b1", "a2")] == [1, 1, 1]


def test_up_recalls_the_latest_command_with_the_typed_prefix(shell):
    bash = shell()
    bash.run("echo wanted")
    bash.run(": other")
    assert bash.run("ec" + UP).endswith("wanted\n")


def test_up_does_not_match_inside_a_command(shell):
    bash = shell()
    bash.run("echo wanted")
    assert "command not found" in bash.run("wanted" + UP)


def test_duplicates_already_in_the_file_stay_there(shell, tmp_path):
    (tmp_path / "history").write_text(": twice\n: twice\n")
    bash = shell()
    bash.run(": new")
    assert (tmp_path / "history").read_text().splitlines().count(": twice") == 2


def test_a_command_with_a_leading_space_stays_out_of_history(shell, tmp_path):
    bash = shell()
    bash.run(" : private")
    assert remembered(bash, "private") == []
    assert "private" not in (tmp_path / "history").read_text()


def test_a_failed_write_keeps_the_commands_and_says_so_once(shell, tmp_path):
    bash = shell()
    (tmp_path / "history").chmod(0o400)
    assert "history not saved" in bash.run(": unsaved")
    (tmp_path / "history").chmod(0o600)
    assert bash.run(": later") == ""
    assert [len(remembered(bash, word)) for word in ("unsaved", "later")] == [1, 1]


def test_a_failed_reload_is_reported_and_the_file_keeps_the_commands(shell, tmp_path):
    bash = shell()
    (tmp_path / "history").chmod(0o200)
    assert "history not reloaded" in bash.run(": written")
    (tmp_path / "history").chmod(0o600)
    assert (tmp_path / "history").read_text().splitlines().count(": written") == 1


def test_a_first_prompt_without_a_history_file_is_quiet(shell):
    assert "history" not in shell(prompt=None).started


def test_a_shell_without_saved_history_keeps_its_own(shell):
    bash = shell(HISTFILE="/dev/null")
    assert bash.run(": kept") == ""
    assert len(remembered(bash, "kept")) == 1


@pytest.mark.parametrize("command", ["unset HISTFILE", "HISTFILE="])
def test_turning_history_off_is_quiet_and_can_be_undone(shell, tmp_path, command):
    bash = shell()
    assert bash.run(command) == ""
    assert bash.run(": off") == ""
    assert len(remembered(bash, "off")) == 1
    bash.run(f"HISTFILE={tmp_path}/history")
    bash.run(": back")
    assert ": back" in (tmp_path / "history").read_text().splitlines()


@pytest.mark.parametrize("mode", [0o200, 0o400])
def test_a_message_that_cannot_be_printed_does_not_end_the_shell(shell, tmp_path, mode):
    bash = shell()
    (tmp_path / "history").chmod(mode)
    # The prompt and the echo go to stderr too, so only the command's own output is left.
    bash.send("set -e; exec 2>/dev/full\necho ali''ve\n")
    bash.read_until("alive\n")


def test_a_prompt_command_another_tool_put_first_survives_a_failed_write(shell, tmp_path):
    bash = shell()
    bash.run("PROMPT_COMMAND=(: __bash_sync_history)")
    (tmp_path / "history").chmod(0o400)
    bash.run(": unsaved")
    (tmp_path / "history").chmod(0o600)
    bash.run("")
    assert len(remembered(bash, "unsaved")) == 1


def test_an_unwritable_terminal_does_not_change_the_status(shell):
    bash = shell()
    bash.run("set -e")
    assert bash.finish("exec 2>/dev/full; exit 9\n")[1] == 9


def test_a_noninteractive_shell_is_untouched(tmp_path):
    ran = subprocess.run(["/usr/bin/bash", "-c", f". '{BASHRC}'; trap -p EXIT; "
                          'echo "[${PROMPT_COMMAND-}]"; exit 3'],
                         env=environment(tmp_path), capture_output=True, text=True, timeout=10)
    assert (ran.returncode, ran.stdout, ran.stderr) == (3, "[]\n", "")
