#!/usr/bin/env python3
"""Tests for the NVML-backed gpu-fan-curve daemon.

Exercises the curve math, hysteresis, periodic verify/re-assert, MAXTEMP handback,
NVML failure/recovery policy, environment clearing, ctypes symbol dispatch,
--revert mode, and SIGTERM wakeup without touching a live GPU or Wayland session.
"""

import ast
import ctypes
import ctypes.util
import io
import re
import runpy
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "bin" / "gpu-fan-curve"


@pytest.fixture
def mod():
    return runpy.run_path(str(SCRIPT))


class FakeNvml:
    def __init__(self, error_cls, *, fans=2, temp=40):
        self.error_cls = error_cls
        self.num_fans_val = fans
        self.temp = temp
        self.policies = ["auto"] * fans
        self.targets = [0] * fans
        self.calls = []
        self.fail_on = {}
        self.closed = False

    def _maybe_fail(self, key, msg=None):
        if key in self.fail_on:
            err = self.fail_on[key]
            raise self.error_cls(err if isinstance(err, str) else (msg or f"{key}: failed"))

    def num_fans(self):
        self.calls.append(("num_fans",))
        self._maybe_fail("num_fans")
        return self.num_fans_val

    def temperature(self):
        self.calls.append(("temperature",))
        self._maybe_fail("temperature")
        return self.temp

    def fan_policy(self, fan):
        self.calls.append(("fan_policy", fan))
        self._maybe_fail(("fan_policy", fan))
        self._maybe_fail("fan_policy")
        return self.policies[fan]

    def fan_target(self, fan):
        self.calls.append(("fan_target", fan))
        self._maybe_fail(("fan_target", fan))
        self._maybe_fail("fan_target")
        return self.targets[fan]

    def set_fan_speed(self, fan, percent):
        self.calls.append(("set_fan_speed", fan, percent))
        self._maybe_fail(("set_fan_speed", fan))
        self._maybe_fail("set_fan_speed")
        self.policies[fan] = "manual"
        self.targets[fan] = percent

    def set_fan_auto(self, fan):
        self.calls.append(("set_fan_auto", fan))
        self._maybe_fail(("set_fan_auto", fan))
        self._maybe_fail("set_fan_auto")
        self.policies[fan] = "auto"

    def close(self):
        self.calls.append(("close",))
        self.closed = True


class FakeClock:
    def __init__(self, start=100.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def test_shebang_runs_the_system_interpreter_isolated():
    assert SCRIPT.read_text().splitlines()[0] == "#!/usr/bin/python3 -I"


def test_no_gtk_or_session_dependencies_remain():
    tree = ast.parse(SCRIPT.read_text())
    imports = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
    assert "subprocess" not in imports

    # Collect every non-docstring string constant in executable code.
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstrings.add(first.value)

    code_strings = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in docstrings
    ]
    joined = "\n".join(code_strings)
    for forbidden in ("nvidia-settings", "nvidia-smi", "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY"):
        assert forbidden not in joined


@pytest.mark.parametrize("argv", [["--help"], ["-h"], ["foo"], ["--revert", "extra"]])
def test_rejects_unknown_arguments_before_opening_nvml(mod, argv):
    opened = []
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod["main"](argv, open_nvml=lambda: opened.append(True), environ={})
    assert rc == 2
    assert err.getvalue().startswith("usage: gpu-fan-curve")
    assert out.getvalue() == ""
    assert opened == []


@pytest.mark.parametrize("env", [
    {"POLL": "0"},
    {"POLL": "-1"},
    {"POLL": "abc"},
    {"POLL": "nan"},
    {"POLL": "inf"},
    {"HYST": "-1"},
    {"HYST": "1.5"},
    {"MAXTEMP": "0"},
    {"MAXTEMP": "hot"},
    {"VERIFY": "0"},
    {"ERROR_BACKOFF": "-5"},
])
def test_rejects_invalid_config_env_before_opening_nvml(mod, env):
    opened = []
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod["main"]([], open_nvml=lambda: opened.append(True), environ=dict(env))
    assert rc == 2
    assert "gpu-fan-curve:" in err.getvalue()
    assert opened == []


