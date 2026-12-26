"""Exercise with-key against a throwaway store holding fake values."""

import json
import os
import pty
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WITH_KEY = ROOT / "bin/with-key"
SHOW_ENV = "import json, os, sys; print(json.dumps([dict(os.environ), sys.argv[1:]]))"


@pytest.fixture
def store(tmp_path):
    keys = tmp_path / "home/.config/keys"
    keys.mkdir(parents=True)
    (keys / "ALPHA_KEY").write_text("fake alpha $HOME *\n")
    (keys / "BETA_KEY_WORK").write_text("fake-beta-work\n")
    (keys / "EMPTY_KEY").write_text("\n")
    return keys


@pytest.fixture
def run(tmp_path):
    def call(*args, path="/usr/bin:/bin", extra_env=None, **kwargs):
        env = {"HOME": str(tmp_path / "home"), "PATH": path, **(extra_env or {})}
        return subprocess.run([str(WITH_KEY), *args], env=env, text=True, timeout=15,
                              capture_output=True, **({"input": ""} | kwargs))
    return call


def test_the_command_gets_only_the_named_keys(store, run):
    result = run("ALPHA_KEY", "BETA_KEY=BETA_KEY_WORK", "--", sys.executable, "-c", SHOW_ENV,
                 "a b", "--", "$HOME")
    assert result.returncode == 0, result.stderr
    env, argv = json.loads(result.stdout)
    assert env["ALPHA_KEY"] == "fake alpha $HOME *"
    assert env["BETA_KEY"] == "fake-beta-work"
    assert "BETA_KEY_WORK" not in env and "EMPTY_KEY" not in env
    assert argv == ["a b", "--", "$HOME"]


def test_the_commands_exit_status_is_returned(store, run):
    assert run("ALPHA_KEY", "--", "sh", "-c", "exit 7").returncode == 7


@pytest.mark.parametrize("key", ["MISSING_KEY", "EMPTY_KEY", "ALPHA_KEY=MISSING_KEY"])
def test_a_missing_or_empty_entry_stops_before_the_command(store, run, key):
    result = run("ALPHA_KEY", key, "--", "echo", "ran")
    assert result.returncode == 1
    assert result.stdout == ""
    assert f"with-key --set {key.split('=')[-1]}" in result.stderr
    assert "fake" not in result.stderr


@pytest.mark.parametrize("args", [
    (), ("ALPHA_KEY",), ("ALPHA_KEY", "--"), ("--", "echo", "ran"), ("ALPHA_KEY", "echo", "ran"),
    ("../keys/ALPHA_KEY", "--", "echo", "ran"), ("ALPHA_KEY=../x", "--", "echo", "ran"),
    ("alpha_key=ALPHA_KEY", "--", "echo", "ran"), ("ALPHA_KEY=alpha", "--", "echo", "ran"),
    ("--set", "alpha"), ("--set",), ("--set", "../x"), ("--set", "A", "B"), ("--list", "A"),
])
def test_malformed_calls_are_refused(store, run, args):
    result = run(*args)
    assert result.returncode == 2
    assert result.stdout == ""


def test_list_prints_names_only(store, run):
    result = run("--list")
    assert result.returncode == 0
    assert result.stdout.split() == ["ALPHA_KEY", "BETA_KEY_WORK", "EMPTY_KEY"]


def test_list_without_a_store_is_empty(run):
    result = run("--list")
    assert (result.returncode, result.stdout) == (0, "")


def test_set_creates_a_private_store_and_replaces_a_value(tmp_path, run):
    for value in ("fake-one", "fake two"):
        result = run("--set", "NEW_KEY", input=value + "\n")
        assert result.returncode == 0, result.stderr
        assert value not in result.stdout + result.stderr
    entry = tmp_path / "home/.config/keys/NEW_KEY"
    assert entry.read_text() == "fake two\n"
    assert stat.S_IMODE(entry.stat().st_mode) == 0o600
    assert stat.S_IMODE(entry.parent.stat().st_mode) == 0o700
    assert [path.name for path in entry.parent.iterdir()] == ["NEW_KEY"]


@pytest.mark.parametrize("value", ["", "\n", "fake-one\nfake-two\n"])
def test_set_refuses_an_empty_or_multiline_value(store, run, value):
    result = run("--set", "ALPHA_KEY", input=value)
    assert result.returncode == 1
    assert "fake" not in result.stderr
    assert (store / "ALPHA_KEY").read_text() == "fake alpha $HOME *\n"


def test_set_does_not_echo_a_value_typed_at_a_terminal(tmp_path):
    env = {"HOME": str(tmp_path / "home"), "PATH": "/usr/bin:/bin"}
    pid, terminal = pty.fork()
    if pid == 0:
        os.execve(WITH_KEY, [str(WITH_KEY), "--set", "TYPED_KEY"], env)
    shown = b""
    while b"TYPED_KEY: " not in shown:
        shown += os.read(terminal, 1024)
    os.write(terminal, b"fake-typed\n")
    try:
        while chunk := os.read(terminal, 1024):
            shown += chunk
    except OSError:
        pass
    os.close(terminal)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0
    assert b"fake-typed" not in shown
    assert (tmp_path / "home/.config/keys/TYPED_KEY").read_text() == "fake-typed\n"


