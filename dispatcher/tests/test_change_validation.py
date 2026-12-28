import os
import subprocess

import pytest

from dispatcher.change_validation import ChangeValidationError, validate_worktree


@pytest.fixture
def repository(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    root = tmp_path / "repo"
    root.mkdir()

    def git(*args):
        return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                               "-c", "commit.gpgsign=false", "-c", "core.hooksPath=" + str(tmp_path / "no-hooks"), *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    git("init")
    (root / "example.py").write_text("value = 1\n", encoding="utf-8")
    (root / ".gitignore").write_text("ignored.txt\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "initial")
    return root, git("rev-parse", "HEAD"), git


def test_accepts_only_allowed_tracked_and_new_files(repository):
    root, sha, _ = repository
    (root / "example.py").write_text("value = 2\n", encoding="utf-8")
    (root / "new.py").write_text("value = 3\n", encoding="utf-8")
    assert validate_worktree(root, sha, ("example.py", "new.py")) == ("example.py", "new.py")


@pytest.mark.parametrize("name", ["outside.py", "ignored.txt"])
def test_rejects_unlisted_and_ignored_files(repository, name):
    root, sha, _ = repository
    (root / "example.py").write_text("value = 2\n", encoding="utf-8")
    (root / name).write_text("unexpected\n", encoding="utf-8")
    with pytest.raises(ChangeValidationError):
        validate_worktree(root, sha, ("example.py",))


def test_rejects_deleted_files_and_changed_head(repository):
    root, sha, git = repository
    (root / "example.py").unlink()
    with pytest.raises(ChangeValidationError):
        validate_worktree(root, sha, ("example.py",))
    git("add", "-u")
    git("commit", "-m", "deleted")
    with pytest.raises(ChangeValidationError):
        validate_worktree(root, sha, ("example.py",))


def test_rejects_hidden_index_changes(repository):
    root, sha, git = repository
    git("update-index", "--assume-unchanged", "example.py")
    (root / "example.py").write_text("hidden = True\n", encoding="utf-8")
    (root / "new.py").write_text("value = 1\n", encoding="utf-8")
    with pytest.raises(ChangeValidationError, match="флаги индекса"):
        validate_worktree(root, sha, ("new.py",))


def test_rejects_oversized_and_protected_changes(repository):
    root, sha, _ = repository
    (root / "example.py").write_bytes(b"x" * 1_048_577)
    with pytest.raises(ChangeValidationError):
        validate_worktree(root, sha, ("example.py",))
    for path in ("../example.py", ".env", "scripts/update.ps1", "dispatcher/worker.py"):
        with pytest.raises(ChangeValidationError):
            validate_worktree(root, sha, (path,))


def test_rejects_symlink_even_when_explicitly_allowed(repository):
    root, sha, _ = repository
    link = root / "link.py"
    try:
        link.symlink_to(root / "example.py")
    except OSError:
        pytest.skip("Создание ссылок недоступно")
    with pytest.raises(ChangeValidationError):
        validate_worktree(root, sha, ("link.py",))