@pytest.mark.parametrize("argv", [["--revert"]])
def test_clears_environment_before_opening_nvml(mod, argv):
    seen_env = []
    nvml = FakeNvml(mod["NvmlError"])
    environ = {
        "__NVML_DBG_FILE": "/etc/clobbered",
        "XDG_RUNTIME_DIR": "/run/user/1000",
        "WAYLAND_DISPLAY": "wayland-1",
        "HOME": "/home/user",
        "POLL": "4",
    }

    def open_nvml():
        seen_env.append(dict(environ))
        return nvml

    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod["main"](argv, open_nvml=open_nvml, environ=environ)
    assert (rc, err.getvalue()) == (0, "")
    assert seen_env == [{}]


@pytest.mark.parametrize("temp,expected", [
    (0, 45),
    (30, 45),
    (55, 45),
    (60, 50),
    (65, 55),
    (70, 62),
    (75, 70),
    (85, 100),
    (200, 100),
])
def test_curve_interpolation_is_unchanged(mod, temp, expected):
    assert mod["curve_pct"](temp) == expected


def _make_daemon(mod, open_nvml, **cfg_overrides):
    clock = FakeClock()
    logs = []
    cfg = mod["Config"](**cfg_overrides)
    daemon = mod["Daemon"](cfg, open_nvml=open_nvml, clock=clock, log=logs.append)
    return daemon, clock, logs


def test_engages_manual_control_and_commands_the_floor(mod):
    nvml = FakeNvml(mod["NvmlError"], temp=40)
    daemon, _, logs = _make_daemon(mod, lambda: nvml)

    delay = daemon.step()
    assert delay == 4.0
    assert nvml.policies == ["manual", "manual"]
    assert nvml.targets == [45, 45]
    assert any("manual control engaged" in line for line in logs)
    assert any("temp 40C -> fan 45%" in line for line in logs)


def test_tracks_temperature_curve_with_hysteresis(mod):
    nvml = FakeNvml(mod["NvmlError"], temp=40)
    daemon, clock, logs = _make_daemon(mod, lambda: nvml, hyst=3, verify=60.0)

    daemon.step()
    assert nvml.targets == [45, 45]

    # 57C -> want 47% (diff 2 < hyst 3): no command issued.
    nvml.calls.clear()
    nvml.temp = 57
    clock.advance(4.0)
    daemon.step()
    assert not any(c[0] == "set_fan_speed" for c in nvml.calls)
    assert nvml.targets == [45, 45]

    # 58C -> want 48% (diff 3 >= hyst 3): updates both fans.
    nvml.temp = 58
    clock.advance(4.0)
    daemon.step()
    assert nvml.targets == [48, 48]
    assert any("temp 58C -> fan 48%" in line for line in logs)

    # 75C -> want 70%: updates both fans.
    nvml.temp = 75
    clock.advance(4.0)
    daemon.step()
    assert nvml.targets == [70, 70]
    assert any("temp 75C -> fan 70%" in line for line in logs)


def test_reasserts_control_after_an_external_reset(mod):
    nvml = FakeNvml(mod["NvmlError"], temp=40)
    daemon, clock, logs = _make_daemon(mod, lambda: nvml, verify=60.0)

    daemon.step()
    assert nvml.policies == ["manual", "manual"]
    assert nvml.targets == [45, 45]

    # External reset puts fan 1 back to automatic control.
    nvml.policies[1] = "auto"
    nvml.targets[1] = 0
    nvml.calls.clear()

    clock.advance(60.0)
    daemon.step()

    assert nvml.policies == ["manual", "manual"]
    assert nvml.targets == [45, 45]
    assert any("reset externally" in line for line in logs)
    assert ("set_fan_speed", 0, 45) in nvml.calls
    assert ("set_fan_speed", 1, 45) in nvml.calls


def test_reissues_speed_periodically_at_a_steady_temperature(mod):
    nvml = FakeNvml(mod["NvmlError"], temp=40)
    daemon, clock, logs = _make_daemon(mod, lambda: nvml, verify=60.0)

    daemon.step()
    logs_before = len(logs)
    nvml.calls.clear()

    # Steady temperature, manual policy intact: periodic refresh re-issues speed quietly.
    clock.advance(60.0)
    daemon.step()

    assert ("set_fan_speed", 0, 45) in nvml.calls
    assert ("set_fan_speed", 1, 45) in nvml.calls
    assert len(logs) == logs_before


