"""Exercise interactive shell routing with harmless stand-ins for the launchers."""

import configparser
import json
import os
import pty
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ("claude", "codex", "agy", "pi", "opencode", "crush")
WORK_ALIASES = """alias clw="CLAUDE_CONFIG_DIR=~/.claude-work claude --dangerously-skip-permissions"
alias cow="CODEX_HOME=$HOME/.codex-work codex --no-daemon"
alias cowo="CODEX_HOME=$HOME/.codex-work codex --dangerously-bypass-approvals-and-sandbox --no-daemon"
alias cowor="CODEX_HOME=$HOME/.codex-work codex --dangerously-bypass-approvals-and-sandbox resume --no-daemon"
"""


@pytest.fixture
def shell(tmp_path):
    home, bin_dir = tmp_path / "home", tmp_path / "bin"
    home.mkdir()
    bin_dir.mkdir()
    aliases = tmp_path / "work-aliases"
    aliases.write_text(WORK_ALIASES)
    for tool in TOOLS:
        stub = bin_dir / tool
        stub.write_text(f"""#!{sys.executable}
import json, os, sys
print(json.dumps(dict(tool={tool!r}, argv=sys.argv[1:], scoped=os.getenv("TEST_SCOPE"),
                      home=os.getenv("CLAUDE_CONFIG_DIR") or os.getenv("CODEX_HOME"),
                      tty=os.isatty(0), tinted=os.getenv("TEST_TINT"))))
sys.exit(7)
""")
        stub.chmod(0o755)
    budget = bin_dir / "host-budget"
    budget.write_text('#!/bin/sh\n[ "$1" = session ] && [ "$2" = -- ] || exit 9\n'
                      'shift 2\nexport TEST_SCOPE=1\nexec "$@"\n')
    budget.chmod(0o755)
    tint = bin_dir / "tint"
    tint.write_text('#!/bin/sh\n[ "$1" = -- ] || exit 9\nshift\nexport TEST_TINT=1\nexec "$@"\n')
    tint.chmod(0o755)

    keys = home / ".config/keys"
    keys.mkdir(parents=True)
    (keys / "OPENROUTER_API_KEY").write_text("fake-openrouter\n")
    (bin_dir / "with-key").symlink_to(ROOT / "bin/with-key")

    def run(command, *args, setting="1", stdin=None, stdout=None, extra_env=None):
        env = {"HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin",
               "XDG_CONFIG_HOME": str(home / ".config"), "ZDOTDIR": str(home),
               "HOSTKIT_AGENT_SESSIONS": setting, **(extra_env or {})}
        return subprocess.run(
            ["zsh", "-f", "-c",
             '[[ ! -e "$1" ]] || source "$1"; source "$2"; source "$3"; eval "$4"',
             "zsh", str(ROOT / "shell/functions.d/agents.zsh"),
             str(ROOT / "shell/aliases.d/dev.zsh"), str(aliases), shlex.join((command, *args))],
            env=env, cwd=home, stdin=stdin, text=True, timeout=15,
            **(dict(stdout=stdout, stderr=subprocess.PIPE) if stdout is not None
               else dict(capture_output=True)))

    return run, home, budget


@pytest.mark.parametrize(("name", "tool"), [
    *[(name, name) for name in TOOLS],
    ("cl", "claude"), ("clr", "claude"),
    ("co", "codex"), ("cor", "codex"), ("ay", "agy"), ("cr", "crush"),
    ("clw", "claude"), ("cow", "codex"), ("cowo", "codex"), ("cowor", "codex"),
])
def test_agent_routes_preserve_arguments_and_homes(shell, name, tool):
    run, home, _ = shell
    result = run(name, "${HOME}", "a b")
    assert result.returncode == 7, result.stderr
    data = json.loads(result.stdout)
    assert data["tool"] == tool
    assert data["scoped"] == "1"
    assert data["tinted"] is None
    assert data["argv"][-2:] == ["${HOME}", "a b"]
    if tool == "codex":
        assert data["argv"].count("--no-daemon") == 1
    if name == "clw":
        assert data["home"] == str(home / ".claude-work")
    if name in {"cow", "cowo", "cowor"}:
        assert data["home"] == str(home / ".codex-work")
    if name == "cowor":
        assert "resume" in data["argv"]


