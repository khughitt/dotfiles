"""Check governor smoke verdicts without a live user manager."""

from contextlib import contextmanager
import importlib.util
import json
import signal
import subprocess
from types import SimpleNamespace
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SMOKE = ROOT / "scripts/agent-session-smoke.py"

GOVERNED_POLICY = """
governor = true
enforce = true
[slices]
burst = "agents.slice"
steady = "jobs.slice"
[scope]
nice = 10
[modes.day.burst]
max_cpus = 8
min_pool = 4
[modes.night.burst]
max_cpus = 16
min_pool = 4
"""


def smoke_tool():
    assert SMOKE.exists(), "synthetic verification tool is missing"
    spec = importlib.util.spec_from_file_location("agent_session_smoke", SMOKE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_terminal_probe_requires_all_descriptors_and_controlling_terminal(tmp_path):
    smoke = smoke_tool()
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}
    code = """import json, os
try:
    with open("/dev/tty") as terminal:
        foreground = os.tcgetpgrp(terminal.fileno()) == os.getpgrp()
except OSError:
    foreground = False
print(json.dumps(dict(tty=[os.isatty(fd) for fd in (0,1,2)], foreground=foreground, token=input())))
raise SystemExit(7)
"""
    result = smoke.terminal_round_trip([sys.executable, "-c", code], env, tmp_path)
    assert result["tty"] == [True, True, True]
    lose_stderr = "import os; os.dup2(os.open(os.devnull, os.O_WRONLY), 2);\n"
    with pytest.raises(RuntimeError, match="terminal"):
        smoke.terminal_round_trip([sys.executable, "-c", lose_stderr + code], env, tmp_path)


@pytest.mark.parametrize(("usage", "throttles", "expected"), [
    (24_000_000, 10, "pass"), (28_800_000, 10, "pass"), (28_800_001, 10, "over-quota"),
    (20_000_000, 10, "unqualified"), (24_000_000, 0, "unqualified"),
])
def test_smoke_requires_saturation_and_enforces_period_tolerance(usage, throttles, expected):
    smoke = smoke_tool()
    result = smoke.assess_sample({"usage_usec": 100, "nr_throttled": 2},
                                 {"usage_usec": 100 + usage, "nr_throttled": 2 + throttles},
                                 elapsed=1.0, quota=2_400_000, period=100_000)
    assert result["verdict"] == expected


def test_smoke_checks_each_direct_scope_and_priority(tmp_path):
    smoke = smoke_tool()
    slice_dir = tmp_path / "agents.slice"
    scoped = slice_dir / "agent.scope"
    scoped.mkdir(parents=True)
    (scoped / "cpu.weight").write_text("100\n")
    assert smoke.check_scope(slice_dir, scoped, 10) is None
    for wrong_path, nice in [(slice_dir, 10), (scoped / "nested.scope", 10), (scoped, 19)]:
        with pytest.raises(RuntimeError):
            smoke.check_scope(slice_dir, wrong_path, nice)


def test_smoke_reaps_a_child_that_ignores_the_cleanup_deadline(tmp_path):
    smoke = smoke_tool()
    home = tmp_path / "home"
    home.mkdir()
    child = subprocess.Popen(
        [sys.executable, "-c",
         'import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print("ready", flush=True); time.sleep(60)'],
        env={"HOME": str(home), "PATH": "/usr/bin:/bin"}, start_new_session=True,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert child.stdout.readline() == "ready\n"
        smoke.cleanup([child], grace=0.05)
        assert child.poll() == -signal.SIGKILL
    finally:
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)
        child.stdout.close()


