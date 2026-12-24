"""Пути локальных файлов Windows-панели внутри проекта."""
from pathlib import Path
import stat
from services.asf_log_diagnostics import (
    _каталог_и_родители_обычные, _сетевой_путь, _точка_перенаправления,
)


def project_runtime_profile(project: Path, local: bool) -> Path:
    root = Path(project).absolute()
    if _сетевой_путь(root):
        raise ValueError("Каталог проекта должен быть обычным локальным каталогом.")
    root.resolve(strict=True)
    if _каталог_и_родители_обычные(root) is not True:
        raise ValueError("Каталог проекта должен быть обычным локальным каталогом.")
    runtime = root / "var" / "desktop-runtime"
    profile = runtime / ("local" if local else "demo")
    paths = [
        root / "var", runtime, runtime / "README.md", profile,
        profile / "window.json", profile / "window.json.tmp", profile / "webview",
        profile / "logs",
        *(profile / "logs" / ("desktop.log" + suffix) for suffix in ("", ".1", ".2", ".3")),
        *(profile / ("asf-command-history.sqlite3" + suffix) for suffix in ("", "-wal", "-shm", "-journal")),
    ]
    if any(path.resolve() != path for path in paths):
        raise ValueError("Каталог интерфейса содержит перенаправленные пути.")
    for path in paths:
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if _точка_перенаправления(info):
            raise ValueError("Каталог интерфейса содержит перенаправленные пути.")
        if path in (root / "var", runtime, profile, profile / "webview", profile / "logs"):
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("Каталог интерфейса содержит некорректный путь.")
        elif not stat.S_ISREG(info.st_mode):
            raise ValueError("Файл интерфейса не является обычным файлом.")
    runtime.mkdir(parents=True, exist_ok=True)
    try:
        with (runtime / "README.md").open("x", encoding="utf-8") as file:
            file.write(
                "# Файлы Windows-панели\n\n"
                "В demo и local хранятся настройки окна, журналы и данные WebView2 соответствующих режимов. "
                "В local также хранится история команд ASF. Папка исключена из Git. "
                "Не публикуйте локальные данные браузера. Данные магазина хранятся отдельно.\n"
            )
    except FileExistsError:
        pass
    return profile