def test_clp_passes_the_science_plugin_directory(shell, tmp_path):
    plugins = tmp_path / "science plugins"
    plugins.mkdir()
    result = shell[0]("clp", "${HOME}", "a b",
                      extra_env={"CLAUDE_SCIENCE_PLUGIN_DIR": str(plugins)})
    assert result.returncode == 7, result.stderr
    data = json.loads(result.stdout)
    assert data["tool"] == "claude"
    assert data["scoped"] == "1"
    assert data["argv"][-4:] == ["--plugin-dir", str(plugins), "${HOME}", "a b"]


@pytest.mark.parametrize("value", [None, "", "/nonexistent/science-plugins"])
def test_clp_refuses_without_a_plugin_directory(shell, value):
    extra = {} if value is None else {"CLAUDE_SCIENCE_PLUGIN_DIR": value}
    result = shell[0]("clp", "a b", extra_env=extra)
    assert result.returncode == 1
    assert "set CLAUDE_SCIENCE_PLUGIN_DIR" in result.stderr
    assert result.stdout == ""


def test_codex_literal_no_daemon_after_delimiter_is_preserved(shell):
    result = shell[0]("codex", "exec", "--", "--no-daemon")
    assert result.returncode == 7, result.stderr
    assert json.loads(result.stdout)["argv"] == ["--no-daemon", "exec", "--", "--no-daemon"]


def test_disabled_route_preserves_native_codex_defaults(shell):
    result = shell[0]("codex", "exec", setting="0")
    assert result.returncode == 7, result.stderr
    data = json.loads(result.stdout)
    assert data["argv"] == ["exec"]
    assert data["scoped"] is None


def test_enrolled_agent_checks_workspace_before_budget_or_launch(shell):
    run, home, budget = shell
    directory = home / ".config/tasks"
    directory.mkdir()
    (directory / "records-route.enrolled").write_text("1\n")
    helper = budget.with_name("ops-policy")
    helper.write_text(
        '#!/bin/sh\n[ "$1" = route-session ] && [ "$3" = codex ] || exit 9\n'
        '[ "$4" = -C ] && [ "$5" = "moved checkout" ] || exit 10\n'
        'echo "Records are on Titan. Start the project session there." >&2\nexit 1\n'
    )
    helper.chmod(0o755)
    result = run("codex", "-C", "moved checkout", setting="0")
    assert result.returncode == 1
    assert "Records are on Titan" in result.stderr
    assert not result.stdout


def test_enabled_failure_and_invalid_setting_never_launch_native(shell):
    run, _, budget = shell
    budget.write_text("#!/bin/sh\nexit 11\n")
    result = run("claude")
    assert result.returncode == 11 and result.stdout == ""
    budget.unlink()
    result = run("claude")
    assert result.returncode == 127 and result.stdout == ""
    result = run("claude", setting="typo")
    assert result.returncode == 2 and result.stdout == ""
    assert "HOSTKIT_AGENT_SESSIONS" in result.stderr


def test_scope_route_keeps_terminal_input(shell):
    master, slave = pty.openpty()
    try:
        result = shell[0]("claude", stdin=slave)
    finally:
        os.close(slave)
        os.close(master)
    assert result.returncode == 7, result.stderr
    data = json.loads(result.stdout)
    assert data["tty"] and data["scoped"] == "1"