@pytest.mark.parametrize(("state", "capacity", "leases", "allowances", "agents", "jobs", "error"), [
    ("enforcing", 24, [], 0, 24, 8, None),
    ("enforcing", 20, [], 0, 20, 8, None),
    ("enforcing", 20, [{"container": False, "charge": 4}] * 2, 0, 12, 8, None),
    ("enforcing", 20, [{"container": True, "charge": 4}] * 2, 0.4, 11.6, 0.4, None),
    ("fallback", None, [], 0, 16, 8, None),
    ("fallback", None, [], 0, 24, 8, "agents.slice"),
    ("enforcing", 20, [{"container": False, "charge": 4}] * 2, 0, 13, 8, "agents.slice"),
    ("enforcing", 20, [{"container": False, "charge": 4}], 0, 16, 8, "jobs.slice"),
    ("enforcing", 20, [{"container": False, "charge": 4}, {"container": True, "charge": 4}],
     0.2, 11.8, 4.2, None),
    ("enforcing", 24, [], 0, 24, 4, "jobs.slice"),
])
def test_assess_limits(state, capacity, leases, allowances, agents, jobs, error):
    smoke = smoke_tool()
    show = {"capacity": capacity, "withheld": sum(lease["charge"] for lease in leases),
            "allowances": allowances, "min_pool": 4, "leases": leases}
    result = smoke.assess_limits(state, show, agents, jobs)
    if error is None:
        assert result is None
    else:
        assert error in result


@pytest.mark.parametrize(("ceiling", "slice_quota", "idle", "qualified"), [
    (16, 24, 16, True),
    (8, 12, 10, True),
    (16, 12, 16, False),
    (8, 12, 7.99, False),
])
def test_saturation_requires_headroom(ceiling, slice_quota, idle, qualified):
    result = smoke_tool().headroom(ceiling, slice_quota, idle)
    if qualified:
        assert result is None
    else:
        assert "insufficient headroom" in result


def test_smoke_reads_the_governor_schema(tmp_path):
    smoke = smoke_tool()
    policy = tmp_path / "governor.toml"
    policy.write_text(GOVERNED_POLICY)
    assert smoke.read_policy(policy)["slices"]["steady"] == "jobs.slice"
    policy.write_text(policy.read_text().replace('steady = "jobs.slice"', 'steady = "other.slice"'))
    with pytest.raises(RuntimeError, match="policy with agents.slice"):
        smoke.read_policy(policy)


def test_placement_checks_both_scope_ceilings_and_takes_no_sample(tmp_path, monkeypatch):
    smoke = smoke_tool()
    burst = tmp_path / "agents.slice"
    checked = []

    @contextmanager
    def launch(verb, workers):
        checked.append((verb, workers))
        yield burst / f"{verb}.scope"

    def never_sample(_scope):
        pytest.fail("placement read CPU statistics")

    for verb in ("session", "run"):
        scope = burst / f"{verb}.scope"
        scope.mkdir(parents=True)
        (scope / "cpu.max").write_text("800000 100000")
    monkeypatch.setattr(smoke, "cpu_stat", never_sample)
    assert smoke.placement(launch, 8)["verdict"] == "pass"
    assert checked == [("session", 1), ("run", 1)]
    (burst / "session.scope/cpu.max").write_text("1600000 100000")
    with pytest.raises(RuntimeError, match="session.scope"):
        smoke.placement(launch, 8)
    (burst / "session.scope/cpu.max").write_text("800000 100000")
    (burst / "run.scope/cpu.max").write_text("1600000 100000")
    with pytest.raises(RuntimeError, match="run.scope"):
        smoke.placement(launch, 8)


def test_placement_requires_distinct_sibling_scopes(tmp_path):
    smoke = smoke_tool()

    @contextmanager
    def reused(_verb, _workers):
        yield tmp_path / "agents.slice/reused.scope"

    with pytest.raises(RuntimeError, match="distinct sibling scopes"):
        smoke.placement(reused, None)


