#!/usr/bin/env python3
"""Add GitHub's published SSH host keys to known_hosts, or check that they are there.

Append only: no line already in the file is changed or removed. A github.com key that
is not one of the tracked ones, or a revoked tracked key, stops every mode with nothing
written, because only the user can say which side is wrong.
"""
import base64
import binascii
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from typing import NamedTuple

FOUND = re.compile(r'# Host github\.com found: line (\d+)(?: (CA|REVOKED))?\s*')


class Key(NamedTuple):
    kind: str
    blob: str

    def __str__(self):
        try:
            digest = hashlib.sha256(base64.b64decode(self.blob, validate=True)).digest()
        except (binascii.Error, ValueError):
            return f'{self.kind} (unreadable key)'
        return f'{self.kind} SHA256:{base64.b64encode(digest).decode().rstrip("=")}'


def tracked_keys(source: Path) -> list[Key]:
    entries = [line.split() for line in (source / 'ssh/github-known-hosts').read_text().splitlines()
               if line and not line.startswith('#')]
    if not entries or any(len(entry) != 3 or entry[0] != 'github.com' for entry in entries):
        raise ValueError('ssh/github-known-hosts must hold only "github.com <type> <key>" lines')
    return [Key(kind, blob) for _, kind, blob in entries]


def github_entries(known_hosts: Path) -> list[tuple[int, str | None, Key]]:
    """Every entry OpenSSH matches to github.com, hashed and wildcard ones included."""
    try:
        if not stat.S_ISREG(known_hosts.lstat().st_mode):
            raise ValueError(f'{known_hosts} must be a regular file')
    except FileNotFoundError:
        return []
    # An explicit path: OpenSSH takes ~ from the password database, not from HOME.
    result = subprocess.run(['ssh-keygen', '-F', 'github.com', '-f', str(known_hosts)],
                            capture_output=True)
    if result.returncode not in (0, 1):  # 1 is "no match"
        raise ValueError(f'ssh-keygen could not read {known_hosts}: {result.stderr.decode(errors="replace").strip()}')
    entries = []
    # Only a newline ends a line: a comment may hold a character splitlines would split at.
    lines = iter(result.stdout.decode(errors='replace').removesuffix('\n').split('\n') if result.stdout else [])
    for header in lines:
        found = FOUND.fullmatch(header)
        if found is None:
            raise ValueError(f'unexpected ssh-keygen output: {header!r}')
        fields = next(lines).split()
        if found[2]:
            fields = fields[1:]
        _, kind, blob, *_ = [*fields, '', '']
        entries.append((int(found[1]), found[2], Key(kind, blob)))
    return entries


def missing_keys(tracked: list[Key], known_hosts: Path) -> list[Key]:
    present, problems = set(), []
    for number, marker, key in github_entries(known_hosts):
        if marker == 'REVOKED' and key in tracked:
            problems.append(f'line {number} marks a published key as revoked: {key}')
        elif marker is None and key not in tracked:
            problems.append(f'line {number} has a github.com key GitHub does not publish: {key}')
        elif marker is None:
            present.add(key)
    if problems:
        raise ValueError(f'{known_hosts}: ' + '; '.join(problems) + '; see docs/setup.md')
    return [key for key in tracked if key not in present]


def append(keys: list[Key], known_hosts: Path) -> None:
    known_hosts.parent.mkdir(mode=0o700, exist_ok=True)
    flags = os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
    with os.fdopen(os.open(known_hosts, flags, 0o600), 'r+b', buffering=0) as stream:
        size = stream.seek(0, os.SEEK_END)
        unterminated = size > 0 and os.pread(stream.fileno(), 1, size - 1) != b'\n'
        text = '\n' * unterminated + ''.join(f'github.com {key.kind} {key.blob}\n' for key in keys)
        stream.write(text.encode())


def main(argv: list[str]) -> int:
    if len(argv) != 3 or argv[0] not in ('write', 'plan', 'check'):
        print('github-known-hosts: expected write|plan|check <home> <source>', file=sys.stderr)
        return 2
    mode, known_hosts, source = argv[0], Path(argv[1]) / '.ssh/known_hosts', Path(argv[2])
    try:
        missing = missing_keys(tracked_keys(source), known_hosts)
        if mode == 'check' and missing:
            raise ValueError(f'{known_hosts} is missing ' + ', '.join(map(str, missing))
                             + '; run setup.sh --only ssh-known-hosts')
        if mode == 'write' and missing:
            append(missing, known_hosts)
    except (OSError, ValueError) as error:
        print(f'github-known-hosts: {error}', file=sys.stderr)
        return 1
    for key in missing:
        print(f'{"[DRY-RUN] add" if mode == "plan" else "added"} to {known_hosts}: github.com {key}')
    if not missing:
        print(f'{known_hosts} already has GitHub\'s published keys')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