def test_titan_drift_compares_the_unit_policy_and_opt_in(tmp_path):
    host = ROOT / "hosts/titan"
    env = {"HOME": str(tmp_path / "home"), "PATH": "/usr/bin:/bin",
           "XDG_CONFIG_HOME": str(tmp_path / "config"), "GIT_CONFIG_GLOBAL": os.devnull,
           "GIT_CONFIG_NOSYSTEM": "1"}
    # The existing drift tool is the interface consumed by the dotfiles recipe.
    drift = shutil.which("host-drift")
    assert drift, "host-drift must be installed for this focused integration check"
    manifest = tomllib.loads((host / "adopted.toml").read_text())
    for entry in manifest["file"] + manifest["block"]:
        source = (host / entry["source"]).read_text()
        path = tmp_path / "installed" / entry["installed"].replace("~", env["HOME"]).lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        if "marker" in entry:
            source = f'# >>> {entry["marker"]} >>>\n{source}# <<< {entry["marker"]} <<<\n'
        path.write_text(source)
    argv = [drift, str(host), "--host", "titan", "--root", str(tmp_path / "installed")]
    check = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=15)
    assert check.returncode == 0, check.stderr + check.stdout
    assert check.stdout.count("ok ") == len(manifest["file"]) + len(manifest["block"])
    policy = tomllib.loads((host / "governor.toml").read_text())
    assert policy["slices"]["burst"] == "agents.slice"
    assert policy["scope"]["nice"] == 10
    unit = host / "systemd/user/agents.slice"
    installed = tmp_path / "installed" / env["HOME"].lstrip("/") / ".config/systemd/user/agents.slice"
    installed.write_text(unit.read_text().replace("CPUQuota=1600%\n", ""))
    check = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=15)
    assert check.returncode == 1
    assert "drift" in check.stdout and "agents.slice" in check.stdout


def unit_file(name):
    """A titan user unit's settings by section, as systemd reads them: keys keep their case."""
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str
    parser.read_string((ROOT / "hosts/titan/systemd/user" / name).read_text())
    return parser


def test_titan_governor_policy_names_unit_and_both_slices_and_enforces():
    units = ROOT / "hosts/titan/systemd/user"
    policy = tomllib.loads((ROOT / "hosts/titan/governor.toml").read_text())
    assert policy["governor"] is True
    assert policy["enforce"] is True
    assert policy["unit"] == "host-governor.service"
    assert policy["slices"] == {"burst": "agents.slice", "steady": "jobs.slice"}
    assert policy["scope"]["nice"] == 10
    assert (units / policy["unit"]).is_file()
    for name in policy["slices"].values():
        # The governor reverts a slice to its unit file: the quota is set there, never in a drop-in.
        assert unit_file(name)["Slice"]["CPUQuota"].endswith("%"), name
        assert not (units / f"{name}.d").exists(), name
    assert unit_file("jobs.slice")["Slice"]["CPUQuota"] == "800%"


def test_titan_unit_files_read_16_and_8():
    assert unit_file("agents.slice")["Slice"]["CPUQuota"] == "1600%"
    assert unit_file("jobs.slice")["Slice"]["CPUQuota"] == "800%"
    for name in ("agents.slice", "jobs.slice"):
        assert "CPUAccounting" not in unit_file(name)["Slice"], name


def test_europa_uses_four_burst_workers_in_both_modes():
    policy = tomllib.loads((ROOT / "hosts/europa/governor.toml").read_text())
    assert policy["governor"] is False
    assert {name: mode["burst"]["cpus"] for name, mode in policy["modes"].items()} == {
        "day": 4, "night": 4,
    }


def test_governor_service_start_limit_is_in_the_unit_section():
    unit = unit_file("host-governor.service")
    # systemd reads the start limit in [Unit] only, and ignores it in [Service].
    assert unit["Unit"]["StartLimitIntervalSec"] == "60"
    assert unit["Unit"]["StartLimitBurst"] == "3"
    assert not [key for key in unit["Service"] if key.startswith("StartLimit")]
    assert dict(unit["Service"]) == {
        "Type": "notify", "NotifyAccess": "main",
        "ExecStart": "%h/.local/bin/host-governor",
        "ExecStopPost": "%h/.local/bin/host-governor cleanup",
        "WatchdogSec": "30", "Restart": "on-failure", "RestartSec": "5",
        "Slice": "background.slice",
    }
    assert dict(unit["Install"]) == {"WantedBy": "default.target"}


def run_on_terminal(shell, name, **kwargs):
    """Run with stdin and stdout on one pseudo-terminal; the stub's JSON line."""
    master, slave = pty.openpty()
    try:
        result = shell[0](name, "a b", stdin=slave, stdout=slave, **kwargs)
        os.close(slave)
        slave = None
        out = b""
        while True:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
    finally:
        if slave is not None:
            os.close(slave)
        os.close(master)
    assert result.returncode == 7, result.stderr
    return json.loads(out.decode().strip().splitlines()[-1])