def test_logs_when_manual_target_drifted_during_verify(mod):
    nvml = FakeNvml(mod["NvmlError"], temp=40)
    daemon, clock, logs = _make_daemon(mod, lambda: nvml, verify=60.0)

    daemon.step()
    nvml.targets[0] = 60  # still manual, but target changed externally

    clock.advance(60.0)
    daemon.step()

    assert nvml.targets == [45, 45]
    assert any("drifted" in line for line in logs)


def test_hands_back_at_maxtemp_without_spam_and_reengages_when_cool(mod):
    nvml = FakeNvml(mod["NvmlError"], temp=40)
    daemon, clock, logs = _make_daemon(mod, lambda: nvml, maxtemp=88)

    daemon.step()
    assert nvml.policies == ["manual", "manual"]

    # Hit MAXTEMP: revert both fans and log once.
    nvml.temp = 88
    nvml.calls.clear()
    clock.advance(4.0)
    assert daemon.step() == 4.0
    assert nvml.policies == ["auto", "auto"]
    assert ("set_fan_auto", 0) in nvml.calls
    assert ("set_fan_auto", 1) in nvml.calls
    handback_lines = [line for line in logs if "handing back to automatic control" in line]
    assert len(handback_lines) == 1

    # Staying hot does not spam set_fan_auto or duplicate log lines.
    nvml.temp = 90
    nvml.calls.clear()
    clock.advance(4.0)
    assert daemon.step() == 4.0
    assert not any(c[0] == "set_fan_auto" for c in nvml.calls)
    assert len([line for line in logs if "handing back to automatic control" in line]) == 1

    # Cooling below MAXTEMP re-engages manual control on the curve.
    nvml.temp = 70
    clock.advance(4.0)
    daemon.step()
    assert nvml.policies == ["manual", "manual"]
    assert nvml.targets == [62, 62]
    assert any("temp 70C -> fan 62%" in line for line in logs)


def test_nvml_init_failure_logged_once_and_recovers(mod):
    err_cls = mod["NvmlError"]
    state = {"fail": True, "nvml": FakeNvml(err_cls, temp=38)}

    def open_nvml():
        if state["fail"]:
            raise err_cls("nvmlInit_v2: Driver/library version mismatch")
        return state["nvml"]

    daemon, clock, logs = _make_daemon(mod, open_nvml, error_backoff=15.0)

    # First failure logs clearly as a read/NVML failure and sleeps error_backoff.
    assert daemon.step() == 15.0
    assert len(logs) == 1
    assert "Driver/library version mismatch" in logs[0]
    assert "62085" not in logs[0]
    assert "temp " not in logs[0]

    # Repeated identical failure is deduplicated.
    clock.advance(15.0)
    assert daemon.step() == 15.0
    assert len(logs) == 1

    # Recovery logs recovery and applies the curve.
    state["fail"] = False
    clock.advance(15.0)
    assert daemon.step() == 4.0
    assert any("NVML recovered" in line for line in logs)
    assert state["nvml"].policies == ["manual", "manual"]
    assert state["nvml"].targets == [45, 45]


def test_temperature_read_failure_hands_back_and_reopens_nvml(mod):
    err_cls = mod["NvmlError"]
    first = FakeNvml(err_cls, temp=40)
    second = FakeNvml(err_cls, temp=50)
    instances = iter([first, second])

    daemon, clock, logs = _make_daemon(mod, lambda: next(instances), error_backoff=15.0)

    daemon.step()
    assert first.policies == ["manual", "manual"]

    first.fail_on["temperature"] = "nvmlDeviceGetTemperature: GPU is lost"
    clock.advance(4.0)
    assert daemon.step() == 15.0
    assert first.policies == ["auto", "auto"]
    assert first.closed is True
    assert any("temperature read failed" in line and "GPU is lost" in line for line in logs)

    # Next iteration opens a fresh NVML handle and recovers.
    clock.advance(15.0)
    assert daemon.step() == 4.0
    assert second.policies == ["manual", "manual"]
    assert second.targets == [45, 45]
    assert any("NVML recovered" in line for line in logs)