def test_saturation_scopes_run_separately_with_ceiling_plus_two(tmp_path, monkeypatch):
    smoke = smoke_tool()
    burst = tmp_path / "agents.slice"
    burst.mkdir()
    (burst / "cpu.max").write_text("2400000 100000")
    env = fake_manager(smoke, tmp_path, monkeypatch, {
        "agents.slice": "ActiveState=active\nControlGroup=/agents.slice\nCPUQuotaPerSecUSec=4s\n",
    })
    active, started = [], []
    scope = tmp_path / "scope"
    scope.mkdir()
    (scope / "cpu.max").write_text("1600000 100000")

    @contextmanager
    def launch(verb, workers):
        assert not active
        active.append(verb)
        started.append((verb, workers))
        try:
            yield scope
        finally:
            active.pop()

    def sample(measured_scope, duration, stopped, *, ceiling):
        assert ceiling == 16
        assert len(active) == 1
        assert measured_scope == scope
        return {"verdict": "pass"}

    monkeypatch.setenv("OPS_BUDGET", "2")
    monkeypatch.setattr(smoke, "idle_cpus", lambda: 16)
    monkeypatch.setattr(smoke, "sample_scope", sample)
    assert smoke.saturation(launch, burst, 16, 2, lambda: False, env)["verdict"] == "pass"
    assert started == [("session", 18), ("run", 18)]
    monkeypatch.setattr(smoke, "idle_cpus", lambda: 15.9)
    started.clear()
    result = smoke.saturation(launch, burst, 16, 2, lambda: False, env)
    assert result["verdict"] == "unqualified"
    assert "insufficient headroom" in result["reason"]
    assert started == []


@pytest.mark.parametrize(("state", "limits", "placement", "saturation", "expected"), [
    ("fallback", "pass", "pass", "not run", 0),
    ("fallback", "fail", "pass", "not run", 1),
    ("enforcing", "pass", "fail", "not run", 1),
    ("enforcing", "pass", "pass", "unqualified", 1),
    ("enforcing", "pass", "pass", "pass", 0),
])
def test_exit_names_passed_and_failed_verdicts(state, limits, placement, saturation, expected,
                                                monkeypatch, capsys):
    smoke = smoke_tool()
    monkeypatch.setattr(sys, "argv", [str(SMOKE), "--policy", str(SMOKE),
                                     "--host-budget", str(SMOKE), "--duration", "2"])
    result = {"state": state, "limits": {"verdict": limits}, "placement": {"verdict": placement},
              "saturation": {"verdict": saturation}}
    monkeypatch.setattr(smoke, "smoke", lambda *_args: result)
    assert smoke.main() == expected
    assert json.loads(capsys.readouterr().out) == result


def test_fallback_checks_limits_and_placement_without_saturation(tmp_path, monkeypatch):
    smoke = smoke_tool()
    policy = tmp_path / "governor.toml"
    policy.write_text(GOVERNED_POLICY)
    launched, snapshots = [], []

    def quota(path, _env):
        return {"agents.slice": 16, "jobs.slice": 8}[path.name]

    @contextmanager
    def worker(_budget, _policy, _env, slice_dir, verb, count, _stopped, *, ceiling=None):
        launched.append((verb, count))
        yield slice_dir / f"{verb}.scope"

    def snapshot(*_args):
        snapshots.append(1)
        return {"state": "stopped", "mode": "night", "leases": []}

    def never_sample(*_args):
        pytest.fail("fallback attempted saturation")

    monkeypatch.setattr(smoke, "cgroup_of", lambda _pid: tmp_path)
    monkeypatch.setattr(smoke, "read_snapshot", snapshot)
    monkeypatch.setattr(smoke, "slice_quota", quota)
    monkeypatch.setattr(smoke, "worker_scope", worker)
    monkeypatch.setattr(smoke, "saturation", never_sample)
    result = smoke.smoke(policy, tmp_path / "host-budget", 2)
    assert snapshots == [1]
    assert launched == [("session", 1), ("run", 1)]
    assert result["state"] == "fallback"
    assert result["limits"]["verdict"] == result["placement"]["verdict"] == "pass"
    assert result["saturation"]["verdict"] == "not run"


def test_limits_retry_once_after_last_lease_expires(tmp_path, monkeypatch):
    smoke = smoke_tool()
    policy = tmp_path / "governor.toml"
    policy.write_text(GOVERNED_POLICY)
    burst, steady = tmp_path / "agents.slice", tmp_path / "jobs.slice"
    jobs_quotas, waits = iter((4, 8)), []
    show = {"state": "enforcing", "mode": "day", "capacity": 24, "allowances": 0,
            "withheld": 0, "interval": 5, "leases": []}
    monkeypatch.setattr(smoke, "read_snapshot", lambda *_args: show)
    monkeypatch.setattr(smoke, "slice_quota", lambda path, _env: 24 if path == burst else next(jobs_quotas))
    monkeypatch.setattr(smoke.time, "sleep", waits.append)
    state, ceiling, result = smoke.limit_report(tmp_path / "host-budget", policy,
                                               smoke.read_policy(policy), {}, burst, steady)
    assert waits == [5]
    assert (state, ceiling, result["verdict"]) == ("enforcing", 8, "pass")


