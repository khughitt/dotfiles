#!/usr/bin/env python3
"""opencode-config-migrate moves runtime state out of the tracked directory.

It must either activate the local layout completely or change nothing.
"""

import hashlib
import io
import os
import runpy
import subprocess
import sys
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parent.parent
MIGRATE = ROOT / "bin/opencode-config-migrate"


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def snapshot(root):
    result = {}
    if not os.path.lexists(root):
        return result
    if root.is_symlink():
        return {".": ("link", os.readlink(root))}
    for path in [root, *sorted(root.rglob("*"))]:
        rel = "." if path == root else str(path.relative_to(root))
        if path.is_symlink():
            result[rel] = ("link", os.readlink(path))
        elif path.is_dir():
            result[rel] = ("dir",)
        else:
            result[rel] = ("file", hashlib.sha256(path.read_bytes()).hexdigest())
    return result


@pytest.fixture
def layout(tmp_path):
    """A tracked OpenCode directory that the config path still links to."""
    paths = SimpleNamespace(
        tracked=tmp_path / "repo/opencode",
        runtime=tmp_path / "runtime",
        local=tmp_path / "home/.config/opencode.local",
        config=tmp_path / "home/.config/opencode",
        theme=tmp_path / "theme.json",
        outside=tmp_path / "outside",
    )
    write(paths.tracked / "opencode.json", "{}\n")
    write(paths.tracked / "cli.json", "{}\n")
    paths.config.parent.mkdir(parents=True)
    paths.config.symlink_to(paths.tracked, target_is_directory=True)
    return paths


def migrate(paths, runtime=None):
    return subprocess.run(
        [MIGRATE, paths.tracked, runtime or paths.runtime, paths.config, paths.local, paths.theme],
        text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        env={"PATH": os.environ["PATH"], "HOME": str(paths.config.parent.parent)})


def refuse(paths, runtime=None):
    """Run a migration that must fail and leave every tree as it was."""
    trees = [paths.tracked, paths.runtime, paths.local, paths.config, paths.outside]
    before = [snapshot(tree) for tree in trees]
    result = migrate(paths, runtime)
    assert result.returncode != 0, "the migration was accepted"
    assert [snapshot(tree) for tree in trees] == before
    return result.stdout


def test_moves_runtime_state_and_accepts_a_rerun(tmp_path):
    source = tmp_path / "physical/dotfiles/opencode"
    alias_root = tmp_path / "home/d"
    paths = SimpleNamespace(
        tracked=source,
        local=tmp_path / "home/.config/opencode.local",
        config=tmp_path / "home/.config/opencode",
        theme=tmp_path / "home/.cache/noctalia/nvim-glass/current/opencode-theme.json",
    )
    source.mkdir(parents=True)
    alias_root.parent.mkdir(parents=True)
    alias_root.symlink_to(tmp_path / "physical/dotfiles", target_is_directory=True)
    paths.config.parent.mkdir(parents=True)
    paths.config.symlink_to(alias_root / "opencode", target_is_directory=True)
    write(source / "opencode.json", "{}\n")
    write(source / "cli.json", "{}\n")
    write(source / "package.json", "same\n")
    write(source / ".gitignore", "runtime ignore\n")
    write(source / "node_modules/pkg/index.js", "runtime\n")
    write(source / "themes/noctalia.json", "obsolete\n")
    local = paths.local
    write(local / "package.json", "same\n")
    write(local / "destination-only", "keep\n")

    result = migrate(paths, runtime=source)
    assert result.returncode == 0, result.stdout
    assert paths.config.is_symlink() and paths.config.resolve() == local.resolve()
    assert (local / "opencode.json").resolve() == (source / "opencode.json").resolve()
    assert (local / "cli.json").resolve() == (source / "cli.json").resolve()
    assert os.readlink(local / "themes/noctalia.json") == str(paths.theme)
    assert (local / "node_modules/pkg/index.js").read_text() == "runtime\n"
    assert (local / ".gitignore").read_text() == "runtime ignore\n"
    assert (local / "destination-only").read_text() == "keep\n"
    assert (source / "package.json").read_text() == "same\n"
    assert (source / ".gitignore").read_text() == "runtime ignore\n"
    assert (source / "node_modules/pkg/index.js").read_text() == "runtime\n"
    assert (source / "themes/noctalia.json").read_text() == "obsolete\n"
    assert (source / "opencode.json").is_file()
    assert (source / "cli.json").is_file()

    # Reruns accept the already-active layout.
    result = migrate(paths, runtime=source)
    assert result.returncode == 0, result.stdout


def test_refuses_divergent_files_and_names_them_all(layout):
    write(layout.tracked / "one", "source one\n")
    write(layout.tracked / "two", "source two\n")
    write(layout.local / "one", "destination one\n")
    write(layout.local / "two", "destination two\n")
    output = refuse(layout, runtime=layout.tracked)
    assert "one" in output and "two" in output, output


@pytest.mark.parametrize("source_path,destination_path", [
    ("Same", "same"),
    ("Tree/source-only", "tree/destination-only"),
])
def test_refuses_paths_that_differ_only_in_case(layout, source_path, destination_path):
    write(layout.runtime / source_path, "same\n")
    write(layout.local / destination_path, "same\n")
    output = refuse(layout)
    assert source_path.split("/", 1)[0] in output, output
    assert destination_path.split("/", 1)[0] in output, output


def test_refuses_divergent_paths_that_differ_only_in_case(layout):
    write(layout.runtime / "Foo", "source\n")
    write(layout.local / "foo", "destination\n")
    output = refuse(layout)
    assert "Foo" in output and "foo" in output, output


def test_a_source_change_during_activation_is_kept_and_does_not_block(layout, monkeypatch):
    write(layout.runtime / "changing", "before\n")
    script = runpy.run_path(str(MIGRATE))
    original_replace = os.replace
    mutated = []

    def replace_then_mutate(source, destination):
        original_replace(source, destination)
        write(layout.runtime / "changing", "after\n")
        write(layout.runtime / "new", "new\n")
        mutated.append(snapshot(layout.runtime))

    monkeypatch.setattr(os, "replace", replace_then_mutate)
    monkeypatch.setattr(sys, "argv", [str(MIGRATE), *map(str, (
        layout.tracked, layout.runtime, layout.config, layout.local, layout.theme))])
    stderr = io.StringIO()
    exit_status = 0
    with redirect_stderr(stderr):
        try:
            script["main"]()
        except SystemExit as exc:
            exit_status = exc.code

    assert exit_status == 0, "concurrent source mutation blocked activation"
    assert layout.config.is_symlink() and layout.config.resolve() == layout.local.resolve(), \
        "post-commit source mutation rolled back the config link"
    assert (layout.local / "changing").read_text() == "before\n"
    assert mutated and snapshot(layout.runtime) == mutated[-1], "concurrent source data was discarded"
    assert not stderr.getvalue(), stderr.getvalue()


@pytest.mark.parametrize("ancestor", ["file", "symlink"])
def test_refuses_a_themes_ancestor_that_is_not_a_directory(layout, ancestor):
    if ancestor == "file":
        write(layout.local / "themes", "keep\n")
    else:
        layout.local.mkdir()
        layout.outside.mkdir()
        (layout.local / "themes").symlink_to(layout.outside, target_is_directory=True)
    assert "themes" in refuse(layout)


def test_refuses_the_local_directory_as_its_own_runtime(layout):
    write(layout.local / "payload", "keep\n")
    assert str(layout.local) in refuse(layout, runtime=layout.local)
