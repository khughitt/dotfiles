#!/usr/bin/env python3
"""Check Titan governor limits, scope placement and CPU saturation."""

import argparse
import errno
import json
import math
import os
import pty
import re
import select
import signal
import subprocess
import sys
import time
import tomllib
from contextlib import contextmanager
from pathlib import Path

CGROUP = Path("/sys/fs/cgroup")
BURST = "agents.slice"
STEADY = "jobs.slice"
TERMINAL_TOKEN = "agent-scope-terminal"
START_POOL = "start"
TIMESPAN = re.compile(r"([0-9]+(?:\.[0-9]+)?)(min|ms|us|μs|h|s)")
TIMESPAN_SECONDS = {"h": 3600, "min": 60, "s": 1, "ms": 1e-3, "us": 1e-6, "μs": 1e-6}


def assess_sample(before, after, *, elapsed, quota, period):
    usage = after["usage_usec"] - before["usage_usec"]
    throttles = after["nr_throttled"] - before["nr_throttled"]
    ceiling = quota / period * elapsed * 1_000_000
    if usage > ceiling + 2 * quota:
        verdict = "over-quota"
    elif usage < 0.9 * ceiling or throttles <= 0:
        verdict = "unqualified"
    else:
        verdict = "pass"
    return {"verdict": verdict, "elapsed_seconds": elapsed, "cpu_seconds": usage / 1_000_000,
            "throttles": throttles, "quota_usec": quota, "period_usec": period}


def cgroup_of(pid):
    for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines():
        if line.startswith("0::/"):
            return CGROUP / line[4:]
    raise RuntimeError(f"pid {pid} has no cgroup v2 membership")


def check_scope(slice_dir, scope, nice):
    if scope.parent != slice_dir or scope.suffix != ".scope":
        raise RuntimeError(f"expected a direct scope under {slice_dir}, got {scope}")
    if nice != 10 or (scope / "cpu.weight").read_text().strip() != "100":
        raise RuntimeError(f"{scope} needs nice 10 and CPUWeight=100")


def terminal_round_trip(argv, env, cwd, timeout=10):
    """Run one scoped launch as a foreground job on a headless controlling PTY."""
    stopping = False

    def stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    pid = None
    master = None
    reaped = False
    passed = False
    try:
        pid, master = pty.fork()
        if pid == 0:
            try:
                os.chdir(cwd)
                os.execvpe(argv[0], argv, env)
            except OSError as error:
                os.write(2, f"{error}\n".encode())
                os._exit(127)
        output = bytearray()
        os.write(master, (TERMINAL_TOKEN + "\n").encode())
        deadline = time.monotonic() + timeout
        eof = False
        while not stopping and time.monotonic() < deadline:
            if not eof and select.select([master], [], [], 0.1)[0]:
                try:
                    block = os.read(master, 4096)
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    block = b""
                output.extend(block)
                eof = not block
                if len(output) > 8192:
                    raise RuntimeError("terminal proof exceeded its output bound")
            if not reaped:
                done, status = os.waitpid(pid, os.WNOHANG)
                reaped = bool(done)
            if reaped and eof:
                reports = [line for line in output.splitlines() if line.startswith(b"{")]
                report = json.loads(reports[-1]) if reports else {}
                if (os.waitstatus_to_exitcode(status) != 7 or report.get("tty") != [True] * 3
                        or report.get("foreground") is not True or report.get("token") != TERMINAL_TOKEN):
                    raise RuntimeError("terminal proof lost descriptors, foreground access, input or exit status")
                passed = True
                return report
            if eof:
                time.sleep(0.01)
        raise RuntimeError("terminal proof interrupted or timed out")
    finally:
        try:
            if pid and not passed:
                try:
                    os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError:
                    # forkpty's child may not yet have created its process group.
                    if not reaped:
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                if not reaped:
                    os.waitpid(pid, 0)
            if master is not None:
                os.close(master)
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)


def cpu_stat(slice_dir):
    return {key: int(value) for key, value in
            (line.split() for line in (slice_dir / "cpu.stat").read_text().splitlines())}


