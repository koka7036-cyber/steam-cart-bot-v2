"""Детерминированное решение watchdog без запуска процессов."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import json
import math
import os
from pathlib import Path
import tempfile

from runtime.process_guards import acquire_store_snapshot_guard

MAX_WATCHDOG_STATE_BYTES = 64 * 1024
_MISSING_STATE = object()


def _reject_duplicate_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _read_watchdog_json(path: str | Path, label: str):
    try:
        with Path(path).open("rb") as stream:
            raw = stream.read(MAX_WATCHDOG_STATE_BYTES + 1)
    except FileNotFoundError:
        return _MISSING_STATE
    except OSError as exc:
        raise ValueError(f"{label} недоступна или повреждена") from exc
    if len(raw) > MAX_WATCHDOG_STATE_BYTES:
        raise ValueError(f"{label} недоступна или повреждена")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_json_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"{label} недоступна или повреждена") from exc


class ДействиеСторожа(StrEnum):
    НЕТ = "нет"
    ПЕРЕЗАПУСК = "перезапуск"
    ПАУЗА = "пауза"


@dataclass(frozen=True)
class СостояниеHeartbeat:
    timestamp: float
    pid: int
    revision: str

    def __post_init__(self) -> None:
        if not math.isfinite(self.timestamp) or self.timestamp < 0 or not isinstance(self.pid, int) or isinstance(self.pid, bool) or self.pid < 1:
            raise ValueError("некорректное состояние heartbeat")
        if not self.revision.strip():
            raise ValueError("revision heartbeat обязательна")


@dataclass(frozen=True)
class РешениеСторожа:
    действие: ДействиеСторожа
    причина: str


def прочитать_историю_перезапусков(путь: str | Path) -> tuple[float, ...]:
    """Прочитать timestamps перезапусков; повреждение блокирует автоматику."""
    data = _read_watchdog_json(путь, "история перезапусков")
    if data is _MISSING_STATE:
        return ()
    if not isinstance(data, list):
        raise ValueError("история перезапусков имеет неверную структуру")
    if any(isinstance(item, bool) for item in data):
        raise ValueError("история перезапусков содержит неверные значения")
    try:
        values = tuple(float(item) for item in data)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("история перезапусков содержит неверные значения") from exc
    if any(not math.isfinite(value) or value < 0 for value in values):
        raise ValueError("история перезапусков содержит некорректное время")
    return values


def записать_историю_перезапусков(путь: str | Path, timestamps: tuple[float, ...] | list[float]) -> None:
    """Атомарно сохранить историю без выполнения перезапуска."""
    if any(isinstance(item, bool) for item in timestamps):
        raise ValueError("timestamp перезапуска должен быть числом")
    try:
        values = tuple(float(item) for item in timestamps)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("timestamp перезапуска должен быть конечным числом") from exc
    if any(not math.isfinite(value) or value < 0 for value in values):
        raise ValueError("timestamp перезапуска должен быть конечным и неотрицательным")
    target = Path(путь)
    target.parent.mkdir(parents=True, exist_ok=True)
    snapshot_guard = acquire_store_snapshot_guard(target.parent)
    if snapshot_guard is None:
        raise OSError("выполняется снимок магазина")
    with snapshot_guard:
        fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
        try:
            with open(fd, "w", encoding="utf-8", newline="\n", closefd=True) as stream:
                json.dump(list(values), stream, separators=(",", ":"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, target)
        finally:
            try:
                Path(temporary).unlink()
            except FileNotFoundError:
                pass


def актуальные_перезапуски(
    timestamps: tuple[float, ...] | list[float], *, сейчас: float, окно_сек: float = 900
) -> tuple[float, ...]:
    if not math.isfinite(сейчас) or not math.isfinite(окно_сек) or сейчас < 0 or окно_сек <= 0:
        raise ValueError("некорректное окно истории перезапусков")
    try:
        values = tuple(float(item) for item in timestamps)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("история перезапусков содержит неверные значения") from exc
    if any(not math.isfinite(item) or item < 0 for item in values):
        raise ValueError("история перезапусков содержит некорректное время")
    return tuple(item for item in values if сейчас - item <= окно_сек and item <= сейчас)


def прочитать_heartbeat(путь: str | Path) -> СостояниеHeartbeat | None:
    """Прочитать heartbeat; повреждённый файл не считается здоровым."""
    data = _read_watchdog_json(путь, "heartbeat")
    if data is _MISSING_STATE:
        return None
    if not isinstance(data, dict):
        raise ValueError("heartbeat имеет неверную структуру")
    try:
        if isinstance(data.get("timestamp"), bool):
            raise ValueError("heartbeat timestamp must be numeric")
        return СостояниеHeartbeat(float(data["timestamp"]), data["pid"], data["revision"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("heartbeat имеет неверные поля") from exc


def оценить_сторожа(
    *,
    сейчас: float,
    heartbeat: СостояниеHeartbeat | None,
    устаревание_сек: float = 120,
    перезапусков_за_окно: int = 0,
    максимум_перезапусков: int = 3,
) -> РешениеСторожа:
    if not math.isfinite(сейчас) or not math.isfinite(устаревание_сек) or сейчас < 0 or устаревание_сек <= 0:
        raise ValueError("некорректные временные параметры watchdog")
    if перезапусков_за_окно < 0 or максимум_перезапусков < 1:
        raise ValueError("некорректный лимит перезапусков")
    if heartbeat is None:
        return РешениеСторожа(ДействиеСторожа.ПАУЗА, "heartbeat отсутствует")
    возраст = сейчас - heartbeat.timestamp
    if возраст < -30:
        return РешениеСторожа(ДействиеСторожа.ПАУЗА, "heartbeat из будущего")
    if возраст <= устаревание_сек:
        return РешениеСторожа(ДействиеСторожа.НЕТ, "heartbeat актуален")
    if перезапусков_за_окно >= максимум_перезапусков:
        return РешениеСторожа(ДействиеСторожа.ПАУЗА, "достигнут лимит перезапусков")
    return РешениеСторожа(ДействиеСторожа.ПЕРЕЗАПУСК, "heartbeat устарел")


def оценить_выход_процесса(
    код_выхода: int,
    *,
    сейчас: float,
    история: tuple[float, ...] | list[float] = (),
    окно_сек: float = 900,
    максимум_перезапусков: int = 3,
) -> РешениеСторожа:
    """Классифицировать завершение процесса без запуска нового процесса."""
    if not isinstance(код_выхода, int) or isinstance(код_выхода, bool):
        raise ValueError("код выхода должен быть целым")
    recent = актуальные_перезапуски(история, сейчас=сейчас, окно_сек=окно_сек)
    if код_выхода in (0, 42, 43):
        return РешениеСторожа(ДействиеСторожа.НЕТ, "штатное завершение процесса")
    if len(recent) >= максимум_перезапусков:
        return РешениеСторожа(ДействиеСторожа.ПАУЗА, "достигнут лимит аварийных перезапусков")
    return РешениеСторожа(ДействиеСторожа.ПЕРЕЗАПУСК, "неожиданный код выхода")
