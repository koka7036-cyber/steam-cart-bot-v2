"""Локальные read-only сводки резервных копий и восстановления обновлений."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import stat

from system_status import КомпонентСостояния, Состояние


_МАКС_ФАЙЛОВ_КАТАЛОГА = 10_000


def компоненты_локальной_инфраструктуры(
    *,
    backup_directory: str | Path | None,
    update_recovery_marker: str | Path | None,
) -> tuple[КомпонентСостояния, КомпонентСостояния]:
    """Вернуть локальные признаки без чтения архива и без сетевых запросов."""
    return (
        _сводка_резервных_копий(backup_directory),
        _сводка_отката_обновления(update_recovery_marker),
    )


def _сводка_резервных_копий(directory: str | Path | None) -> КомпонентСостояния:
    if not isinstance(directory, (str, Path)) or not str(directory).strip():
        return КомпонентСостояния(
            "Резервная копия", Состояние.НЕИЗВЕСТНО,
            подробности="Каталог резервных копий не настроен.",
        )
    root = Path(directory).expanduser()
    try:
        root_info = root.lstat()
        if not stat.S_ISDIR(root_info.st_mode):
            return _ошибка_резервирования("Настроенный каталог резервных копий недоступен.")
        latest: tuple[float, str] | None = None
        for index, entry in enumerate(root.iterdir(), start=1):
            if index > _МАКС_ФАЙЛОВ_КАТАЛОГА:
                return КомпонентСостояния(
                    "Резервная копия", Состояние.ПРЕДУПРЕЖДЕНИЕ,
                    подробности="Слишком много файлов; последний архив не определён.",
                )
            if entry.suffix.casefold() != ".scbkp":
                continue
            info = entry.lstat()
            if not stat.S_ISREG(info.st_mode):
                continue
            candidate = (info.st_mtime, entry.name.casefold())
            if latest is None or candidate > latest:
                latest = candidate
    except FileNotFoundError:
        return КомпонентСостояния(
            "Резервная копия", Состояние.ПРЕДУПРЕЖДЕНИЕ,
            подробности="Настроенный каталог резервных копий не найден.",
        )
    except (OSError, ValueError):
        return _ошибка_резервирования("Не удалось проверить каталог резервных копий.")

    if latest is None:
        return КомпонентСостояния(
            "Резервная копия", Состояние.ПРЕДУПРЕЖДЕНИЕ,
            подробности="В каталоге архивы .scbkp не найдены.",
        )
    try:
        modified_at = datetime.fromtimestamp(latest[0], timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except (OverflowError, OSError, ValueError):
        return _ошибка_резервирования("Не удалось определить время последнего архива.")
    return КомпонентСостояния(
        "Резервная копия", Состояние.ПРЕДУПРЕЖДЕНИЕ,
        подробности=f"Последний файл: {modified_at}; содержимое не проверено.",
    )


def _ошибка_резервирования(message: str) -> КомпонентСостояния:
    return КомпонентСостояния("Резервная копия", Состояние.ОШИБКА, ошибка=message, подробности=message)


def _сводка_отката_обновления(marker: str | Path | None) -> КомпонентСостояния:
    if not isinstance(marker, (str, Path)) or not str(marker).strip():
        return КомпонентСостояния(
            "Восстановление обновления", Состояние.НЕИЗВЕСТНО,
            подробности="Путь маркера восстановления не предоставлен.",
        )
    try:
        Path(marker).lstat()
    except FileNotFoundError:
        return КомпонентСостояния(
            "Восстановление обновления", Состояние.ОК,
            подробности="Маркер не найден; актуальность версии не проверялась.",
        )
    except OSError:
        message = "Не удалось проверить маркер восстановления обновления."
        return КомпонентСостояния(
            "Восстановление обновления", Состояние.ОШИБКА,
            ошибка=message, подробности=message,
        )
    message = "Обнаружен маркер; требуется ручная проверка восстановленной версии."
    return КомпонентСостояния(
        "Восстановление обновления", Состояние.ОШИБКА,
        ошибка=message, подробности=message,
    )
