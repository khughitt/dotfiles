"""Tests for hosts/*/bin/atoms-recertify."""
import json
import os
import pathlib
import signal
import subprocess
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
RECERTIFY = next((ROOT / "hosts").glob("*/bin/atoms-recertify"))


class AtomsRecertifyTests(unittest.TestCase):
    """hosts/*/bin/atoms-recertify writes certification JSON to records/atoms/docs/certification
    and commits only volume.py on chore/recertify-<kernel> in the atoms repo."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = pathlib.Path(tmp.name).resolve()
        self.home = self.base / "home"
        self.xdg = self.base / "xdg"
        self.bin = self.base / "bin"
        for directory in (self.home, self.home / ".cache", self.xdg, self.bin):
            directory.mkdir(parents=True)
        self.gitconfig = self.home / ".gitconfig"
        self.gitconfig.write_text("[init]\n\tdefaultBranch = main\n", encoding="utf-8")
        self.env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.xdg),
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "GIT_CONFIG_GLOBAL": str(self.gitconfig),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test User",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test User",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        self.atoms_repo = self.home / "d" / "atoms"
        self.records_repo = self.home / "d" / "records"
        self.records_atoms = self.records_repo / "atoms"
        self.budget_log = self.base / "host-budget.jsonl"
        self.budget_state = self.base / "host-budget-held.txt"
        self.budget_active_pid = self.base / "host-budget-active.pid"
        self.systemctl_log = self.base / "systemctl.jsonl"
        self.uv_log = self.base / "uv.jsonl"
        self.notify_log = self.base / "notify.log"
        self._init_repo(self.atoms_repo)
        self._init_repo(self.records_repo)

        volume_py = self.atoms_repo / "python" / "src" / "atoms" / "fs" / "volume.py"
        volume_py.parent.mkdir(parents=True)
        volume_py.write_text(
            'kernel_identifier="7.2.2-arch1-1"\n'
            'certification_ref="docs/certification/2026-09-03-ext4-linux-7.2.2-arch1-1.json"\n',
            encoding="utf-8",
        )
        self._git(self.atoms_repo, "add", "python/src/atoms/fs/volume.py")
        self._git(self.atoms_repo, "commit", "-q", "-m", "initial atoms")

        (self.records_atoms / "docs" / "certification").mkdir(parents=True)
        (self.records_atoms / "docs" / "certification" / ".keep").write_text("", encoding="utf-8")
        (self.records_repo / "unrelated.txt").write_text("before\n", encoding="utf-8")
        self._git(self.records_repo, "add", ".")
        self._git(self.records_repo, "commit", "-q", "-m", "initial records")

        self.env.update(
            {
                "FAKE_BUDGET_LOG": str(self.budget_log),
                "FAKE_BUDGET_STATE": str(self.budget_state),
                "FAKE_BUDGET_ACTIVE_PID": str(self.budget_active_pid),
                "FAKE_BUDGET_OPS_WORKERS": "6",
                "FAKE_SYSTEMCTL_LOG": str(self.systemctl_log),
                "FAKE_UV_LOG": str(self.uv_log),
                "FAKE_NOTIFY_LOG": str(self.notify_log),
            }
        )

        self._write_stub("uname", '#!/bin/sh\necho "7.3.0-arch1-1"\n')
        self._write_stub(
            "file",
            '#!/bin/sh\necho "Linux kernel x86 boot executable bzImage, version 7.3.0-arch1-1 (linux@archlinux)"\n',
        )
        self._write_stub("pgrep", "#!/bin/sh\nexit 1\n")
        self._write_stub(
            "notify-send",
            '#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$FAKE_NOTIFY_LOG"\nexit 0\n',
        )
        self._write_stub(
            "host-budget",
            """#!/usr/bin/env python3
import json
import os
import pathlib
import subprocess
import sys

args = sys.argv[1:]
log_path = pathlib.Path(os.environ["FAKE_BUDGET_LOG"])
state_path = pathlib.Path(os.environ["FAKE_BUDGET_STATE"])
with log_path.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

if not args:
    sys.exit(2)

cmd = args[0]
if cmd == "lease":
    rc = int(os.environ.get("FAKE_BUDGET_LEASE_RC", "0"))
    if rc != 0:
        msg = os.environ.get("FAKE_BUDGET_LEASE_STDERR", "")
        if msg:
            sys.stderr.write(msg + "\\n")
        sys.exit(rc)
    state_path.write_text(args[1], encoding="utf-8")
    sys.exit(0)

