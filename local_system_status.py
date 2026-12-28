"""Локальные read-only сводки инфраструктуры."""
from __future__ import annotations

import json
import math
import os
import stat
import time
from datetime import datetime, timezone
from pathlib import Path

from backup_verification import read_verification_time
from runtime.backup_run_status import read_backup_run_status
from system_status import КомпонентСостояния, Состояние


_МАКС_ФАЙЛОВ_КАТАЛОГА = 10_000
_МАКС_РАЗМЕР_HEARTBEAT = 64 * 1024
_HEARTBEAT_УСТАРЕВАНИЕ_СЕК = 120
_ВОЗРАСТ_КОПИИ_СУТКИ_СЕК = 24 * 60 * 60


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


def компонент_состояния_heartbeat(
    путь: str | Path | None,
    *,
    сейчас: float | None = None,
) -> КомпонентСостояния:
    """Показать свежесть heartbeat без проверки API и управления процессом."""
    name = "Процесс бота (heartbeat)"
    if not isinstance(путь, (str, Path)) or not str(путь).strip():
        return КомпонентСостояния(
            name,
            Состояние.НЕИЗВЕСТНО,
            подробности="Heartbeat не настроен; состояние процесса не подтверждено.",
        )

    heartbeat_path = Path(путь)
    try:
        path_info = heartbeat_path.lstat()
        if (
            not stat.S_ISREG(path_info.st_mode)
            or path_info.st_size > _МАКС_РАЗМЕР_HEARTBEAT
        ):
            raise ValueError("heartbeat недоступен или повреждён")
        with heartbeat_path.open("rb") as stream:
            opened_info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(opened_info.st_mode)
                or path_info.st_dev != opened_info.st_dev
                or path_info.st_ino != opened_info.st_ino
            ):
                raise ValueError("heartbeat недоступен или повреждён")
            raw = stream.read(_МАКС_РАЗМЕР_HEARTBEAT + 1)
        if len(raw) > _МАКС_РАЗМЕР_HEARTBEAT:
            raise ValueError("heartbeat недоступен или повреждён")
    except FileNotFoundError:
        return КомпонентСостояния(
            name,
            Состояние.НЕИЗВЕСТНО,
            подробности="Heartbeat не найден; состояние процесса не подтверждено.",
        )
    except (OSError, ValueError):
        return КомпонентСостояния(
            name,
            Состояние.ОШИБКА,
            ошибка="Heartbeat недоступен или повреждён.",
            подробности="Heartbeat недоступен или повреждён; состояние процесса не подтверждено.",
        )

    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_отклонить_повторы_json)
        if not isinstance(data, dict):
            raise ValueError("heartbeat имеет неверную структуру")
        timestamp = data.get("timestamp")
        pid = data.get("pid")
        revision = data.get("revision")
        if (
            isinstance(timestamp, bool)
            or not isinstance(timestamp, (int, float))
            or not math.isfinite(float(timestamp))
            or timestamp < 0
            or not isinstance(pid, int)
            or isinstance(pid, bool)
            or pid < 1
            or not isinstance(revision, str)
            or not revision.strip()
        ):
            raise ValueError("heartbeat имеет неверные поля")
        if isinstance(сейчас, bool):
            raise ValueError("некорректное текущее время")
        current_time = time.time() if сейчас is None else float(сейчас)
        if not math.isfinite(current_time) or current_time < 0:
            raise ValueError("некорректное текущее время")
        age = current_time - float(timestamp)
        observed_at = datetime.fromtimestamp(
            float(timestamp), timezone.utc
        ).strftime("%Y-%m-%d %H:%M UTC")
    except (
        OSError,
        RecursionError,
        UnicodeDecodeError,
        json.JSONDecodeError,
        OverflowError,
        TypeError,
        ValueError,
    ):
        return КомпонентСостояния(
            name,
            Состояние.ОШИБКА,
            ошибка="Heartbeat недоступен или повреждён.",
            подробности="Heartbeat недоступен или повреждён; состояние процесса не подтверждено.",
        )

    if age < -30:
        return КомпонентСостояния(
            name,
            Состояние.ПРЕДУПРЕЖДЕНИЕ,
            подробности="Время heartbeat находится в будущем; состояние процесса не подтверждено.",
        )
    if age <= _HEARTBEAT_УСТАРЕВАНИЕ_СЕК:
        return КомпонентСостояния(
            name,
            Состояние.ОК,
            подробности=(
                f"Heartbeat обновлялся: {observed_at}; "
                "доступность Telegram и площадок отдельно не проверялась."
            ),
        )
    return КомпонентСостояния(
        name,
        Состояние.ПРЕДУПРЕЖДЕНИЕ,
        подробности=(
            f"Heartbeat устарел: {observed_at}; "
            "процесс не останавливался и повторно не запускался."
        ),
    )


