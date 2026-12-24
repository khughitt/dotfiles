"""The shared git config picks the work identity by remote, wherever a checkout sits."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "git/config"
WORK_EMAIL = "work@example.com"


@pytest.fixture
def sandbox(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".gitconfig-cainex").write_text(f"[user]\n\tname = Work\n\temail = {WORK_EMAIL}\n")
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "GIT_CONFIG_GLOBAL": str(CONFIG),
        "GIT_CONFIG_NOSYSTEM": "1",
    }

    def git(*args, cwd=None):
        return subprocess.run(
            ["git", *args], cwd=cwd, env=env, capture_output=True, text=True, check=True
        ).stdout.strip()

    def repo(relative, *remotes):
        path = tmp_path / relative
        path.mkdir(parents=True)
        git("init", "-q", cwd=path)
        assert Path(git("rev-parse", "--show-toplevel", cwd=path)) == path
        assert Path(git("rev-parse", "--absolute-git-dir", cwd=path)).is_relative_to(path)
        for index, url in enumerate(remotes):
            git("remote", "add", f"r{index}", url, cwd=path)
        return path

    def email(path):
        return git("config", "user.email", cwd=path)

    personal = git("config", "--file", str(CONFIG), "user.email")
    assert personal != WORK_EMAIL
    return repo, email, git, personal


@pytest.mark.parametrize(
    "url",
    [
        "git@github-work:CainexOfficial/nexcode.git",
        "git@github-work:keith-cainex/rad-sprint.git",
        "git@github-work:another-org/tool.git",
        "git@github.com:CainexOfficial/NexBase.git",
        "https://github.com/CainexOfficial/x.git",
        "ssh://git@github.com/CainexOfficial/x.git",
        "git@github.com:keith-cainex/x.git",
        "https://github.com/keith-cainex/x.git",
        # GitHub owner names are case-insensitive.
        "git@github.com:cainexofficial/x.git",
        "https://github.com/CAINEXOFFICIAL/x.git",
        "git@github.com:Keith-Cainex/x.git",
        "ssh://git@github.com/KEITH-CAINEX/x.git",
        # The work host alias, however the URL spells it and whoever the owner is.
        "ssh://git@github-work/another-org/tool.git",
        "github-work:another-org/tool.git",
        "ssh://github-work/another-org/tool.git",
        "ssh://git@github-work:22/another-org/tool.git",
        "ssh://github-work:22/another-org/tool.git",
    ],
)
@pytest.mark.parametrize("where", ["cainex/repo", "guild/work/repo", "repo"])
def test_work_remote_selects_work_identity_at_any_path(sandbox, url, where):
    repo, email, _, _ = sandbox
    assert email(repo(where, url)) == WORK_EMAIL


def test_work_remote_beside_a_personal_one_selects_work(sandbox):
    repo, email, _, _ = sandbox
    path = repo("repo", "git@github.com:khughitt/fork.git", "git@github-work:CainexOfficial/x.git")
    assert email(path) == WORK_EMAIL


@pytest.mark.parametrize("where", ["cainex/repo", "repo"])
@pytest.mark.parametrize("remotes", [(), ("git@github.com:khughitt/dotfiles.git",)])
def test_path_alone_never_selects_work(sandbox, where, remotes):
    # A directory name is not a property of the repository: a reorganisation
    # that adds or drops it must not switch identity.
    repo, email, _, personal = sandbox
    assert email(repo(where, *remotes)) == personal


@pytest.mark.parametrize(
    "url",
    [
        "git@github.com:not-cainexofficial/x.git",
        "https://github.com/keith-cainex-fork/x.git",
        "https://example.com/github-work/x.git",
        "git@not-github-work:another-org/tool.git",
        "/srv/mirrors/tool.git",
        "file:///srv/mirrors/tool.git",
    ],
)
def test_similar_or_local_remotes_stay_personal(sandbox, url):
    repo, email, _, personal = sandbox
    assert email(repo("repo", url)) == personal


def test_repository_local_include_selects_work_without_a_remote(sandbox):
    repo, email, git, _ = sandbox
    path = repo("anywhere/repo")
    git("config", "--local", "include.path", "~/.gitconfig-cainex", cwd=path)
    assert email(path) == WORK_EMAIL
    assert f"<{WORK_EMAIL}>" in git("var", "GIT_AUTHOR_IDENT", cwd=path)