if cmd == "run":
    if "--" not in args or "--job" not in args:
        sys.stderr.write("host-budget: expected --job ID -- CMD\\n")
        sys.exit(2)
    job_id = args[args.index("--job") + 1]
    if not state_path.is_file() or state_path.read_text(encoding="utf-8") != job_id:
        sys.stderr.write(f"host-budget: no ready lease for {job_id}\\n")
        sys.exit(1)
    sep = args.index("--")
    child_cmd = args[sep + 1:]
    child_env = {
        k: os.environ[k]
        for k in (
            "HOME",
            "XDG_CONFIG_HOME",
            "PATH",
            "FAKE_UV_LOG",
            "FAKE_CERTIFY_FAIL",
            "FAKE_CERTIFY_SLEEP_READY",
            "FAKE_CERTIFY_TERM_DELAY",
            "FAKE_CHECK_MISSING",
            "FAKE_NOTIFY_LOG",
        )
        if k in os.environ
    }
    workers = os.environ.get("FAKE_BUDGET_OPS_WORKERS", "6")
    if workers != "__UNSET__":
        child_env["OPS_WORKERS"] = workers
    active_pid_path = pathlib.Path(os.environ["FAKE_BUDGET_ACTIVE_PID"])
    if os.environ.get("FAKE_BUDGET_NEW_SESSION") == "1":
        # Mimic systemd-run --scope placing the job in a separate session/cgroup.
        proc = subprocess.Popen(child_cmd, env=child_env, start_new_session=True)
        active_pid_path.write_text(str(proc.pid), encoding="utf-8")
        try:
            rc = proc.wait()
        finally:
            active_pid_path.unlink(missing_ok=True)
        sys.exit(rc)
    os.execvpe(child_cmd[0], child_cmd, child_env)

if cmd == "release":
    job_id = args[1] if len(args) > 1 else ""
    if not state_path.is_file() or state_path.read_text(encoding="utf-8") != job_id:
        sys.stderr.write(f"host-budget: {job_id} has no lease\\n")
        sys.exit(2)
    active_pid_path = pathlib.Path(os.environ["FAKE_BUDGET_ACTIVE_PID"])
    if active_pid_path.is_file():
        pid = int(active_pid_path.read_text(encoding="utf-8").strip())
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            pass
        else:
            sys.stderr.write(f"host-budget: {job_id} is in use: stop the job first\\n")
            sys.exit(1)
    state_path.unlink()
    sys.exit(0)

sys.exit(2)
""",
        )
        self._write_tasks_stub({"project": {"records": str(self.records_atoms)}})
        self._write_stub(
            "uv",
            """#!/usr/bin/env python3
import json
import os
import pathlib
import sys

args = sys.argv[1:]
with pathlib.Path(os.environ["FAKE_UV_LOG"]).open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

if args[:4] == ["run", "python", "-m", "tools.certify"]:
    sub = args[4]
    if sub == "build-replay":
        sys.exit(0)
    if sub == "check":
        if os.environ.get("FAKE_CHECK_MISSING") == "1":
            print("MISSING: qemu-system-x86_64")
        sys.exit(0)
    if sub == "run":
        ready_file = os.environ.get("FAKE_CERTIFY_SLEEP_READY", "")
        if ready_file:
            import signal, time
            pathlib.Path(ready_file).write_text(str(os.getpid()), encoding="utf-8")
            def finish(*_):
                time.sleep(float(os.environ.get("FAKE_CERTIFY_TERM_DELAY", "0")))
                sys.exit(143)
            signal.signal(signal.SIGTERM, finish)
            time.sleep(60)
            sys.exit(0)
        if os.environ.get("FAKE_CERTIFY_FAIL") == "1":
            sys.stderr.write("simulated certify run failure\\n")
            sys.exit(1)
        idx = args.index("--record")
        rec_dir = pathlib.Path(args[idx + 1])
        (rec_dir / "2026-11-05-ext4-linux-7.3.0-arch1-1.json").write_text('{"ok":true}\\n', encoding="utf-8")
        sys.exit(0)
if args[:2] == ["run", "pytest"]:
    cert_dir = os.environ.get("ATOMS_CERTIFICATION_DIR", "")
    if not cert_dir or not (pathlib.Path(cert_dir) / "2026-11-05-ext4-linux-7.3.0-arch1-1.json").is_file():
        sys.stderr.write(f"missing ATOMS_CERTIFICATION_DIR record: {cert_dir!r}\\n")
        sys.exit(1)
    sys.exit(0)
