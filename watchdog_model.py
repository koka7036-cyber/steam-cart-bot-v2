"""Детерминированное решение watchdog без запуска процессов."""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
import json
from pathlib import Path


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