@pytest.mark.parametrize("setting", ["0", "1"])
@pytest.mark.parametrize(("name", "tinted"), [
    ("claude", True), ("codex", True), ("agy", True), ("cl", True), ("co", True),
    ("ay", True), ("clw", True), ("cowor", True),
    ("pi", False), ("opencode", False), ("crush", False),
])
def test_terminal_sessions_run_behind_tint(shell, name, tinted, setting):
    data = run_on_terminal(shell, name, setting=setting)
    assert data["tty"]
    assert (data["tinted"] == "1") is tinted
    assert data["scoped"] == ("1" if setting == "1" else None)
    assert data["argv"][-1] == "a b"


def test_terminal_session_without_tint_runs_plain(shell):
    run, home, _ = shell
    (home.parent / "bin" / "tint").unlink()
    data = run_on_terminal(shell, "claude")
    assert data["tool"] == "claude" and data["tinted"] is None and data["scoped"] == "1"


@pytest.fixture
def full_shell(tmp_path):
    """Load every function fragment, as zshrc does, around stand-ins that report their key."""
    home, bin_dir = tmp_path / "home", tmp_path / "bin"
    keys = home / ".config/keys"
    routes = home / ".config/tasks"
    for directory in (keys, routes, bin_dir):
        directory.mkdir(parents=True)
    (routes / "records-route.enrolled").write_text("1\n")
    (keys / "OPENROUTER_API_KEY").write_text("fake-openrouter\n")
    (bin_dir / "with-key").symlink_to(ROOT / "bin/with-key")
    report = 'echo "NAME ${OPENROUTER_API_KEY-nokey} ${TASKS_MAX_COMPLEXITY-unset} $*"'
    for name, then in {
        "ops-policy": 'exit "${TEST_DENY-0}"', "host-budget": 'shift 2; exec "$@"',
        "crush": "exit 7", "opencode": "exit 7",
    }.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{report.replace('NAME', name)}\n{then}\n")
        (bin_dir / name).chmod(0o755)

    def run(command, **extra_env):
        return subprocess.run(
            ["zsh", "-f", "-c", 'source "$1"; eval "$2"; s=$?; '
             'print -r -- "after ${OPENROUTER_API_KEY-nokey}"; exit $s',
             "zsh", str(ROOT / "shell/functions"), command],
            env={"HOME": str(home), "PATH": f"{bin_dir}:/usr/bin:/bin", "ZDOTDIR": str(home),
                 "HOSTKIT_AGENT_SESSIONS": "1", **extra_env},
            cwd=home, text=True, timeout=15, capture_output=True)
    return run


def test_only_crush_itself_gets_its_key_inside_the_admitted_scope(full_shell):
    result = full_shell("crush -y 'a b'")
    assert result.returncode == 7, result.stderr
    policy, budget, crush, after = result.stdout.splitlines()
    assert policy.startswith("ops-policy nokey") and policy.endswith("crush -y a b")
    assert budget == "host-budget nokey mid session -- with-key OPENROUTER_API_KEY -- crush -y a b"
    assert crush == "crush fake-openrouter mid -y a b"
    assert after == "after nokey"


@pytest.mark.parametrize("tool", ["crush", "opencode"])
def test_a_denied_mid_tier_session_never_launches(full_shell, tool):
    result = full_shell(tool, TEST_DENY="1")
    assert result.returncode == 1
    assert [line.split()[0] for line in result.stdout.splitlines()] == ["ops-policy", "after"]


def test_opencode_is_scoped_without_a_key(full_shell):
    result = full_shell("opencode run", TASKS_MAX_COMPLEXITY="high")
    assert result.returncode == 7, result.stderr
    assert result.stdout.splitlines()[-2] == "opencode nokey high run"
    assert "host-budget nokey high session -- opencode run" in result.stdout


@pytest.mark.parametrize(("value", "seen"), [("high", "high"), ("", "")])
def test_the_callers_complexity_envelope_wins(full_shell, value, seen):
    result = full_shell("crush", TASKS_MAX_COMPLEXITY=value)
    assert f"crush fake-openrouter {seen} " in result.stdout