sys.exit(2)
""",
        )

    def _read_jsonl(self, path):
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def _git(self, repo, *args):
        proc = subprocess.run(
            ["git", "-C", str(repo), *args],
            env=self.env,
            capture_output=True,
            text=True,
            check=True,
        )
        return proc.stdout.strip()

    def _init_repo(self, repo):
        repo.mkdir(parents=True)
        self._git(repo, "init", "-q")
        top = pathlib.Path(self._git(repo, "rev-parse", "--show-toplevel")).resolve()
        git_dir = pathlib.Path(self._git(repo, "rev-parse", "--absolute-git-dir")).resolve()
        self.assertEqual(top, repo.resolve())
        self.assertTrue(git_dir.is_relative_to(repo.resolve()))

    def _write_stub(self, name, content):
        path = self.bin / name
        path.write_text(content, encoding="utf-8")
        path.chmod(0o755)

    def _write_tasks_stub(self, payload):
        text = json.dumps(payload)
        self._write_stub(
            "tasks",
            f"#!/bin/sh\nif [ \"$1\" = \"where\" ]; then\n  printf '%s\\n' '{text}'\n  exit 0\nfi\nexit 1\n",
        )

    def test_recertify_writes_record_to_records_repo_and_commits_only_volume_py_in_atoms(self):
        # Stage an unrelated change in the records repository to verify --only leaves it staged
        (self.records_repo / "unrelated.txt").write_text("staged-edit\n", encoding="utf-8")
        self._git(self.records_repo, "add", "unrelated.txt")

        proc = subprocess.run(
            ["bash", str(RECERTIFY)],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

        atoms_files = self._git(
            self.atoms_repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "chore/recertify-7.3.0-arch1-1"
        ).splitlines()
        self.assertEqual(atoms_files, ["python/src/atoms/fs/volume.py"])
        volume_text = self._git(self.atoms_repo, "show", "chore/recertify-7.3.0-arch1-1:python/src/atoms/fs/volume.py")
        self.assertIn('kernel_identifier="7.3.0-arch1-1"', volume_text)
        self.assertIn('certification_ref="docs/certification/2026-11-05-ext4-linux-7.3.0-arch1-1.json"', volume_text)

        records_files = self._git(
            self.records_repo, "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"
        ).splitlines()
        self.assertEqual(records_files, ["atoms/docs/certification/2026-11-05-ext4-linux-7.3.0-arch1-1.json"])
        staged = self._git(self.records_repo, "diff", "--cached", "--name-only").splitlines()
        self.assertEqual(staged, ["unrelated.txt"])

        budget_calls = self._read_jsonl(self.budget_log)
        self.assertEqual(len(budget_calls), 3, budget_calls)
        self.assertEqual(budget_calls[0], ["lease", "atoms-recertify", "--cpus", "8", "--memory", "20G"])
        self.assertEqual(budget_calls[1][:4], ["run", "--job", "atoms-recertify", "--"])
        self.assertEqual(budget_calls[2], ["release", "atoms-recertify"])
        self.assertFalse(self.budget_state.exists(), "lease was left held after completion")

        uv_calls = self._read_jsonl(self.uv_log)
        certify_runs = [c for c in uv_calls if c[:5] == ["run", "python", "-m", "tools.certify", "run"]]
        self.assertEqual(len(certify_runs), 1, uv_calls)
        self.assertIn("--jobs", certify_runs[0])
        self.assertEqual(certify_runs[0][certify_runs[0].index("--jobs") + 1], "6")

    def test_recertify_exits_zero_quietly_on_lease_contended_75(self):
        env = dict(self.env)
        env["FAKE_BUDGET_LEASE_RC"] = "75"
        env["FAKE_BUDGET_LEASE_STDERR"] = "host-budget: not now: contended"

        proc = subprocess.run(
            ["bash", str(RECERTIFY)],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("75", proc.stdout + proc.stderr)
        self.assertEqual(
            self._read_jsonl(self.budget_log),
            [["lease", "atoms-recertify", "--cpus", "8", "--memory", "20G"]],
        )
        self.assertFalse(self.budget_state.exists())
        self.assertEqual(self._read_jsonl(self.uv_log), [])
        self.assertFalse((self.home / ".cache" / "atoms-recert").exists())
        self.assertFalse(self.notify_log.exists(), "exit 75 must not spam desktop notifications")

    def test_recertify_fails_loudly_on_non_75_lease_error(self):
        for code, msg in ((1, "host-budget: governor not enforcing"), (2, "host-budget: damaged lease")):
            with self.subTest(code=code):
                for path in (self.budget_log, self.budget_state, self.uv_log, self.notify_log):
                    path.unlink(missing_ok=True)
                env = dict(self.env)
                env["FAKE_BUDGET_LEASE_RC"] = str(code)
                env["FAKE_BUDGET_LEASE_STDERR"] = msg

                proc = subprocess.run(
                    ["bash", str(RECERTIFY)],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
                self.assertIn(msg, proc.stdout + proc.stderr)
                self.assertEqual(
                    self._read_jsonl(self.budget_log),
                    [["lease", "atoms-recertify", "--cpus", "8", "--memory", "20G"]],
                )
                self.assertFalse(self.budget_state.exists())
                self.assertEqual(self._read_jsonl(self.uv_log), [])
                self.assertTrue(self.notify_log.is_file() and self.notify_log.read_text(encoding="utf-8").strip())

    def test_recertify_releases_lease_when_preflight_or_sweep_fails(self):
        for flag, expect_run in (("FAKE_CHECK_MISSING", False), ("FAKE_CERTIFY_FAIL", True)):
            with self.subTest(flag=flag):
                for path in (self.budget_log, self.budget_state, self.uv_log, self.notify_log):
                    path.unlink(missing_ok=True)
                env = dict(self.env)
                env[flag] = "1"

                proc = subprocess.run(
                    ["bash", str(RECERTIFY)],
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                budget_calls = self._read_jsonl(self.budget_log)
                self.assertEqual(budget_calls[0], ["lease", "atoms-recertify", "--cpus", "8", "--memory", "20G"])
                if expect_run:
                    self.assertEqual(len(budget_calls), 3, budget_calls)
                    self.assertEqual(budget_calls[1][:4], ["run", "--job", "atoms-recertify", "--"])
                else:
                    self.assertEqual(len(budget_calls), 2, budget_calls)
                self.assertEqual(budget_calls[-1], ["release", "atoms-recertify"])
                self.assertFalse(self.budget_state.exists(), "lease leaked after failure")

    def test_recertify_fails_when_ops_workers_unset_and_releases_lease(self):
        env = dict(self.env)
        env["FAKE_BUDGET_OPS_WORKERS"] = "__UNSET__"

        proc = subprocess.run(
            ["bash", str(RECERTIFY)],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("OPS_WORKERS", proc.stdout + proc.stderr)
        budget_calls = self._read_jsonl(self.budget_log)
        self.assertEqual(budget_calls[-1], ["release", "atoms-recertify"])
        self.assertFalse(self.budget_state.exists())
        uv_calls = self._read_jsonl(self.uv_log)
        self.assertEqual([c for c in uv_calls if c[:5] == ["run", "python", "-m", "tools.certify", "run"]], [])

    def test_recertify_handles_spaces_in_records_dir(self):
        spaced_records = self.records_repo / "atoms dir"
        (spaced_records / "docs" / "certification").mkdir(parents=True)
        (spaced_records / "docs" / "certification" / ".keep").write_text("", encoding="utf-8")
        self._git(self.records_repo, "add", ".")
        self._git(self.records_repo, "commit", "-q", "-m", "spaced records dir")
        self._write_tasks_stub({"project": {"records": str(spaced_records)}})

        proc = subprocess.run(
            ["bash", str(RECERTIFY)],
            env=self.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        budget_calls = self._read_jsonl(self.budget_log)
        self.assertEqual(len(budget_calls), 3, budget_calls)
        self.assertEqual(budget_calls[2], ["release", "atoms-recertify"])
        uv_calls = self._read_jsonl(self.uv_log)
        certify_runs = [c for c in uv_calls if c[:5] == ["run", "python", "-m", "tools.certify", "run"]]
        self.assertEqual(len(certify_runs), 1, uv_calls)
        self.assertEqual(certify_runs[0][certify_runs[0].index("--jobs") + 1], "6")
        self.assertEqual(
            certify_runs[0][certify_runs[0].index("--record") + 1],
            str(spaced_records / "docs" / "certification"),
        )

    def test_recertify_sigterm_stops_scope_and_releases_lease(self):
        ready_file = self.base / "certify-ready.pid"
        runtime_dir = self.base / "runtime"
        runtime_dir.mkdir()
        self._write_stub(
            "systemctl",
            """#!/usr/bin/env python3