def cleanup(children, grace=2):
    for child in children:
        child.stdin.close()
    for child in children:
        try:
            status = child.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            status = None
        if status is None:
            try:
                os.killpg(child.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                status = child.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                pass
        if status != 0:
            # A failed launcher can leave workers in its process group.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait(timeout=grace)
        child.stdout.close()


def interrupted(_signal, _frame):
    raise InterruptedError("synthetic workload interrupted")


def worker_pool(kind, count, ceiling=None):
    scope = cgroup_of(os.getpid())
    if scope.parent.name != BURST:
        raise RuntimeError("worker pool requires a direct agents.slice scope")
    check_scope(scope.parent, scope, os.nice(0))
    hints = {key: os.environ.get(key) for key in ("OPS_BUDGET", "OPS_WORKERS")}
    if kind == "unbudgeted" and any(value is not None for value in hints.values()):
        raise RuntimeError("session unexpectedly received burst worker variables")
    if kind == "budgeted" and any(value != "1" for value in hints.values()):
        raise RuntimeError("burst launch did not receive the requested one-worker hint")
    if not 1 <= count <= 40:
        raise RuntimeError("invalid worker count")
    children = []
    # The deadline also cleans up if the supervising process disappears.
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGALRM, interrupted)
    signal.alarm(45)
    try:
        print(json.dumps({"pid": os.getpid(), "scope": str(scope)}), flush=True)
        if sys.stdin.buffer.readline() != (START_POOL + "\n").encode():
            return
        if ceiling is not None:
            checked_ceiling(scope, ceiling)
        signals = {signal.SIGTERM, signal.SIGINT, signal.SIGALRM}
        mask = signal.pthread_sigmask(signal.SIG_BLOCK, signals)
        try:
            for _ in range(count):
                pid = os.fork()
                if pid == 0:
                    signal.signal(signal.SIGTERM, signal.SIG_DFL)
                    signal.signal(signal.SIGINT, signal.SIG_DFL)
                    signal.pthread_sigmask(signal.SIG_SETMASK, mask)
                    while True:
                        pass
                children.append(pid)
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, mask)
        print(json.dumps({"workers": len(children)}), flush=True)
        sys.stdin.buffer.read(1)
    finally:
        signal.alarm(0)
        for pid in children:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        for pid in children:
            os.waitpid(pid, 0)


def worker_reading(child, deadline, stopped):
    pending = bytearray()
    while b"\n" not in pending:
        if stopped() or time.monotonic() >= deadline:
            raise RuntimeError("worker readiness interrupted or timed out")
        if not select.select([child.stdout], [], [], 0.1)[0]:
            continue
        chunk = os.read(child.stdout.fileno(), 4096)
        if not chunk or len(pending) + len(chunk) > 8192:
            raise RuntimeError("worker ended without a readiness report")
        pending.extend(chunk)
    line = pending.split(b"\n", 1)[0]
    try:
        return json.loads(line)
    except ValueError:
        raise RuntimeError(f"worker failed readiness: {line.decode(errors='replace')}") from None


def read_policy(policy):
    found = tomllib.loads(policy.read_text())
    if (found["governor"] is not True or found["slices"] != {"burst": BURST, "steady": STEADY}
            or found["scope"]["nice"] != 10):
        raise RuntimeError("expected the titan policy with agents.slice, jobs.slice and nice 10")
    return found


def read_cpu_max(scope):
    quota, period_text = (scope / "cpu.max").read_text().split()
    period = int(period_text)
    if period <= 0:
        raise RuntimeError(f"invalid CPU period in {scope}/cpu.max")
    return (None if quota == "max" else int(quota)), period


def cpu_quota(scope):
    quota, period = read_cpu_max(scope)
    return None if quota is None else quota / period


def slice_quota(scope, env):
    # A stopped slice may leave a detached cgroup with its old quota.
    fields = ("ActiveState", "ControlGroup", "CPUQuotaPerSecUSec")
    result = subprocess.run(
        ["systemctl", "--user", "show", "-p", ",".join(fields), scope.name],
        env=env, check=True, capture_output=True, text=True, timeout=10,
    )
    state = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    missing = [field for field in fields if field not in state]
    if missing:
        raise RuntimeError(f"the user manager did not report {', '.join(missing)} for {scope.name}")
    group = state["ControlGroup"]
    if state["ActiveState"] == "active" and group and CGROUP / group.lstrip("/") == scope:
        try:
            return cpu_quota(scope)
        except FileNotFoundError:
            # The group was pruned after show or has no CPU controller.
            pass
    quota = state["CPUQuotaPerSecUSec"]
    parts = quota.split()
    if parts == ["infinity"]:
        return None
    spans = [TIMESPAN.fullmatch(part) for part in parts]
    if not spans or any(span is None for span in spans):
        raise RuntimeError(f"invalid effective CPU quota for {scope.name}: {quota!r}")
    return sum(float(span[1]) * TIMESPAN_SECONDS[span[2]] for span in spans)


def same_quota(actual, expected):
    return actual is not None and math.isclose(actual, expected, rel_tol=0, abs_tol=0.0001)


