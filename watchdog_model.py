"""Детерминированное решение watchdog без запуска процессов."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import json
from pathlib import Path
import tempfile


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
        if self.timestamp < 0 or not isinstance(self.pid, int) or isinstance(self.pid, bool) or self.pid < 1:
            raise ValueError("некорректное состояние heartbeat")
        if not self.revision.strip():
            raise ValueError("revision heartbeat обязательна")


@dataclass(frozen=True)
class РешениеСторожа:
    действие: ДействиеСторожа
    причина: str


def прочитать_историю_перезапусков(путь: str | Path) -> tuple[float, ...]:
    """Прочитать timestamps перезапусков; повреждение блокирует автоматику."""
    try:
        data = json.loads(Path(путь).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return ()
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("история перезапусков недоступна или повреждена") from exc
    if not isinstance(data, list):
        raise ValueError("история перезапусков имеет неверную структуру")
    try:
        values = tuple(float(item) for item in data)
    except (TypeError, ValueError) as exc:
        raise ValueError("история перезапусков содержит неверные значения") from exc
    if any(value < 0 for value in values):
        raise ValueError("история перезапусков содержит отрицательное время")
    return values


def записать_историю_перезапусков(путь: str | Path, timestamps: tuple[float, ...] | list[float]) -> None:
    """Атомарно сохранить историю без выполнения перезапуска."""
    values = tuple(float(item) for item in timestamps)
    if any(value < 0 for value in values):
        raise ValueError("timestamp перезапуска не может быть отрицательным")
    target = Path(путь)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with open(fd, "w", encoding="utf-8", newline="\n", closefd=True) as stream:
            json.dump(list(values), stream, separators=(",", ":"))
            stream.flush()
            import os
            os.fsync(stream.fileno())
        import os
        os.replace(temporary, target)
    finally:
        try:
            Path(temporary).unlink()
        except FileNotFoundError:
            pass


def актуальные_перезапуски(
    timestamps: tuple[float, ...] | list[float], *, сейчас: float, окно_сек: float = 900
) -> tuple[float, ...]:
    if сейчас < 0 or окно_сек <= 0:
        raise ValueError("некорректное окно истории перезапусков")
    return tuple(float(item) for item in timestamps if сейчас - float(item) <= окно_сек and float(item) <= сейчас)


def прочитать_heartbeat(путь: str | Path) -> СостояниеHeartbeat | None:
    """Прочитать heartbeat; повреждённый файл не считается здоровым."""
    try:
        data = json.loads(Path(путь).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("heartbeat недоступен или повреждён") from exc
    if not isinstance(data, dict):
        raise ValueError("heartbeat имеет неверную структуру")
    try:
        return СостояниеHeartbeat(float(data["timestamp"]), data["pid"], data["revision"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("heartbeat имеет неверные поля") from exc


def оценить_сторожа(
    *,
    сейчас: float,
    heartbeat: СостояниеHeartbeat | None,
    устаревание_сек: float = 120,
    перезапусков_за_окно: int = 0,
    максимум_перезапусков: int = 3,
) -> РешениеСторожа:
    if сейчас < 0 or устаревание_сек <= 0:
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