def test_session_pool_refuses_burst_worker_variables(tmp_path, monkeypatch):
    smoke = smoke_tool()
    monkeypatch.setattr(smoke, "cgroup_of", lambda _pid: tmp_path / "agents.slice/session.scope")
    monkeypatch.setattr(smoke, "check_scope", lambda *_args: None)
    monkeypatch.setenv("OPS_WORKERS", "1")
    with pytest.raises(RuntimeError, match="unexpectedly received"):
        smoke.worker_pool("unbudgeted", 0)


def test_stopped_saturation_has_no_preflight_or_launch(tmp_path, monkeypatch):
    smoke = smoke_tool()

    def unexpected(*_args):
        pytest.fail("interrupted saturation attempted more work")

    monkeypatch.setattr(smoke, "slice_quota", unexpected)
    with pytest.raises(InterruptedError):
        smoke.saturation(unexpected, tmp_path, 8, 2, lambda: True, {})


def test_stopped_worker_does_not_launch(tmp_path, monkeypatch):
    smoke = smoke_tool()

    def unexpected(*_args, **_kwargs):
        pytest.fail("interrupted worker attempted to launch a process")

    monkeypatch.setattr(smoke.subprocess, "Popen", unexpected)
    with pytest.raises(InterruptedError), smoke.worker_scope(
        tmp_path / "host-budget", tmp_path / "governor.toml", {}, tmp_path, "session", 1, lambda: True,
    ):
        pytest.fail("interrupted worker produced a scope")


def test_smoke_refuses_stale_snapshot_before_placement(tmp_path, monkeypatch):
    smoke = smoke_tool()
    policy = tmp_path / "governor.toml"
    policy.write_text(GOVERNED_POLICY)

    def unexpected(*_args):
        pytest.fail("stale governor status advanced to quota or placement checks")

    monkeypatch.setattr(smoke, "cgroup_of", lambda _pid: tmp_path)
    monkeypatch.setattr(smoke, "read_snapshot", lambda *_args: {"state": "stale"})
    monkeypatch.setattr(smoke, "slice_quota", unexpected)
    monkeypatch.setattr(smoke, "worker_scope", unexpected)
    with pytest.raises(RuntimeError, match="found stale"):
        smoke.smoke(policy, tmp_path / "host-budget", 2)


