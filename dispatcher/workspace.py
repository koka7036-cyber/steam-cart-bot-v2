"""Отдельные рабочие деревья для локального диспетчера. Код задач не запускается."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import uuid


class WorkspaceError(ValueError):
    pass


def _directory(path: Path) -> Path:
    path = path.absolute()
    if path.resolve(strict=True) != path or not path.is_dir():
        raise WorkspaceError("Папка отсутствует или содержит ссылку.")
    for part in (path, *path.parents):
        if getattr(part.lstat(), "st_file_attributes", 0) & 0x400:
            raise WorkspaceError("Ссылки и точки подключения запрещены.")
    return path


def _git(root: Path, *args: str, hooks: Path | None = None, allow_missing: bool = False) -> bytes:
    # Не наследуем GIT_DIR, конфигурацию среды и секреты приложения.
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "COMSPEC"}}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
               GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    command = ["git", "-c", "core.fsmonitor=false", "-c", "core.autocrlf=false", "-c", "core.longpaths=true",
               "-c", "core.untrackedCache=false", "-c", "submodule.recurse=false"]
    if hooks is not None:
        command.extend(["-c", f"core.hooksPath={hooks}"])
    try:
        result = subprocess.run([*command, "-C", str(root), *args], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        raise WorkspaceError("Не удалось выполнить локальную операцию Git.") from None
    if result.returncode and not (allow_missing and result.returncode == 1):
        raise WorkspaceError("Git отклонил локальную операцию.")
    if len(result.stdout) > 2_097_152:
        raise WorkspaceError("Слишком большой ответ Git.")
    return result.stdout


def _storage(repo: Path) -> tuple[Path, Path, Path]:
    repo = _directory(repo)
    if Path(_git(repo, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve() != repo:
        raise WorkspaceError("Нужен корень репозитория.")
    current = repo
    for name in ("var", "dispatcher-worktrees"):
        current = current / name
        current.mkdir(exist_ok=True)
        _directory(current)
    try:
        with (current / "README.md").open("x", encoding="utf-8") as note:
            note.write("# Рабочие деревья диспетчера\n\nЗдесь находятся отдельные копии проекта "
                       "и записи об их создании и освобождении. Незавершённые копии сохраняются.\n")
    except FileExistsError:
        pass
    hooks = current / "empty-hooks"
    hooks.mkdir(exist_ok=True)
    _directory(hooks)
    if any(hooks.iterdir()):
        raise WorkspaceError("Папка отключённых хуков должна быть пустой.")
    return repo, current, hooks


def _check_filters(repo: Path) -> None:
    # Локальные фильтры Git могут выполнять программы при извлечении файлов.
    if _git(repo, "config", "--name-only", "--get-regexp", r"^filter\..*\.(clean|smudge|process)$",
            allow_missing=True):
        raise WorkspaceError("Локальные фильтры Git требуют отдельной проверки.")


def create_workspace(repo: Path, base_sha: str) -> Path:
    """Создать отсоединённую копию закреплённого коммита, не запуская задачу."""
    if not isinstance(base_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", base_sha):
        raise WorkspaceError("Нужен полный SHA базового коммита.")
    repo, storage, hooks = _storage(repo)
    _check_filters(repo)
    if _git(repo, "rev-parse", "--verify", base_sha + "^{commit}").decode("ascii").strip() != base_sha:
        raise WorkspaceError("Базовый коммит не подтверждён.")
    identifier = uuid.uuid4().hex
    worktree = storage / identifier
    record = storage / (identifier + ".json")
    data = {"id": identifier, "base_sha": base_sha, "state": "creating"}
    with record.open("x", encoding="utf-8") as stream:
        json.dump(data, stream)
    _git(repo, "worktree", "add", "--detach", str(worktree), base_sha, hooks=hooks)
    data["state"] = "ready"
    record.write_text(json.dumps(data), encoding="utf-8")
    return worktree


def release_workspace(repo: Path, identifier: str) -> None:
    """Освободить только собственную чистую копию. Изменённые копии сохраняются."""
    if not isinstance(identifier, str) or not re.fullmatch(r"[0-9a-f]{32}", identifier):
        raise WorkspaceError("Некорректный идентификатор копии.")
    repo, storage, hooks = _storage(repo)
    record = storage / (identifier + ".json")
    if not record.is_file() or record.is_symlink() or getattr(record.lstat(), "st_file_attributes", 0) & 0x400:
        raise WorkspaceError("Запись о копии отсутствует или содержит ссылку.")
    if record.stat().st_size > 1024:
        raise WorkspaceError("Запись о копии повреждена.")
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise WorkspaceError("Запись о копии повреждена.") from None
    if (not isinstance(data, dict) or data.get("id") != identifier or data.get("state") != "ready"
            or not isinstance(data.get("base_sha"), str) or not re.fullmatch(r"[0-9a-f]{40}", data["base_sha"])):
        raise WorkspaceError("Запись о копии не подтверждена.")
    worktree = _directory(storage / identifier)
    _check_filters(repo)
    _check_filters(worktree)
    if (Path(_git(worktree, "rev-parse", "--show-toplevel").decode("utf-8").strip()).resolve() != worktree
            or _git(worktree, "rev-parse", "HEAD").decode("ascii").strip() != data["base_sha"]
            or _git(worktree, "symbolic-ref", "-q", "HEAD", allow_missing=True)):
        raise WorkspaceError("Рабочее дерево или базовый коммит изменились.")
    common = _git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    linked = _git(worktree, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    if Path(common.decode("utf-8")).resolve() != Path(linked.decode("utf-8")).resolve():
        raise WorkspaceError("Копия принадлежит другому репозиторию.")
    index = _git(worktree, "ls-files", "-v", "-z")
    if any(entry and not entry.startswith(b"H ") for entry in index.split(b"\0")):
        raise WorkspaceError("Особые флаги индекса требуют ручной проверки.")
    if _git(worktree, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored=matching"):
        raise WorkspaceError("Копия содержит изменения или дополнительные файлы и сохранена.")
    _git(repo, "worktree", "remove", str(worktree), hooks=hooks)
    data["state"] = "released"
    record.write_text(json.dumps(data), encoding="utf-8")
