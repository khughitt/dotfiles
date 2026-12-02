#!/usr/bin/env python3
"""Manage the synced Git packing defaults and inspect maintenance locks."""
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time

MARKER = b'# Managed by dotfiles git-packing-policy\n'
POLICY = b'[gc]\n    packRefs = false\n[maintenance "pack-refs"]\n    enabled = false\n'


def quoted(value):
    value.encode('utf-8')
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('control characters in root/source path are unsupported')
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


def synced_root(home: Path) -> Path:
    root = (home / 'd').resolve(strict=True)
    if not root.is_dir():
        raise ValueError('~/d must resolve to a directory')
    return root


def render_policy(home: Path, source: Path) -> bytes:
    root = synced_root(home)
    policy = source.resolve(strict=True) / 'git/synced-packing'
    if policy.read_bytes() != POLICY:
        raise ValueError('tracked git/synced-packing differs from the required two-setting policy')
    # Git parses config quoting before its gitdir wildmatch pattern.
    pattern = 'gitdir:' + ''.join('\\' + c if c in '\\*?[]' else c for c in str(root)) + '/'
    return MARKER + ('[includeIf ' + quoted(pattern) + ']\n    path = ' + quoted(str(policy)) + '\n').encode('utf-8')


def git_common_dir(repo: Path, git_env: dict[str, str]) -> Path | None:
    if not repo.is_dir():
        return None
    git_dir = repo / '.git'
    try:
        git_dir.stat()
    except FileNotFoundError:
        if not (repo / 'HEAD').is_file() or not (repo / 'objects').is_dir():
            return None
        git_dir = repo
    result = subprocess.run(['git', f'--git-dir={git_dir}', 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                            env=git_env, capture_output=True, text=True)
    if result.returncode:
        raise ValueError('Git could not resolve the common directory')
    return Path(result.stdout.removesuffix('\n'))


def report_stale_locks(root: Path) -> None:
    # Inspect each repository's own object store, even when called from a Git hook.
    git_env = dict(PATH=os.environ.get('PATH', os.defpath), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
    seen = set()
    now = time.time()
    for repo in sorted(root.iterdir()):
        try:
            common = git_common_dir(repo, git_env)
            if common is None or not common.is_relative_to(root) or common in seen:
                continue
            seen.add(common)
            lock = common / 'objects/maintenance.lock'
            try:
                age = now - lock.lstat().st_mtime
            except FileNotFoundError:
                continue
            if age <= 3600:
                continue
            result = subprocess.run(['git', f'--git-dir={common}', 'count-objects', '-v'],
                                    env=git_env, capture_output=True, text=True)
        except (OSError, ValueError) as exc:
            print(f'cannot inspect Git maintenance for {str(repo)!r}: {exc}')
            continue
        count = result.stdout.partition('\n')[0].removeprefix('count: ')
        objects = f'loose-object count: {count}' if result.returncode == 0 and count.isdecimal() else 'loose-object count unavailable'
        print(f'Git maintenance lock {str(lock)!r} is {age / 3600:.1f} hours old ({objects}). Peer host state is unknown.')


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == 'stale-locks':
        try:
            report_stale_locks(synced_root(Path(argv[1])))
        except (OSError, ValueError, RuntimeError) as exc:
            print(f'cannot scan Git maintenance locks: {exc}')
        return 0
    if len(argv) != 3 or argv[0] not in ('write', 'check'):
        print('git-packing-policy: expected write|check <home> <source> or stale-locks <home>', file=sys.stderr)
        return 1
    temporary = None
    try:
        mode, home, source = argv[0], Path(argv[1]).resolve(strict=True), Path(argv[2])
        data = render_policy(home, source)
        target = home / '.gitconfig-synced'
        previous = None
        try:
            info = target.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(info.st_mode):
                raise ValueError('~/.gitconfig-synced must be a regular managed file; refusing replacement')
            with os.fdopen(os.open(target, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
                previous = stream.read(len(data) + 1)
            if not previous.startswith(MARKER):
                raise ValueError('~/.gitconfig-synced is unowned; refusing replacement')
        if previous == data:
            return 0
        if mode == 'check':
            raise ValueError('~/.gitconfig-synced is missing or stale; run the approved narrow write invocation')
        with tempfile.NamedTemporaryFile(dir=home, prefix='.gitconfig-synced.', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        return 0
    except (OSError, ValueError, RuntimeError, UnicodeError) as exc:
        reason = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else 'filesystem access failed; inspect ~/d, policy source and ~/.gitconfig-synced'
        print('git-packing-policy: ' + reason[:300], file=sys.stderr)
        return 1
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