def test_sample_stops_on_interrupt(tmp_path, monkeypatch):
    smoke = smoke_tool()
    scope = tmp_path / "test.scope"
    scope.mkdir()
    (scope / "cpu.max").write_text("800000 100000")
    ticks = iter((0, 0, 0, 3, 3))
    monkeypatch.setattr(smoke.time, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(smoke.time, "sleep", lambda _duration: None)
    monkeypatch.setattr(smoke, "cpu_stat", lambda _scope: {"usage_usec": 0, "nr_throttled": 0})
    with pytest.raises(InterruptedError):
        smoke.sample_scope(scope, 2, lambda: True, ceiling=8)


@pytest.mark.parametrize("failed", ["limits", "placement"])
def test_enforcing_with_a_failed_check_skips_saturation(failed, tmp_path, monkeypatch):
    smoke = smoke_tool()
    policy = tmp_path / "governor.toml"
    policy.write_text(GOVERNED_POLICY)

    def unexpected(*_args):
        pytest.fail("saturation ran despite a failed check")

    monkeypatch.setattr(smoke, "cgroup_of", lambda _pid: tmp_path)
    monkeypatch.setattr(
        smoke, "limit_report", lambda *_args:
        ("enforcing", 8, {"verdict": "fail" if failed == "limits" else "pass"}),
    )
    monkeypatch.setattr(
        smoke, "placement", lambda *_args: {"verdict": "fail" if failed == "placement" else "pass"},
    )
    monkeypatch.setattr(smoke, "saturation", unexpected)
    assert smoke.smoke(policy, tmp_path / "host-budget", 2)["saturation"]["verdict"] == "not run"


def test_pool_refuses_to_run_outside_agents_slice(tmp_path, monkeypatch):
    smoke = smoke_tool()
    monkeypatch.setattr(smoke, "cgroup_of", lambda _pid: tmp_path / "other.slice/scope.scope")
    with pytest.raises(RuntimeError, match="requires a direct agents.slice scope"):
        smoke.worker_pool("unbudgeted", 0)


def test_worker_readiness_keeps_stopped_governor_warning_out_of_json(tmp_path, monkeypatch, capfd):
    smoke = smoke_tool()
    slice_dir = tmp_path / "agents.slice"
    scope = slice_dir / "run.scope"
    budget = tmp_path / "host-budget"
    budget.write_text(
        "#!/bin/sh\n"
        '[ "$1" = run ] && [ "$4" = --cpus ] && [ "$5" = 1 ] || exit 64\n'
        "printf '%s\\n' 'host-budget: the governor is stopped' >&2\n"
        f"printf '%s\\n' '{json.dumps({'pid': 42, 'scope': str(scope)})}'\n"
        "read -r input || exit 0\n"
        "printf '%s\\n' '{\"workers\":1}'\n"
        "read -r input || exit 0\n",
    )
    budget.chmod(0o755)
    monkeypatch.setattr(smoke, "cgroup_of", lambda _pid: scope)
    monkeypatch.setattr(smoke.os, "getpriority", lambda *_args: 10)
    monkeypatch.setattr(smoke, "check_scope", lambda *_args: None)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    with smoke.worker_scope(budget, tmp_path / "policy", env, slice_dir, "run", 1, lambda: False) as found:
        assert found == scope
    assert "governor is stopped" in capfd.readouterr().err


def test_sample_is_unqualified_if_the_scope_quota_changes(tmp_path, monkeypatch):
    smoke = smoke_tool()
    quotas = iter(((800000, 100000), (1600000, 100000)))
    times = iter((0, 3, 3))
    monkeypatch.setattr(smoke, "read_cpu_max", lambda _scope: next(quotas))
    monkeypatch.setattr(smoke.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(smoke, "cpu_stat", lambda _scope: {"usage_usec": 0, "nr_throttled": 0})
    result = smoke.sample_scope(tmp_path, 2, lambda: False, ceiling=8)
    assert result == {"verdict": "unqualified", "reason": "scope ceiling changed during sampling"}


def test_smoke_requires_a_caller_outside_the_burst_slice(tmp_path, monkeypatch):
    smoke = smoke_tool()
    policy = tmp_path / "governor.toml"
    policy.write_text(GOVERNED_POLICY)
    uid = smoke.os.getuid()
    current = tmp_path / f"user.slice/user-{uid}.slice/user@{uid}.service/agents.slice/test.scope"

    def unexpected(*_args):
        pytest.fail("smoke advanced with its caller inside agents.slice")

    monkeypatch.setattr(smoke, "CGROUP", tmp_path)
    monkeypatch.setattr(smoke, "cgroup_of", lambda _pid: current)
    monkeypatch.setattr(smoke, "limit_report", unexpected)
    with pytest.raises(RuntimeError, match="outside agents.slice"):
        smoke.smoke(policy, tmp_path / "host-budget", 2)


def test_host_cpu_sampling_requires_the_aggregate_counter(tmp_path, monkeypatch):
    smoke = smoke_tool()
    proc_stat = tmp_path / "stat"
    monkeypatch.setattr(smoke, "Path", lambda _path: proc_stat)
    counters = "10 2 3 30 9 4 5 6 99 88\n"
    proc_stat.write_text("cpu " + counters)
    assert smoke.busy_ticks() == 30
    proc_stat.write_text("cpu0 " + counters)
    with pytest.raises(RuntimeError, match="aggregate CPU counters"):
        smoke.busy_ticks()


def test_cpu_quota_requires_positive_period_and_preserves_unlimited(tmp_path):
    smoke = smoke_tool()
    cpu_max = tmp_path / "cpu.max"
    cpu_max.write_text("800000 100000\n")
    assert smoke.cpu_quota(tmp_path) == 8
    cpu_max.write_text("max 100000\n")
    assert smoke.cpu_quota(tmp_path) is None
    cpu_max.write_text("800000 0\n")
    with pytest.raises(RuntimeError, match="invalid CPU period"):
        smoke.cpu_quota(tmp_path)


def fake_manager(smoke, tmp_path, monkeypatch, reports):
    env = {"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"}

    def read_manager(args, **opts):
        assert args[:-1] == ["systemctl", "--user", "show", "-p", "ActiveState,ControlGroup,CPUQuotaPerSecUSec"]
        assert opts["check"] and opts["env"] == env
        return SimpleNamespace(stdout=reports[args[-1]])

    monkeypatch.setattr(smoke, "CGROUP", tmp_path)
    monkeypatch.setattr(smoke.subprocess, "run", read_manager)
    return env


@pytest.mark.parametrize(("reported", "agents", "mode"), [
    ("stopped", 16, "fallback"),
    ("enforcing", 24, "enforcing"),
])
@pytest.mark.parametrize(("old", "managed", "verdict"), [
    (None, 8, "pass"), (4, 8, "pass"), (8, 4, "fail"),
])
def test_limits_ignore_detached_jobs_cgroup(tmp_path, monkeypatch, reported, agents, mode, old, managed, verdict):
    smoke = smoke_tool()
    burst, steady = tmp_path / "agents.slice", tmp_path / "jobs.slice"
    burst.mkdir()
    (burst / "cpu.max").write_text(f"{agents * 100000} 100000")
    if old is not None:
        steady.mkdir()
        (steady / "cpu.max").write_text(f"{old * 100000} 100000")
    show = {"state": reported, "mode": "day", "capacity": 24, "withheld": 0,
            "allowances": 0, "interval": 5, "leases": []}
    monkeypatch.setattr(smoke, "read_snapshot", lambda *_args: show)
    monkeypatch.setattr(smoke.time, "sleep", lambda _: None)
    env = fake_manager(smoke, tmp_path, monkeypatch, {
        "agents.slice": "ActiveState=active\nControlGroup=/agents.slice\nCPUQuotaPerSecUSec=4s\n",
        "jobs.slice": f"ActiveState=inactive\nControlGroup=\nCPUQuotaPerSecUSec={managed}s\n",
    })
    policy = tmp_path / "governor.toml"
    policy.write_text(GOVERNED_POLICY)
    state, _, result = smoke.limit_report(tmp_path / "host-budget", policy, smoke.read_policy(policy),
                                          env, burst, steady)
    assert state == mode
    assert result["quotas"] == {"agents": agents, "jobs": managed}
    assert result["verdict"] == verdict


@pytest.mark.parametrize(("state", "group", "present"), [
    ("deactivating", "/jobs.slice", True), ("active", "/other/jobs.slice", True),
    ("active", "", True), ("active", "/jobs.slice", False),
])
def test_slice_requires_active_matching_group_and_present_cpu_max(tmp_path, monkeypatch, state, group, present):
    smoke = smoke_tool()
    steady = tmp_path / "jobs.slice"
    steady.mkdir()
    if present:
        (steady / "cpu.max").write_text("400000 100000")
    env = fake_manager(smoke, tmp_path, monkeypatch, {
        "jobs.slice": f"ControlGroup={group}\nCPUQuotaPerSecUSec=8s\nActiveState={state}\n",
    })
    assert smoke.slice_quota(steady, env) == 8


def test_slice_refuses_incomplete_manager_report(tmp_path, monkeypatch):
    smoke = smoke_tool()
    steady = tmp_path / "jobs.slice"
    steady.mkdir()
    (steady / "cpu.max").write_text("800000 100000")
    env = fake_manager(smoke, tmp_path, monkeypatch, {
        "jobs.slice": "ActiveState=active\nCPUQuotaPerSecUSec=8s\n",
    })
    with pytest.raises(RuntimeError, match="ControlGroup"):
        smoke.slice_quota(steady, env)


def test_detached_burst_cgroup_cannot_qualify_saturation(tmp_path, monkeypatch):
    smoke = smoke_tool()
    burst = tmp_path / "agents.slice"
    burst.mkdir()
    (burst / "cpu.max").write_text("2400000 100000")
    env = fake_manager(smoke, tmp_path, monkeypatch, {
        "agents.slice": "ActiveState=inactive\nControlGroup=\nCPUQuotaPerSecUSec=4s\n",
    })
    monkeypatch.setattr(smoke, "idle_cpus", lambda: 24)

    def unexpected(*_args):
        pytest.fail("saturation launched without headroom")

    result = smoke.saturation(unexpected, burst, 8, 2, lambda: False, env)
    assert result["verdict"] == "unqualified"
    assert "insufficient headroom" in result["reason"]


@pytest.mark.parametrize("quota", ["max 100000", "1600000 100000"])
def test_saturation_pool_stays_parked_if_fresh_scope_has_wrong_ceiling(tmp_path, monkeypatch, quota):
    smoke = smoke_tool()
    burst = tmp_path / "agents.slice"
    scope = burst / "test.scope"
    scope.mkdir(parents=True)
    (scope / "cpu.max").write_text(quota)
    launched = tmp_path / "started"
    budget = tmp_path / "host-budget"
    budget.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' '{json.dumps({'pid': 42, 'scope': str(scope)})}'\n"
        "read -r command || exit 0\n"
        f"touch '{launched}'\n",
    )
    budget.chmod(0o755)
    monkeypatch.setattr(smoke, "cgroup_of", lambda _pid: scope)
    monkeypatch.setattr(smoke.os, "getpriority", lambda *_args: 10)
    monkeypatch.setattr(smoke, "check_scope", lambda *_args: None)
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)}
    with pytest.raises(RuntimeError, match="expected 8 CPUs"), smoke.worker_scope(
        budget, tmp_path / "policy", env, burst, "run", 10, lambda: False, ceiling=8,
    ):
        pytest.fail("unqualified scope opened the start gate")
    assert not launched.exists()


