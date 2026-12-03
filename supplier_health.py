"""Безопасное локальное последнее состояние read-only API поставщика."""
from __future__ import annotations

import json
import math
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from system_status import КомпонентСостояния, Состояние

_MAX_STATE_BYTES = 4096
_MAX_DURATION_MS = 120_000
_FRESHNESS_SECONDS = 15 * 60
_EXPECTED_KEYS = {"version", "checked_at", "success", "duration_ms"}


def записать_результат_каталога(
    путь: str | Path,
    *,
    успех: bool,
    длительность_мс: int,
    время: int | None = None,
) -> None:
    """Атомарно сохранить только исход и длительность GET, без деталей запроса."""
    if type(успех) is not bool:
        raise ValueError("результат проверки поставщика должен быть логическим")
    if (
        isinstance(длительность_мс, bool)
        or not isinstance(длительность_мс, int)
        or not 0 <= длительность_мс <= _MAX_DURATION_MS
    ):
        raise ValueError("длительность проверки поставщика задана неверно")
    checked_at = int(time.time()) if время is None else время
    if isinstance(checked_at, bool) or not isinstance(checked_at, int) or checked_at < 0:
        raise ValueError("время проверки поставщика задано неверно")
    payload = {
        "version": 1,
        "checked_at": checked_at,
        "success": успех,
        "duration_ms": длительность_мс,
    }
    contents = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
    if len(contents) > _MAX_STATE_BYTES:
        raise ValueError("состояние API поставщика превышает допустимый размер")
    target = Path(путь)
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate supplier health state key")
        result[key] = value
    return result


def _прочитать(путь: str | Path) -> dict[str, Any] | None:
    target = Path(путь)
    try:
        with target.open("rb") as stream:
            contents = stream.read(_MAX_STATE_BYTES + 1)
    except FileNotFoundError:
        return None
    if len(contents) > _MAX_STATE_BYTES:
        raise ValueError("supplier health state exceeds size limit")
    payload = json.loads(contents.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
    if not isinstance(payload, dict) or set(payload) != _EXPECTED_KEYS:
        raise ValueError("supplier health state has invalid fields")
    checked_at = payload["checked_at"]
    duration = payload["duration_ms"]
    if (
        type(payload["version"]) is not int
        or payload["version"] != 1
        or isinstance(checked_at, bool)
        or not isinstance(checked_at, int)
        or checked_at < 0
        or type(payload["success"]) is not bool
        or isinstance(duration, bool)
        or not isinstance(duration, int)
        or not 0 <= duration <= _MAX_DURATION_MS
    ):
        raise ValueError("supplier health state has invalid values")
    return payload


def компонент_состояния_поставщика(
    путь: str | Path,
    *,
    сейчас: float | None = None,
    устаревание_секунд: int = _FRESHNESS_SECONDS,
) -> КомпонентСостояния:
    """Отобразить последнее наблюдение, не выполняя сетевой запрос."""
    if (
        isinstance(устаревание_секунд, bool)
        or not isinstance(устаревание_секунд, int)
        or устаревание_секунд <= 0
    ):
        raise ValueError("порог устаревания должен быть положительным целым")
    current = time.time() if сейчас is None else сейчас
    if isinstance(current, bool) or not isinstance(current, (int, float)) or not math.isfinite(current):
        raise ValueError("текущее время задано неверно")
    try:
        state = _прочитать(путь)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return КомпонентСостояния(
            "API поставщиков",
            Состояние.ОШИБКА,
            ошибка="Локальное состояние проверки API поставщика недоступно или повреждено.",
        )
    if state is None:
        return КомпонентСостояния(
            "API поставщиков",
            Состояние.НЕИЗВЕСТНО,
            подробности="Проверка каталога ещё не выполнялась.",
        )
    age = current - state["checked_at"]
    if age < -60:
        return КомпонентСостояния(
            "API поставщиков",
            Состояние.ПРЕДУПРЕЖДЕНИЕ,
            подробности="Время последней проверки недостоверно; сетевой запрос не выполнялся.",
        )
    minutes = max(0, int(max(0.0, age) // 60))
    outcome = "последний запрос каталога прошёл" if state["success"] else "последний запрос каталога завершился ошибкой"
    age_text = f"{minutes} мин. назад"
    if age > устаревание_секунд:
        return КомпонентСостояния(
            "API поставщиков",
            Состояние.ПРЕДУПРЕЖДЕНИЕ,
            задержка_мс=state["duration_ms"],
            подробности=f"{outcome} {age_text}; наблюдение устарело, панель не выполняет запросы.",
        )
    if not state["success"]:
        return КомпонентСостояния(
            "API поставщиков",
            Состояние.ОШИБКА,
            задержка_мс=state["duration_ms"],
            ошибка="Последний запрос каталога поставщика завершился ошибкой.",
            подробности=f"{outcome} {age_text}; панель не выполняет запросы.",
        )
    return КомпонентСостояния(
        "API поставщиков",
        Состояние.ОК,
        задержка_мс=state["duration_ms"],
        подробности=f"{outcome} {age_text}; это последнее наблюдение, панель не выполняет запросы.",
    )