def assess_limits(state, show, agents_quota, jobs_quota):
    if state == "fallback":
        expected_agents, expected_jobs = 16, 8
    elif state == "enforcing":
        allowances = show["allowances"]
        expected_agents = show["capacity"] - show["withheld"] - allowances
        if expected_agents < show["min_pool"] - allowances - 0.0001:
            return f"{BURST} capacity is below the mode's burst floor"
        leases = show["leases"]
        expected_jobs = (
            sum(lease["charge"] for lease in leases if lease["container"] is not True) + allowances
            if leases else 8
        )
    else:
        raise ValueError(f"unsupported governor smoke state: {state}")
    for unit, actual, expected in ((BURST, agents_quota, expected_agents), (STEADY, jobs_quota, expected_jobs)):
        if not same_quota(actual, expected):
            return f"{unit} quota is {actual}; expected {expected:g} CPUs"
    return None


def checked_ceiling(scope, ceiling):
    actual = cpu_quota(scope)
    if not same_quota(actual, ceiling):
        raise RuntimeError(f"{scope} ceiling is {actual}; expected {ceiling:g} CPUs")


def placement(launch, ceiling):
    scopes = []
    for verb in ("session", "run"):
        with launch(verb, 1) as scope:
            if ceiling is not None:
                checked_ceiling(scope, ceiling)
            scopes.append(scope)
    if scopes[0] == scopes[1]:
        raise RuntimeError("expected distinct sibling scopes for session and run")
    return {"verdict": "pass", "scopes": [str(scope) for scope in scopes]}


def headroom(ceiling, slice_quota, idle_cpus):
    if slice_quota is None or slice_quota < ceiling or idle_cpus < ceiling:
        return f"insufficient headroom: ceiling {ceiling:g}, slice quota {slice_quota}, idle {idle_cpus:.2f} CPUs"
    return None


def busy_ticks():
    fields = Path("/proc/stat").read_text().splitlines()[0].split()
    if fields[0] != "cpu":
        raise RuntimeError("expected aggregate CPU counters in /proc/stat")
    return sum(int(fields[i]) for i in (1, 2, 3, 6, 7, 8))


def idle_cpus():
    first, start = busy_ticks(), time.monotonic()
    time.sleep(1)
    busy_seconds = (busy_ticks() - first) / os.sysconf("SC_CLK_TCK")
    return os.sysconf("SC_NPROCESSORS_ONLN") - busy_seconds / (time.monotonic() - start)


def sample_scope(scope, duration, stopped, *, ceiling):
    quota, period = read_cpu_max(scope)
    actual = None if quota is None else quota / period
    if not same_quota(actual, ceiling):
        return {"verdict": "unqualified", "reason": "scope ceiling changed before sampling"}
    before = cpu_stat(scope)
    start = time.monotonic()
    end = start + duration
    while time.monotonic() < end:
        if stopped():
            raise InterruptedError("synthetic workload interrupted")
        if read_cpu_max(scope) != (quota, period):
            return {"verdict": "unqualified", "reason": "scope ceiling changed during sampling"}
        time.sleep(min(0.1, max(0, end - time.monotonic())))
    after = cpu_stat(scope)
    elapsed = time.monotonic() - start
    if read_cpu_max(scope) != (quota, period):
        return {"verdict": "unqualified", "reason": "scope ceiling changed during sampling"}
    return assess_sample(before, after, elapsed=elapsed, quota=quota, period=period)


def saturation(launch, burst_slice, ceiling, duration, stopped, env):
    samples = {}
    for verb in ("session", "run"):
        if stopped():
            raise InterruptedError("synthetic workload interrupted")
        reason = headroom(ceiling, slice_quota(burst_slice, env), idle_cpus())
        if reason:
            return {"verdict": "unqualified", "reason": reason, "samples": samples}
        with launch(verb, ceiling + 2) as scope:
            checked_ceiling(scope, ceiling)
            samples[verb] = sample_scope(scope, duration, stopped, ceiling=ceiling)
        if samples[verb]["verdict"] == "over-quota":
            return {"verdict": "over-quota", "samples": samples}
    verdict = "pass" if all(sample["verdict"] == "pass" for sample in samples.values()) else "unqualified"
    return {"verdict": verdict, "samples": samples}


@contextmanager
def worker_scope(host_budget, policy, env, slice_dir, verb, workers, stopped, *, ceiling=None):
    args = [str(host_budget), verb, "--policy", str(policy)]
    if verb == "run":
        args.extend(("--cpus", "1"))
    args.extend(("--", sys.executable, str(Path(__file__).resolve()), "--pool",
                 "budgeted" if verb == "run" else "unbudgeted", "--workers", str(workers)))
    if ceiling is not None:
        args.extend(("--launch-ceiling", str(ceiling)))
    if stopped():
        raise InterruptedError("synthetic workload interrupted")
    child = subprocess.Popen(args, env=env, start_new_session=True, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True)
    try:
        reading = worker_reading(child, time.monotonic() + 10, stopped)
        actual_scope = cgroup_of(reading["pid"])
        if str(actual_scope) != reading["scope"]:
            raise RuntimeError("worker cgroup changed before measurement")
        check_scope(slice_dir, actual_scope, os.getpriority(os.PRIO_PROCESS, reading["pid"]))
        if ceiling is not None:
            checked_ceiling(actual_scope, ceiling)
        if stopped():
            raise InterruptedError("synthetic workload interrupted")
        child.stdin.write(START_POOL + "\n")
        child.stdin.flush()
        ready = worker_reading(child, time.monotonic() + 10, stopped)
        if ready["workers"] != workers:
            raise RuntimeError(f"{verb} started {ready['workers']} workers, expected {workers}")
        yield actual_scope
    finally:
        cleanup([child])
    if child.returncode:
        raise RuntimeError(f"{verb} worker exited {child.returncode}")