@pytest.mark.parametrize("reconciles", [True, False])
def test_jobs_quota_retry_covers_partial_expiry(tmp_path, monkeypatch, reconciles):
    smoke = smoke_tool()
    burst, steady = tmp_path / "agents.slice", tmp_path / "jobs.slice"
    snapshots = iter((7, 4 if reconciles else 7))
    reads, waits = {}, []

    def show(*_args):
        reads["withheld"] = next(snapshots)
        return {"state": "enforcing", "mode": "day", "capacity": 24, "allowances": 0,
                "withheld": reads["withheld"], "interval": 5, "leases": [{"container": False, "charge": 4}]}

    def quota(path, _env):
        if path == burst:
            return 24 - reads["withheld"]
        return reads["withheld"]

    monkeypatch.setattr(smoke, "read_snapshot", show)
    monkeypatch.setattr(smoke, "slice_quota", quota)
    monkeypatch.setattr(smoke.time, "sleep", waits.append)
    policy = tmp_path / "governor.toml"
    policy.write_text(GOVERNED_POLICY)
    _, _, result = smoke.limit_report(tmp_path / "host-budget", policy, smoke.read_policy(policy), {}, burst, steady)
    assert waits == [5]
    assert result["verdict"] == ("pass" if reconciles else "fail")


def test_sample_never_adopts_a_different_initial_ceiling(tmp_path, monkeypatch):
    smoke = smoke_tool()
    (tmp_path / "cpu.max").write_text("800000 100000")

    def unexpected(_scope):
        pytest.fail("sample read usage against a different ceiling")

    monkeypatch.setattr(smoke, "cpu_stat", unexpected)
    result = smoke.sample_scope(tmp_path, 2, lambda: False, ceiling=16)
    assert result["verdict"] == "unqualified"
    assert "ceiling changed" in result["reason"]
