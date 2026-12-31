"""GitHub's published SSH host keys reach known_hosts without touching anything else in it."""
import base64
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'ssh/github-known-hosts'
# https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints
PUBLISHED = {
    'ssh-ed25519': 'SHA256:+DiY3wvvV6TuJJhbpZisF/zLDA0zPMSvHdkr4UvCOqU',
    'ecdsa-sha2-nistp256': 'SHA256:p2QAMXNIC1TJYWeIOttrVc98/R1BUFWu3/LiyKgUfQM',
    'ssh-rsa': 'SHA256:uNiVztksCsDhcc0u9e8BujQXVUpKZIDTMczCvj3tD2s',
}


def fingerprint(blob):
    return 'SHA256:' + base64.b64encode(hashlib.sha256(base64.b64decode(blob)).digest()).decode().rstrip('=')


def make_key(byte):
    """A well-formed Ed25519 public key GitHub never published."""
    blob = b'\0\0\0\x0bssh-ed25519\0\0\0\x20' + bytes([byte]) * 32
    return 'ssh-ed25519 ' + base64.b64encode(blob).decode()


OTHER = make_key(7)
OTHER_FINGERPRINT = fingerprint(OTHER.split()[1])


def tracked():
    return [line for line in CATALOG.read_text().splitlines() if line and not line.startswith('#')]


@pytest.fixture
def host(tmp_path):
    home = tmp_path / 'home'
    home.mkdir()

    class Host:
        ssh = home / '.ssh'
        known_hosts = home / '.ssh/known_hosts'
        env = {'PATH': os.defpath, 'HOME': str(home), 'LANG': 'C.UTF-8'}

        def run(self, mode, **env):
            return subprocess.run([sys.executable, str(ROOT / 'lib/github-known-hosts.py'), mode, str(home), str(ROOT)],
                                  env=self.env | env, capture_output=True, text=True, timeout=10)

        def seed(self, text, mode=0o600):
            self.ssh.mkdir(mode=0o700, exist_ok=True)
            self.known_hosts.write_text(text)
            self.known_hosts.chmod(mode)

        def hash_entries(self):
            subprocess.run(['ssh-keygen', '-H', '-f', str(self.known_hosts)], env=self.env, check=True,
                           capture_output=True, timeout=10)
            Path(f'{self.known_hosts}.old').unlink()

        def fingerprints(self):
            found = subprocess.run(['ssh-keygen', '-l', '-F', 'github.com', '-f', str(self.known_hosts)],
                                   env=self.env, capture_output=True, text=True, timeout=10)
            return sorted(line.split()[2] for line in found.stdout.splitlines() if not line.startswith('#'))

        def snapshot(self):
            return {str(p.relative_to(home)): (p.lstat().st_mode, p.lstat().st_mtime_ns,
                                               p.read_bytes() if p.is_file() else None)
                    for p in sorted(home.rglob('*'))}

    return Host()


def test_tracked_keys_are_the_published_ones():
    entries = [line.split() for line in tracked()]
    assert all(len(entry) == 3 and entry[0] == 'github.com' for entry in entries)
    assert {kind: fingerprint(blob) for _, kind, blob in entries} == PUBLISHED
    assert len(entries) == len(PUBLISHED)


def test_write_creates_a_private_file_and_a_repeat_changes_nothing(host):
    assert host.run('check').returncode == 1
    result = host.run('write')
    assert result.returncode == 0, result.stderr
    assert stat.S_IMODE(host.ssh.stat().st_mode) == 0o700
    assert stat.S_IMODE(host.known_hosts.stat().st_mode) == 0o600
    assert host.fingerprints() == sorted(PUBLISHED.values())
    assert result.stdout.count('added to') == 3 and 'already has' not in result.stdout
    before = host.snapshot()
    for mode in ('write', 'plan', 'check'):
        result = host.run(mode)
        assert result.returncode == 0
        assert 'already has' in result.stdout and 'SHA256:' not in result.stdout
    assert host.snapshot() == before


@pytest.mark.parametrize('ending', ['\n', ''])
def test_write_appends_only_the_missing_keys(host, ending):
    before = f'# mine\n\nexample.org {OTHER}\nnot a known_hosts line\ngithub.com {tracked()[0].split(" ", 1)[1]} note{ending}'
    host.seed(before, mode=0o644)
    result = host.run('write')
    assert result.returncode == 0, result.stderr
    after = host.known_hosts.read_text()
    assert after == before + ('' if ending else '\n') + ''.join(f'{line}\n' for line in tracked()[1:])
    assert stat.S_IMODE(host.known_hosts.stat().st_mode) == 0o644
    assert host.run('check').returncode == 0


@pytest.mark.parametrize('present', [1, 3])
def test_hashed_entries_count_as_present(host, present):
    host.seed(''.join(f'{line}\n' for line in tracked()[:present]) + f'example.org {OTHER}\n')
    host.hash_entries()
    before = host.known_hosts.read_text()
    assert before.count('|1|') == present + 1
    assert host.run('write').returncode == 0
    assert host.known_hosts.read_text() == before + ''.join(f'{line}\n' for line in tracked()[present:])
    assert host.fingerprints() == sorted(PUBLISHED.values())