import json
import os
import pathlib
import signal
import sys
import time

args = sys.argv[1:]
with pathlib.Path(os.environ["FAKE_SYSTEMCTL_LOG"]).open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

if args == ["--user", "stop", "job-atoms-recertify.scope"]:
    pid_file = pathlib.Path(os.environ["FAKE_BUDGET_ACTIVE_PID"])
    if pid_file.is_file():
        pid = int(pid_file.read_text(encoding="utf-8").strip())
        try:
            os.killpg(pid, signal.SIGTERM)
            # Like the real stop, return only once the job is gone.
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                os.kill(pid, 0)
                time.sleep(0.02)
        except ProcessLookupError:
            sys.exit(0)
        sys.stderr.write(f"fake systemctl: {pid} is still running\\n")
        sys.exit(1)
    sys.exit(0)
sys.exit(1)
""",
        )

        env = dict(self.env)
        env["XDG_RUNTIME_DIR"] = str(runtime_dir)
        env["FAKE_BUDGET_NEW_SESSION"] = "1"
        env["FAKE_CERTIFY_SLEEP_READY"] = str(ready_file)
        # A child slow to stop: the lease can be released only because the stop waits for it.
        env["FAKE_CERTIFY_TERM_DELAY"] = "0.5"

        proc = subprocess.Popen(
            ["bash", str(RECERTIFY)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 10.0
            while not ready_file.is_file() and time.monotonic() < deadline:
                if proc.poll() is not None:
                    out, err = proc.communicate()
                    self.fail(f"atoms-recertify exited early ({proc.returncode}): {out}{err}")
                time.sleep(0.05)
            self.assertTrue(ready_file.is_file(), "certify child did not start in time")
            child_pid = int(ready_file.read_text(encoding="utf-8").strip())

            proc.send_signal(signal.SIGTERM)
            try:
                out, err = proc.communicate(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    os.killpg(child_pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                out, err = proc.communicate()
                self.fail(f"atoms-recertify hung after SIGTERM instead of stopping scope: {out}{err}")

            self.assertEqual(proc.returncode, 143, out + err)
            with self.assertRaises(ProcessLookupError):
                os.kill(child_pid, 0)
            self.assertEqual(
                self._read_jsonl(self.systemctl_log),
                [["--user", "stop", "job-atoms-recertify.scope"]],
            )
            budget_calls = self._read_jsonl(self.budget_log)
            self.assertEqual(budget_calls[-1], ["release", "atoms-recertify"])
            self.assertFalse(self.budget_state.exists(), "lease leaked after SIGTERM")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if ready_file.is_file():
                try:
                    os.killpg(int(ready_file.read_text(encoding="utf-8").strip()), signal.SIGKILL)
                except (ProcessLookupError, ValueError):
                    pass

    def test_recertify_sigterm_non_systemd_fallback_releases_lease(self):
        ready_file = self.base / "certify-fallback-ready.pid"
        env = dict(self.env)
        env["FAKE_CERTIFY_SLEEP_READY"] = str(ready_file)

        proc = subprocess.Popen(
            ["bash", str(RECERTIFY)],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            deadline = time.monotonic() + 10.0
            while not ready_file.is_file() and time.monotonic() < deadline:
                if proc.poll() is not None:
                    out, err = proc.communicate()
                    self.fail(f"atoms-recertify exited early ({proc.returncode}): {out}{err}")
                time.sleep(0.05)
            self.assertTrue(ready_file.is_file(), "certify child did not start in time")
            child_pid = int(ready_file.read_text(encoding="utf-8").strip())

            proc.send_signal(signal.SIGTERM)
            try:
                out, err = proc.communicate(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    os.kill(child_pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                out, err = proc.communicate()
                self.fail(f"atoms-recertify hung after SIGTERM without systemd: {out}{err}")

            self.assertEqual(proc.returncode, 143, out + err)
            with self.assertRaises(ProcessLookupError):
                os.kill(child_pid, 0)
            self.assertEqual(self._read_jsonl(self.systemctl_log), [])
            budget_calls = self._read_jsonl(self.budget_log)
            self.assertEqual(budget_calls[-1], ["release", "atoms-recertify"])
            self.assertFalse(self.budget_state.exists(), "lease leaked after non-systemd SIGTERM")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            if ready_file.is_file():
                try:
                    os.kill(int(ready_file.read_text(encoding="utf-8").strip()), signal.SIGKILL)
                except (ProcessLookupError, ValueError):
                    pass

    def _commit_volume_py(self, *entries):
        """Commit a volume.py laid out like the one in atoms, one allowlist entry per pair."""
        volume_py = self.atoms_repo / "python" / "src" / "atoms" / "fs" / "volume.py"
        volume_py.write_text(
            "".join(
                "AllowlistEntry(\n"
                f'    kernel_identifier="{kernel}",\n'
                "    certification_ref=(\n"
                f'        "docs/certification/{record}"\n'
                "    ),\n"
                ")\n"
                for kernel, record in entries
            ),
            encoding="utf-8",
        )
        self._git(self.atoms_repo, "add", "python/src/atoms/fs/volume.py")
        self._git(self.atoms_repo, "commit", "-q", "-m", "allowlist entries")

    def _run_recertify(self):
        return subprocess.run(["bash", str(RECERTIFY)], env=self.env, capture_output=True, text=True)

    def test_recertify_refuses_an_allowlist_with_several_entries_before_the_sweep(self):
        self._commit_volume_py(
            ("7.2.2-arch1-1", "2026-09-03-ext4-linux-7.2.2-arch1-1.json"),
            ("7.2.2-arch1-1", "2026-11-29-ext4-linux-7.2.2-arch1-1.json"),
        )
        proc = self._run_recertify()
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        self.assertIn("2 allowlist entries", proc.stdout + proc.stderr)
        self.assertEqual(self._read_jsonl(self.budget_log), [], "refusal must precede the lease")
        self.assertEqual(self._read_jsonl(self.uv_log), [], "refusal must precede the sweep")
        self.assertFalse((self.home / ".cache" / "atoms-recert").exists())
        self.assertIn("2 allowlist entries", self.notify_log.read_text(encoding="utf-8"))

    def test_recertify_refuses_when_entries_and_records_do_not_pair_one_to_one(self):
        entry = 'kernel_identifier="7.2.2-arch1-1"\n'
        record = 'certification_ref="docs/certification/2026-09-03-ext4-linux-7.2.2-arch1-1.json"\n'
        volume_py = self.atoms_repo / "python" / "src" / "atoms" / "fs" / "volume.py"
        for entries, records in ((2, 1), (1, 2), (1, 0)):
            with self.subTest(entries=entries, records=records):
                volume_py.write_text(entry * entries + record * records, encoding="utf-8")
                self._git(self.atoms_repo, "commit", "-qam", f"{entries} entries, {records} records")
                proc = self._run_recertify()
                self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
                self.assertIn(f"{entries} allowlist entries and {records} certification records", proc.stdout)
                self.assertEqual(self._read_jsonl(self.budget_log), [])

    def test_recertify_stays_quiet_when_every_entry_is_certified_for_the_running_kernel(self):
        self._commit_volume_py(
            ("7.3.0-arch1-1", "2026-11-05-ext4-linux-7.3.0-arch1-1.json"),
            ("7.3.0-arch1-1", "2026-11-29-ext4-linux-7.3.0-arch1-1.json"),
        )
        proc = self._run_recertify()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("nothing to do", proc.stdout)
        self.assertFalse(self.notify_log.exists())

    def test_recertify_updates_a_single_entry_whose_record_is_on_its_own_line(self):
        self._commit_volume_py(("7.2.2-arch1-1", "2026-09-03-ext4-linux-7.2.2-arch1-1.json"))
        proc = self._run_recertify()
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        volume_text = self._git(
            self.atoms_repo, "show", "chore/recertify-7.3.0-arch1-1:python/src/atoms/fs/volume.py"
        )
        self.assertIn('kernel_identifier="7.3.0-arch1-1"', volume_text)
        self.assertIn('"docs/certification/2026-11-05-ext4-linux-7.3.0-arch1-1.json"', volume_text)
        self.assertNotIn("7.2.2", volume_text)

    def test_recertify_rejects_missing_or_null_records_dir(self):
        for payload in (
            {},
            {"project": {"records": None}},
            {"project": {"records": str(self.base / "missing-dir")}},
        ):
            with self.subTest(payload=payload):
                self._write_tasks_stub(payload)
                proc = subprocess.run(
                    ["bash", str(RECERTIFY)],
                    env=self.env,
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("could not resolve certification records directory", proc.stdout + proc.stderr)
                self.assertFalse((self.home / ".cache" / "atoms-recert").exists())