def test_inherited_tracing_shows_no_value(store, run):
    traced = {"SHELLOPTS": "xtrace"}
    looked_up = run("ALPHA_KEY", "--", "true", extra_env=traced)
    stored = run("--set", "NEW_KEY", input="fake-new\n", extra_env=traced)
    assert (looked_up.returncode, stored.returncode) == (0, 0)
    assert "fake" not in looked_up.stdout + looked_up.stderr + stored.stdout + stored.stderr


def test_a_failed_replacement_keeps_the_old_value_and_no_copy(store, run, tmp_path):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "mv").write_text("#!/bin/sh\nexit 22\n")
    (stubs / "mv").chmod(0o755)
    before = sorted(path.name for path in store.iterdir())
    result = run("--set", "ALPHA_KEY", input="fake-new\n", path=f"{stubs}:/usr/bin:/bin")
    assert result.returncode != 0
    assert sorted(path.name for path in store.iterdir()) == before
    assert (store / "ALPHA_KEY").read_text() == "fake alpha $HOME *\n"


def test_set_refuses_a_directory_in_place_of_an_entry(store, run):
    (store / "DIR_KEY").mkdir()
    result = run("--set", "DIR_KEY", input="fake-new\n")
    assert result.returncode == 1
    assert list((store / "DIR_KEY").iterdir()) == []
    assert not [path for path in store.iterdir() if path.name.startswith(".")]


@pytest.mark.parametrize("extra_env", [{"value": "exported"}, {"SHELLOPTS": "allexport"}])
def test_set_hides_the_value_from_the_tools_it_runs(run, tmp_path, extra_env):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for tool in ("mkdir", "chmod", "mktemp", "mv"):
        (stubs / tool).write_text(
            f"#!/bin/sh\nif env | grep -q fake-new; then echo {tool} >>'{tmp_path}/seen'; fi\n"
            f"echo {tool} >>'{tmp_path}/ran'\nexec /usr/bin/{tool} \"$@\"\n")
        (stubs / tool).chmod(0o755)
    result = run("--set", "NEW_KEY", input="fake-new\n", path=f"{stubs}:/usr/bin:/bin",
                 extra_env=extra_env)
    assert result.returncode == 0, result.stderr
    assert set((tmp_path / "ran").read_text().split()) == {"mkdir", "chmod", "mktemp", "mv"}
    assert not (tmp_path / "seen").exists()


@pytest.mark.parametrize("name", ["LC_ALL", "BASH_COMPAT", "BASH_XTRACEFD", "UID"])
def test_a_name_that_bash_interprets_shows_no_value(store, run, name):
    result = run(f"{name}=ALPHA_KEY", "BETA_KEY=BETA_KEY_WORK", "--", "/bin/true")
    assert "fake" not in result.stdout + result.stderr


def test_a_name_that_bash_keeps_for_itself_stops_before_the_command(store, run):
    result = run("UID=ALPHA_KEY", "--", "echo", "ran")
    assert (result.returncode, result.stdout) == (1, "")
    assert "UID" in result.stderr


def test_set_refuses_a_value_with_a_nul(store, run):
    result = run("--set", "ALPHA_KEY", input="fake-one\0fake-two\n")
    assert result.returncode == 1
    assert "fake" not in result.stderr
    assert (store / "ALPHA_KEY").read_text() == "fake alpha $HOME *\n"


@pytest.mark.parametrize("link", [".config/keys", ".config"])
def test_set_refuses_a_store_that_leads_into_dropbox(run, tmp_path, link):
    synced = tmp_path / "Dropbox/shared"
    synced.mkdir(parents=True)
    synced.chmod(0o755)
    (tmp_path / "home" / link).parent.mkdir(parents=True)
    (tmp_path / "home" / link).symlink_to(synced)
    result = run("--set", "NEW_KEY", input="fake-new\n")
    assert result.returncode == 1 and "Dropbox" in result.stderr
    assert stat.S_IMODE(synced.stat().st_mode) == 0o755
    assert [path for path in synced.rglob("*") if path.is_file()] == []


def test_list_names_a_copy_left_by_a_killed_set(store, run):
    (store / ".ALPHA_KEY.a1B2c3").write_text("fake-old\n")
    result = run("--list")
    assert result.returncode == 0
    assert result.stdout.split() == ["ALPHA_KEY", "BETA_KEY_WORK", "EMPTY_KEY"]
    assert str(store / ".ALPHA_KEY.a1B2c3") in result.stderr and "fake" not in result.stderr


def test_set_refuses_a_linked_or_unreadable_store(run, tmp_path):
    other = tmp_path / "Dropbox/other"
    other.mkdir(parents=True)
    keys = tmp_path / "home/.config/keys"
    keys.parent.mkdir(parents=True)
    keys.symlink_to(other)
    for mode in (0o755, 0o600):
        other.chmod(mode)
        assert run("--set", "NEW_KEY", input="fake-new\n").returncode == 1
        assert stat.S_IMODE(other.stat().st_mode) == mode
    other.chmod(0o700)
    plain = tmp_path / "plain"
    plain.mkdir(mode=0o755)
    keys.unlink()
    keys.symlink_to(plain)
    assert run("--set", "NEW_KEY", input="fake-new\n").returncode == 1
    assert stat.S_IMODE(plain.stat().st_mode) == 0o755
    assert [*other.iterdir(), *plain.iterdir()] == []
