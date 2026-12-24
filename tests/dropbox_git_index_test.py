"""Dropbox rule installation preserves local rules and survives repeated setup."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GIT_RULES = "**/.git/index*\n**/.git/sharedindex*\n**/.git/next-index-*\n"
MODULES = ("vendor/superpowers", "vendor/agent-skills", "web-ui", "api", "traefik-forward-auth")
MODULE_RULES = "".join(
    f"**/.git/modules/{module}/{name}\n" for module in MODULES for name in ("index*", "sharedindex*", "next-index-*")
)
DIR_RULES = (
    "**/node_modules/\n**/__pycache__/\n**/.pytest_cache/\n**/.ruff_cache/\n"
    "**/.mypy_cache/\n**/.uv-cache/\n**/.snakemake/\n**/obs/.cache/\n"
)
ALL_RULES = GIT_RULES + MODULE_RULES + DIR_RULES
# Root-anchored rules an earlier setup or the manual migration wrote; each names
# a project's place in the Dropbox tree and stops matching once it moves.
RETIRED = "".join(
    f"/lore/.git/modules/vendor/superpowers/{name}\n" for name in ("index*", "sharedindex*", "next-index-*")
) + "".join(
    f"/mindful/v2/.git/modules/{module}/{name}\n"
    for module in ("web-ui", "api", "traefik-forward-auth")
    for name in ("index*", "sharedindex*", "next-index-*")
) + "/obs/.cache/\n"


@pytest.fixture
def setup_home(tmp_path):
    repo = tmp_path / "repo"
    (repo / "lib").mkdir(parents=True)
    shutil.copy2(ROOT / "setup.sh", repo)
    shutil.copy2(ROOT / "install.toml", repo)
    shutil.copy2(ROOT / "lib/dotfiles-setup-data.bash", repo / "lib")
    home = tmp_path / "home"
    (home / "d").mkdir(parents=True)
    (home / ".dropbox").mkdir()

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
    assert content == (existing or "") + "\n" + ALL_RULES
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
    missing = MODULE_RULES + DIR_RULES.replace("**/__pycache__/\n", "")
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


def declared_rules():
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; printf "%s\\n" "${DOTFILES_DROPBOX_RULES[@]}"', "bash", str(ROOT / "lib/dotfiles-setup-data.bash")],
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.splitlines()


def test_declared_rules_hold_at_any_depth():
    # A root-anchored rule names a checkout's place in the tree; a move stops it matching.
    rules = declared_rules()
    assert rules == ALL_RULES.splitlines()
    assert [rule for rule in rules if not rule.startswith("**/")] == []


def test_setup_replaces_anchored_rules_in_one_write(setup_home):
    home, run = setup_home
    rules = home / "d/rules.dropboxignore"
    # The live shape: hand-added anchored module rules, then setup's earlier blocks.
    existing = "\n" + RETIRED.replace("/obs/.cache/\n", "") + "*.log\n\n" + GIT_RULES + "\n/obs/.cache/\n"
    rules.write_text(existing)
    inode = rules.stat().st_ino
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    content = rules.read_text()
    kept = "\n" + "*.log\n\n" + GIT_RULES + "\n"
    assert content == kept + "\n" + MODULE_RULES + DIR_RULES
    assert not set(RETIRED.splitlines()) & set(content.splitlines())
    # Rewritten in place: the client watches this file.
    assert rules.stat().st_ino == inode
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert rules.read_text() == content


def test_setup_dry_run_keeps_anchored_rules(setup_home):
    home, run = setup_home
    rules = home / "d/rules.dropboxignore"
    existing = RETIRED + "\n" + GIT_RULES
    rules.write_text(existing)
    result = run("--dry-run")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "rules.dropboxignore" in result.stdout
    assert rules.read_text() == existing


@pytest.mark.parametrize(
    "existing, expected",
    [
        # Only retired rules: the file becomes the declared block alone.
        (RETIRED, "\n" + ALL_RULES),
        # Every declared rule already present: retired lines go, nothing is appended.
        ("*.log\n" + RETIRED + ALL_RULES, "*.log\n" + ALL_RULES),
    ],
)
def test_setup_removes_retired_rules_at_the_edges(setup_home, existing, expected):
    home, run = setup_home
    rules = home / "d/rules.dropboxignore"
    rules.write_text(existing)
    result = run()
    assert result.returncode == 0, result.stdout + result.stderr
    assert rules.read_text() == expected


def test_setup_fails_on_unreadable_rules_with_retired_lines(setup_home):
    home, run = setup_home
    rules = home / "d/rules.dropboxignore"
    rules.write_text(RETIRED)
    rules.chmod(0o200)
    try:
        result = run()
    finally:
        rules.chmod(0o600)
    assert result.returncode != 0
    assert rules.read_text() == RETIRED