def read_snapshot(host_budget, policy, env):
    report = subprocess.run([str(host_budget), "show", "--json", "--policy", str(policy)],
                            env=env, check=True, capture_output=True, text=True, timeout=10)
    return json.loads(report.stdout)


def limit_report(host_budget, policy, config, env, burst_slice, steady_slice):
    for attempt in range(2):
        show = read_snapshot(host_budget, policy, env)
        state = {"enforcing": "enforcing", "stopped": "fallback"}.get(show["state"])
        if state is None:
            raise RuntimeError(f"expected enforcing or stopped governor, found {show['state']}")
        mode = config["modes"][show["mode"]]["burst"]
        ceiling = None if state == "fallback" else mode["max_cpus"]
        quotas = {"agents": slice_quota(burst_slice, env), "jobs": slice_quota(steady_slice, env)}
        why = assess_limits(state, {**show, "min_pool": mode["min_pool"]}, quotas["agents"], quotas["jobs"])
        # Lease expiry can lead the jobs.slice quota update by one governor interval.
        if attempt == 0 and state == "enforcing" and why and why.startswith(STEADY):
            time.sleep(show["interval"])
            continue
        report = {"verdict": "fail" if why else "pass", "quotas": quotas}
        if why:
            report["reason"] = why
        return state, ceiling, report


def smoke(policy, host_budget, duration):
    config = read_policy(policy)
    uid = os.getuid()
    manager = CGROUP / f"user.slice/user-{uid}.slice/user@{uid}.service"
    burst_slice, steady_slice = manager / BURST, manager / STEADY
    if cgroup_of(os.getpid()).is_relative_to(burst_slice):
        raise RuntimeError("run the verifier from an ordinary shell outside agents.slice")
    env = {name: os.environ[name] for name in (
        "PATH", "HOME", "USER", "LANG", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"
    ) if name in os.environ}
    stopping = False

    def request_stop(_signal, _frame):
        nonlocal stopping
        stopping = True

    def stopped():
        return stopping

    def launch(verb, workers):
        return worker_scope(host_budget, policy, env, burst_slice, verb, workers, stopped, ceiling=ceiling)

    previous = {sig: signal.signal(sig, request_stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        state, ceiling, limits = limit_report(host_budget, policy, config, env, burst_slice, steady_slice)
        result = {"state": state, "limits": limits, "placement": {"verdict": "not run"},
                  "saturation": {"verdict": "not run"}}
        try:
            result["placement"] = placement(launch, ceiling)
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
            result["placement"] = {"verdict": "fail", "reason": str(error)}
        if ceiling is not None and all(result[key]["verdict"] == "pass" for key in ("limits", "placement")):
            try:
                result["saturation"] = saturation(launch, burst_slice, ceiling, duration, stopped, env)
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
                result["saturation"] = {"verdict": "fail", "reason": str(error)}
        return result
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--host-budget", type=Path)
    parser.add_argument("--duration", type=int, choices=(2, 30))
    parser.add_argument("--pool", choices=("budgeted", "unbudgeted"), help=argparse.SUPPRESS)
    parser.add_argument("--workers", type=int, default=1, help=argparse.SUPPRESS)
    parser.add_argument("--launch-ceiling", type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    try:
        if args.pool:
            worker_pool(args.pool, args.workers, args.launch_ceiling)
            return 0
        if args.policy is None or args.host_budget is None or args.duration is None:
            parser.error("--policy, --host-budget and --duration are required")
        result = smoke(args.policy.resolve(strict=True), args.host_budget.resolve(strict=True), args.duration)
        print(json.dumps(result))
        checks = ("limits", "placement") if result["state"] == "fallback" else ("limits", "placement", "saturation")
        return 0 if all(result[check]["verdict"] == "pass" for check in checks) else 1
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        print(json.dumps({"limits": {"verdict": "fail", "reason": str(error)},
                          "placement": {"verdict": "not run"}, "saturation": {"verdict": "not run"}}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
