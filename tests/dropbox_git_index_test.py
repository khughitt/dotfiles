"""Dropbox rule installation preserves local rules and survives repeated setup."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GIT_RULES = "**/.git/index*\n**/.git/sharedindex*\n**/.git/next-index-*\n"
DIR_RULES = (
    "**/node_modules/\n**/__pycache__/\n**/.pytest_cache/\n**/.ruff_cache/\n"
    "**/.mypy_cache/\n**/.uv-cache/\n**/.snakemake/\n/obs/.cache/\n"
)


@pytest.fixture
def setup_home(tmp_path):
    repo = tmp_path / "repo"
    (repo / "lib").mkdir(parents=True)
    shutil.copy2(ROOT / "setup.sh", repo)
    shutil.copy2(ROOT / "install.toml", repo)
    shutil.copy2(ROOT / "lib/dotfiles-setup-data.bash", repo / "lib")
    home = tmp_path / "home"
    (home / "d").mkdir(parents=True)

    def run(*args):
        child_env = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "USER": os.environ.get("USER", "dropbox-test"),
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "XDG_CONFIG_HOME": str(home / ".config"),
            "WORKTREE_SCAN_ROOT": str(home / "d"),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
        }
        return subprocess.run(
            ["bash", str(repo / "setup.sh"), "--headless", "--link-only", "--only", "dropbox-ignore", *args],
            env=child_env,
            capture_output=True,
            text=True,
        )

    return home, run


@pytest.mark.parametrize("existing", [None, "*.log", "*.log\n!**/.git/index\n"])
def test_setup_installs_git_rules_without_losing_local_rules(setup_home, existing):
    home, run = setup_home
    rules = home / "d/rules.dropboxignore"
    if existing is not None:
        rules.write_text(existing)
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    content = rules.read_text()
    assert content == (existing or "") + "\n" + GIT_RULES + DIR_RULES
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert rules.read_text() == content


def test_setup_appends_only_missing_rules(setup_home):
    home, run = setup_home
    rules = home / "d/rules.dropboxignore"
    # A host set up before the directory rules: its file ends with the Git block,
    # and a local rule already names one directory.
    existing = "/lore/.git/modules/x/index*\n**/__pycache__/\n\n" + GIT_RULES
    rules.write_text(existing)
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    missing = DIR_RULES.replace("**/__pycache__/\n", "")
    assert rules.read_text() == existing + "\n" + missing
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert rules.read_text() == existing + "\n" + missing


def test_setup_dry_run_does_not_create_rules(setup_home):
    home, run = setup_home
    result = run("--dry-run")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "rules.dropboxignore" in result.stdout
    assert not (home / "d/rules.dropboxignore").exists()


def test_setup_skips_rules_without_dropbox_root(setup_home):
    home, run = setup_home
    (home / "d").rmdir()
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (home / "d").exists()


def test_setup_reports_rule_write_failure(setup_home):
    home, run = setup_home
    (home / "d/rules.dropboxignore").mkdir()
    result = run()
    assert result.returncode != 0
