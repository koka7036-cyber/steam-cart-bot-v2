import json
import os
import subprocess

import pytest

from dispatcher.workspace import WorkspaceError, create_workspace, release_workspace


@pytest.fixture
def repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    root = tmp_path / "репозиторий"
    root.mkdir()

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + str(tmp_path / "no-hooks"), *args],
            check=True, capture_output=True, text=True, encoding="utf-8",
        ).stdout.strip()

    git("init")
    (root / "example.py").write_text("value = 1\n", encoding="utf-8")
    (root / ".gitignore").write_text("ignored.txt\nvar/\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "initial")
    return root, git("rev-parse", "HEAD"), git


def test_create_and_release_only_clean_detached_copy(repository, monkeypatch):
    root, sha, git = repository
    monkeypatch.setenv("GIT_DIR", "invalid-inherited-path")
    copy = create_workspace(root, sha)
    assert copy.parent == root / "var" / "dispatcher-worktrees"
    assert (copy / "example.py").read_text(encoding="utf-8").strip() == "value = 1"
    record = copy.with_suffix(".json")
    assert json.loads(record.read_text(encoding="utf-8"))["state"] == "ready"
    release_workspace(root, copy.name)
    assert not copy.exists()
    assert json.loads(record.read_text(encoding="utf-8"))["state"] == "released"
    monkeypatch.delenv("GIT_DIR")
    assert git("rev-parse", "HEAD") == sha


@pytest.mark.parametrize("name", ["example.py", "new.py", "ignored.txt"])
def test_keeps_modified_untracked_and_ignored_files(repository, name):
    root, sha, _ = repository
    copy = create_workspace(root, sha)
    (copy / name).write_text("keep this\n", encoding="utf-8")
    with pytest.raises(WorkspaceError, match="содержит изменения"):
        release_workspace(root, copy.name)
    assert (copy / name).read_text(encoding="utf-8").strip() == "keep this"


def test_rejects_hidden_index_and_unconfirmed_records(repository):
    root, sha, _ = repository
    copy = create_workspace(root, sha)
    subprocess.run(["git", "-C", str(copy), "update-index", "--assume-unchanged", "example.py"], check=True)
    with pytest.raises(WorkspaceError, match="флаги индекса"):
        release_workspace(root, copy.name)
    record = copy.with_suffix(".json")
    record.write_text('{"state": "ready"}', encoding="utf-8")
    with pytest.raises(WorkspaceError, match="не подтверждена"):
        release_workspace(root, copy.name)
    assert copy.exists()


def test_rejects_invalid_identifiers_and_git_filters(repository):
    root, sha, git = repository
    with pytest.raises(WorkspaceError, match="полный SHA"):
        create_workspace(root, "HEAD")
    with pytest.raises(WorkspaceError, match="идентификатор"):
        release_workspace(root, "../other")
    git("config", "filter.test.smudge", "some-command")
    with pytest.raises(WorkspaceError, match="фильтры Git"):
        create_workspace(root, sha)
    assert not list((root / "var" / "dispatcher-worktrees").glob("*.json"))


def test_does_not_run_checkout_hooks_and_keeps_attached_copy(repository, tmp_path):
    root, sha, git = repository
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    hook = hooks / "post-checkout"
    hook.write_text("#!/bin/sh\nexit 42\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    git("config", "core.hooksPath", str(hooks))
    copy = create_workspace(root, sha)
    subprocess.run(["git", "-C", str(copy), "-c", "core.hooksPath=" + str(tmp_path / "no-hooks"),
                    "switch", "-c", "test-branch"], check=True, capture_output=True)
    with pytest.raises(WorkspaceError, match="коммит изменились"):
        release_workspace(root, copy.name)
    assert copy.exists()