def _отклонить_повторы_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("heartbeat содержит повторяющиеся поля")
        result[key] = value
    return result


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
        run = read_backup_run_status(root)
        if run is not None and run["state"] == "failed":
            failed_at = datetime.fromtimestamp(run["timestamp"], timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            return _ошибка_резервирования(f"Автоматическая копия не подтверждена: {failed_at}. Проверьте журналы.")
        latest: tuple[float, str] | None = None
        latest_archive: tuple[Path, os.stat_result] | None = None
        for index, entry in enumerate(root.iterdir(), start=1):
            if index > _МАКС_ФАЙЛОВ_КАТАЛОГА:
                return КомпонентСостояния(
                    "Резервная копия", Состояние.ПРЕДУПРЕЖДЕНИЕ,
                    подробности="Слишком много файлов; последний архив не определён.",
                )
            if entry.suffix.casefold() != ".scbkp":
                continue
            try:
                info = entry.lstat()
            except FileNotFoundError:
                # Ротация могла удалить файл после чтения списка.
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            candidate = (info.st_mtime, entry.name.casefold())
            if latest is None or candidate > latest:
                latest = candidate
                latest_archive = entry, info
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
    age = time.time() - latest[0]
    if age < 0:
        freshness = "время файла в будущем, проверьте системные часы"
    elif age >= _ВОЗРАСТ_КОПИИ_СУТКИ_СЕК:
        freshness = "файлу сутки или больше"
    else:
        freshness = "файлу менее суток"
    verified = read_verification_time(*latest_archive) if latest_archive is not None else None
    details = (
        f". Проверка записана: {verified:%Y-%m-%d %H:%M UTC}."
        if verified is not None else ", содержимое не проверено."
    )
    state = (
        Состояние.ОК if verified is not None and 0 <= age < _ВОЗРАСТ_КОПИИ_СУТКИ_СЕК
        else Состояние.ПРЕДУПРЕЖДЕНИЕ
    )
    return КомпонентСостояния(
        "Резервная копия", state,
        подробности=f"Последний файл: {modified_at} ({freshness}){details}",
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


def компонент_проверки_восстановления(status: dict) -> КомпонентСостояния:
    """Показать сохранённую проверку без чтения содержимого архива."""
    name = "Восстановление копии магазина"
    state = status.get("state") if isinstance(status, dict) else None
    if state == "verified":
        return КомпонентСостояния(name, Состояние.ОК,
                                  подробности=f"Последняя успешная проверка: {status['checked_at']}.")
    if state == "failed":
        return КомпонентСостояния(name, Состояние.ОШИБКА, ошибка="Восстановление не подтверждено.",
                                  подробности="Последняя проверка не подтверждена. Проверьте копию вручную.")
    if state == "new_archive":
        return КомпонентСостояния(name, Состояние.ПРЕДУПРЕЖДЕНИЕ,
                                  подробности="После последней проверки появилась другая копия.")
    if state == "never" and status.get("demo"):
        return КомпонентСостояния(name, Состояние.НЕИЗВЕСТНО,
                                  подробности="Демо: копия не проверялась.")
    if state == "never":
        return КомпонентСостояния(name, Состояние.ПРЕДУПРЕЖДЕНИЕ,
                                  подробности="Проверка восстановления ещё не выполнялась.")
    return КомпонентСостояния(name, Состояние.НЕИЗВЕСТНО,
                              подробности="Статус проверки восстановления недоступен.")