@pytest.mark.parametrize('hosts', ['github.com', 'github.com,192.0.2.1', 'github.*', 'hashed'])
@pytest.mark.parametrize('others', [0, 3])
def test_an_unlisted_key_stops_every_mode_and_is_named(host, hosts, others):
    host.seed('# mine\n' + ''.join(f'{line}\n' for line in tracked()[:others])
              + f'{"github.com" if hosts == "hashed" else hosts} {OTHER}\n')
    if hosts == 'hashed':
        host.hash_entries()
    before = host.snapshot()
    for mode in ('write', 'plan', 'check'):
        result = host.run(mode)
        assert result.returncode == 1
        assert f'line {others + 2}' in result.stderr
        assert OTHER_FINGERPRINT in result.stderr
    assert host.snapshot() == before


def test_a_revoked_tracked_key_stops_and_other_markers_do_not(host):
    kind, blob = tracked()[1].split()[1:]
    host.seed(f'@revoked github.com {OTHER}\n@cert-authority *.com {OTHER}\n')
    assert host.run('write').returncode == 0
    assert host.run('check').returncode == 0
    with host.known_hosts.open('a') as stream:
        stream.write(f'@revoked * {kind} {blob}\n')
    before = host.snapshot()
    for mode in ('write', 'check'):
        result = host.run(mode)
        assert result.returncode == 1
        assert 'line 6' in result.stderr and 'revoked' in result.stderr and PUBLISHED[kind] in result.stderr
    assert host.snapshot() == before


def test_a_malformed_github_entry_stops_with_its_line(host):
    host.seed('github.com ssh-ed25519 not-a-key\n')
    result = host.run('write')
    assert result.returncode == 1
    assert 'line 1' in result.stderr and 'Traceback' not in result.stderr
    assert host.known_hosts.read_text() == 'github.com ssh-ed25519 not-a-key\n'


@pytest.mark.parametrize('separator', ['\r', '\x0b', '\x0c', '\x1c', '\x85', '\u2028'])
def test_a_line_break_character_in_a_comment_does_not_split_the_entry(host, separator):
    host.ssh.mkdir(mode=0o700)
    before = f'{tracked()[0]} a{separator}b\n'.encode()
    host.known_hosts.write_bytes(before)
    result = host.run('write')
    assert result.returncode == 0, result.stderr
    assert host.known_hosts.read_bytes() == before + ''.join(f'{line}\n' for line in tracked()[1:]).encode()
    host.known_hosts.write_bytes(before + f'github.com {OTHER} a{separator}b\n'.encode())
    result = host.run('check')
    assert result.returncode == 1 and 'line 2 ' in result.stderr and OTHER_FINGERPRINT in result.stderr


def test_plan_names_the_missing_keys_and_writes_nothing(host):
    before = host.snapshot()
    result = host.run('plan')
    assert result.returncode == 0
    assert all(value in result.stdout for value in PUBLISHED.values())
    assert host.snapshot() == before


def test_check_names_only_the_missing_keys(host):
    host.seed(f'{tracked()[0]}\n')
    result = host.run('check')
    assert result.returncode == 1
    kinds = [line.split()[1] for line in tracked()]
    assert PUBLISHED[kinds[0]] not in result.stderr
    assert PUBLISHED[kinds[1]] in result.stderr and PUBLISHED[kinds[2]] in result.stderr


@pytest.mark.parametrize('target', ['symlink', 'dangling', 'directory'])
def test_only_a_regular_file_is_accepted(host, target, tmp_path):
    host.ssh.mkdir(mode=0o700)
    elsewhere = tmp_path / 'elsewhere'
    if target == 'directory':
        host.known_hosts.mkdir()
    else:
        if target == 'symlink':
            elsewhere.write_text('')
        host.known_hosts.symlink_to(elsewhere)
    for mode in ('write', 'check'):
        result = host.run(mode)
        assert result.returncode == 1
        assert 'regular file' in result.stderr
    assert not elsewhere.exists() or elsewhere.read_text() == ''


def test_a_failed_lookup_is_an_error_and_never_an_empty_file(host, tmp_path):
    host.seed('')
    broken = tmp_path / 'broken'
    broken.mkdir()
    (broken / 'ssh-keygen').write_text('#!/bin/sh\necho "lookup broke" >&2\nexit 255\n')
    (broken / 'ssh-keygen').chmod(0o755)
    (tmp_path / 'empty').mkdir()
    for path, reason in ((broken, 'lookup broke'), (tmp_path / 'empty', 'ssh-keygen')):
        result = host.run('write', PATH=str(path))
        assert result.returncode == 1
        assert reason in result.stderr and 'Traceback' not in result.stderr
    assert host.known_hosts.read_text() == ''


def test_usage_errors_do_nothing(host):
    assert host.run('remove').returncode != 0
    assert host.snapshot() == {}
