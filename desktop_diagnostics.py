"""Безопасная диагностика запуска Windows-панели без подключения к магазину."""
from __future__ import annotations

from datetime import datetime, timezone
from importlib.util import find_spec
import os
from pathlib import Path
import re
from uuid import uuid4

from services.asf_log_diagnostics import _каталог_и_родители_обычные, _сетевой_путь
from services.desktop_runtime_paths import project_runtime_profile

_CLIENT = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def _version(value: object) -> tuple[int, ...] | None:
    if not isinstance(value, str) or not re.fullmatch(r"\d{1,5}(\.\d{1,5}){3}", value):
        return None
    parts = tuple(map(int, value.split(".")))
    return parts if any(parts) else None


def webview_versions() -> tuple[str, ...] | None:
    """Версии Evergreen из реестра. None означает невозможность проверки."""
    if os.name != "nt":
        return None
    import winreg

    locations = (
        (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + _CLIENT, winreg.KEY_WOW64_64KEY),
        (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + _CLIENT, winreg.KEY_WOW64_32KEY),
        (winreg.HKEY_CURRENT_USER, "Software\\" + _CLIENT, 0),
    )
    versions = set()
    inaccessible = False
    for hive, path, view in locations:
        try:
            with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view) as key:
                value, kind = winreg.QueryValueEx(key, "pv")
                version = _version(value) if kind == winreg.REG_SZ else None
                if version:
                    versions.add(version)
        except FileNotFoundError:
            continue
        except OSError:
            inaccessible = True
    if not versions and inaccessible:
        return None
    return tuple(".".join(map(str, version)) for version in sorted(versions, reverse=True))


def collect_startup_diagnostics(project: Path) -> list[tuple[str, str, str]]:
    """Проверки не запускают окно, ASF, бот или внешние сервисы."""
    root = Path(project).absolute()
    try:
        valid = not _сетевой_путь(root) and root.is_dir() and _каталог_и_родители_обычные(root) is True
    except OSError:
        valid = False
    checks = [
        ("Каталог проекта", "ОК" if valid else "Ошибка",
         "Локальный каталог доступен." if valid else "Укажите существующий локальный каталог без перенаправлений."),
    ]
    try:
        module = find_spec("webview") is not None
    except (ImportError, ValueError):
        module = False
    checks.append(("Модуль окна", "ОК" if module else "Ошибка",
                   "Модуль pywebview найден." if module else "Восстановите сборку приложения с pywebview."))
    versions = webview_versions()
    if versions is None:
        checks.append(("WebView2 Evergreen", "Не проверено", "Не удалось прочитать сведения об установке."))
    elif versions:
        checks.append(("WebView2 Evergreen", "ОК", "Обнаружена версия " + versions[0] + "."))
    else:
        checks.append(("WebView2 Evergreen", "Внимание",
                       "Установка Evergreen не обнаружена. Проверьте WebView2 Runtime или настройку фиксированной версии."))
    return checks


def write_startup_diagnostics(project: Path) -> tuple[Path, list[tuple[str, str, str]]]:
    """Сохранить отчёт только в профиле проекта, не перезаписывая прежние файлы."""
    checks = collect_startup_diagnostics(project)
    if checks[0][1] != "ОК":
        raise ValueError("Каталог проекта недоступен.")
    profile = project_runtime_profile(project, False)
    logs = profile / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    name = datetime.now(timezone.utc).strftime("startup-%Y%m%d-%H%M%S-") + uuid4().hex[:8] + ".txt"
    report = logs / name
    with report.open("x", encoding="utf-8") as file:
        file.write("Диагностика запуска Steam Cart Manager\n\n")
        for title, status, detail in checks:
            file.write(f"{title} — {status}. {detail}\n")
        file.write("\nОкно и торговые сервисы не запускались.\n")
    return report, checks