def test_fan_write_failure_falls_back_to_auto_on_every_fan(mod):
    err_cls = mod["NvmlError"]
    nvml = FakeNvml(err_cls, temp=40)
    nvml.fail_on[("set_fan_speed", 1)] = "nvmlDeviceSetFanSpeed_v2: Insufficient Permissions"
    nvml.fail_on[("set_fan_auto", 0)] = "nvmlDeviceSetDefaultFanSpeed_v2: Unknown Error"

    daemon, clock, logs = _make_daemon(mod, lambda: nvml, error_backoff=15.0)
    assert daemon.step() == 15.0

    # Fan 1 still gets reverted to auto even though fan 0's revert failed.
    assert ("set_fan_auto", 0) in nvml.calls
    assert ("set_fan_auto", 1) in nvml.calls
    assert nvml.closed is True
    assert any("fan control failed" in line for line in logs)

    # Repeated identical write failure does not log spurious recovery/failure spam.
    count_before = len(logs)
    clock.advance(15.0)
    assert daemon.step() == 15.0
    assert len(logs) == count_before


def test_zero_fan_gpu_is_handled_as_nvml_failure_and_closes(mod):
    nvml = FakeNvml(mod["NvmlError"], fans=0)
    daemon, _, logs = _make_daemon(mod, lambda: nvml, error_backoff=15.0)

    assert daemon.step() == 15.0
    assert nvml.closed is True
    assert any("reports no fans" in line for line in logs)


def test_daemon_shutdown_reverts_once_and_closes(mod):
    nvml = FakeNvml(mod["NvmlError"], temp=40)
    daemon, _, logs = _make_daemon(mod, lambda: nvml)

    daemon.step()
    nvml.calls.clear()
    daemon.shutdown()

    assert nvml.policies == ["auto", "auto"]
    assert ("set_fan_auto", 0) in nvml.calls
    assert ("set_fan_auto", 1) in nvml.calls
    assert nvml.closed is True
    assert sum("reverted to automatic fan control" in line for line in logs) == 1


def test_revert_mode_restores_all_fans(mod):
    nvml = FakeNvml(mod["NvmlError"])
    nvml.policies = ["manual", "manual"]
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod["main"](["--revert"], open_nvml=lambda: nvml, environ={})
    assert (rc, err.getvalue()) == (0, "")
    assert nvml.policies == ["auto", "auto"]
    assert nvml.closed is True
    assert "reverted to automatic fan control" in out.getvalue()


def test_revert_mode_logs_and_exits_0_when_nvml_unavailable(mod):
    def fail():
        raise mod["NvmlError"]("nvmlInit_v2: Driver/library version mismatch")

    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = mod["main"](["--revert"], open_nvml=fail, environ={})
    assert (rc, err.getvalue()) == (0, "")
    assert "could not revert" in out.getvalue()
    assert "Driver/library version mismatch" in out.getvalue()


def test_sigterm_wakes_immediately_and_reverts():
    """Run main() in a child Python process with a stub NVML and verify SIGTERM wakeup."""
    driver = f"""
import runpy, sys
mod = runpy.run_path({str(SCRIPT)!r})
class StubNvml:
    def __init__(self):
        self.policies = ["auto", "auto"]
        self.targets = [0, 0]
    def num_fans(self): return 2
    def temperature(self): return 40
    def fan_policy(self, f): return self.policies[f]
    def fan_target(self, f): return self.targets[f]
    def set_fan_speed(self, f, p): self.policies[f] = "manual"; self.targets[f] = p
    def set_fan_auto(self, f): self.policies[f] = "auto"
    def close(self): pass
sys.exit(mod["main"]([], open_nvml=StubNvml, environ={{"POLL": "30", "VERIFY": "60"}}))
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", driver],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        lines = []
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            line = proc.stdout.readline()
            assert line, f"process exited early with {proc.poll()}"
            lines.append(line)
            if "temp 40C -> fan 45%" in line:
                break
        else:
            pytest.fail(f"daemon never engaged; output: {''.join(lines)}")

        t0 = time.monotonic()
        proc.terminate()
        rest, _ = proc.communicate(timeout=5.0)
        elapsed = time.monotonic() - t0

        full = "".join(lines) + rest
        assert proc.returncode == 0
        assert elapsed < 3.0, f"SIGTERM took {elapsed:.2f}s instead of waking immediately"
        assert full.count("reverted to automatic fan control") == 1
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


# --- ctypes layer tests (mirroring gpu_ctl_test.py) -------------------------


class FakeFunction:
    def __init__(self, lib, name):
        self.lib, self.name = lib, name

    def __call__(self, *args):
        return self.lib.dispatch(self.name, args)


class FakeLib:
    DEVICE = 0xD0

    def __init__(self, fail=None, values=None):
        self.calls = []
        self.fail = fail
        self.values = values or {}
        self.functions = {}

    def __getattr__(self, name):
        if name.startswith("nvml"):
            return self.functions.setdefault(name, FakeFunction(self, name))
        raise AttributeError(name)

    def dispatch(self, name, args):
        if name == "nvmlErrorString":
            assert self.functions[name].restype is ctypes.c_char_p
            return b"Driver/library version mismatch"
        self.calls.append((name, tuple(describe(arg) for arg in args)))
        if name == self.fail:
            return 9
        if name == "nvmlDeviceGetHandleByIndex_v2":
            args[1]._obj.value = self.DEVICE
        elif name in self.values:
            args[-1]._obj.value = self.values[name]
        return 0


def describe(arg):
    if isinstance(arg, ctypes.c_uint):
        return "uint", arg.value
    if isinstance(arg, ctypes.c_void_p):
        return "ptr", arg.value
    return "ref", type(arg._obj).__name__


@pytest.fixture
def fake_lib(monkeypatch):
    def load(**kwargs):
        lib = FakeLib(**kwargs)

        def cdll(name):
            assert name == "libnvidia-ml.so.1"
            return lib

        monkeypatch.setattr(ctypes, "CDLL", cdll)
        return lib

    return load


DEVICE = ("ptr", FakeLib.DEVICE)
OPEN = [("nvmlInit_v2", ()), ("nvmlDeviceGetHandleByIndex_v2", (("uint", 0), ("ref", "c_void_p")))]


def test_nvml_opens_reads_writes_and_closes(mod, fake_lib):
    lib = fake_lib(values={
        "nvmlDeviceGetNumFans": 2,
        "nvmlDeviceGetTemperature": 42,
        "nvmlDeviceGetFanControlPolicy_v2": 1,
        "nvmlDeviceGetTargetFanSpeed": 45,
    })
    nvml = mod["Nvml"]()
    assert nvml.num_fans() == 2
    assert nvml.temperature() == 42
    assert nvml.fan_policy(0) == "manual"
    assert nvml.fan_target(0) == 45
    nvml.set_fan_speed(1, 60)
    nvml.set_fan_auto(0)
    nvml.close()
    assert lib.calls == [
        *OPEN,
        ("nvmlDeviceGetNumFans", (DEVICE, ("ref", "c_uint"))),
        ("nvmlDeviceGetTemperature", (DEVICE, ("uint", 0), ("ref", "c_uint"))),
        ("nvmlDeviceGetFanControlPolicy_v2", (DEVICE, ("uint", 0), ("ref", "c_uint"))),
        ("nvmlDeviceGetTargetFanSpeed", (DEVICE, ("uint", 0), ("ref", "c_uint"))),
        ("nvmlDeviceSetFanSpeed_v2", (DEVICE, ("uint", 1), ("uint", 60))),
        ("nvmlDeviceSetDefaultFanSpeed_v2", (DEVICE, ("uint", 0))),
        ("nvmlShutdown", ()),
    ]


def test_nvml_init_and_handle_failure_cleanup(mod, fake_lib):
    lib = fake_lib(fail="nvmlDeviceGetHandleByIndex_v2")
    with pytest.raises(mod["NvmlError"], match="^nvmlDeviceGetHandleByIndex_v2: Driver/library version mismatch$"):
        mod["Nvml"]()
    assert lib.calls == [*OPEN, ("nvmlShutdown", ())]

    lib2 = fake_lib(fail="nvmlInit_v2")
    with pytest.raises(mod["NvmlError"], match="^nvmlInit_v2: Driver/library version mismatch$"):
        mod["Nvml"]()
    assert lib2.calls == [("nvmlInit_v2", ())]


NVML = ctypes.util.find_library("nvidia-ml")


@pytest.mark.skipif(not NVML, reason="no NVML on this host")
def test_every_nvml_symbol_exists_on_host():
    lib = ctypes.CDLL("libnvidia-ml.so.1")
    source = SCRIPT.read_text()
    names = sorted(
        set(re.findall(r'"(nvml[A-Za-z_0-9]+)"', source)) | {"nvmlErrorString", "nvmlShutdown"}
    )
    assert len(names) >= 10
    assert [name for name in names if not hasattr(lib, name)] == []
