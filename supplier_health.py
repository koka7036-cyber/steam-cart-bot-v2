"""Безопасное локальное последнее состояние read-only API поставщика."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlsplit

from system_status import КомпонентСостояния, Состояние

_MAX_STATE_BYTES = 4096
_MAX_DURATION_MS = 120_000
_FRESHNESS_SECONDS = 15 * 60
_LEGACY_KEYS = {"version", "checked_at", "success", "duration_ms"}
_EXPECTED_KEYS = {"version", "checked_at", "success", "duration_ms", "provider_fingerprint"}
_FINGERPRINT_PATTERN = re.compile(r"[0-9a-f]{64}\Z")
_MAX_CONFIGURED_PROVIDERS = 32


def отпечаток_конфигурации_поставщика(settings: Any) -> str:
    """Вернуть отпечаток имени и endpoint без записи URL, query, credentials или пути."""
    name = getattr(settings, "имя", None)
    catalog_url = getattr(settings, "url_каталога", None)
    if not isinstance(name, str) or not name.strip() or not isinstance(catalog_url, str):
        raise ValueError("настройки поставщика заданы неверно")
    try:
        parsed = urlsplit(catalog_url)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("адрес каталога поставщика задан неверно") from exc
    if parsed.scheme.casefold() not in {"http", "https"} or not hostname:
        raise ValueError("адрес каталога поставщика задан неверно")
    authority = hostname.encode("idna").decode("ascii").casefold()
    if ":" in authority:
        authority = f"[{authority}]"
    if port is not None:
        authority = f"{authority}:{port}"
    material = (
        f"{name.strip().casefold()}\n{parsed.scheme.casefold()}\n{authority}\n{parsed.path}"
    ).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def записать_результат_каталога(
    путь: str | Path,
    *,
    успех: bool,
    длительность_мс: int,
    provider_fingerprint: str,
    время: int | None = None,
) -> None:
    """Атомарно сохранить исход, длительность и непрозрачный отпечаток конфигурации."""
    if type(успех) is not bool:
        raise ValueError("результат проверки поставщика должен быть логическим")
    if not isinstance(provider_fingerprint, str) or not _FINGERPRINT_PATTERN.fullmatch(provider_fingerprint):
        raise ValueError("отпечаток конфигурации поставщика задан неверно")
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
        "version": 2,
        "checked_at": checked_at,
        "success": успех,
        "duration_ms": длительность_мс,
        "provider_fingerprint": provider_fingerprint,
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


def записать_результат_поставщика(
    каталог: str | Path,
    settings: Any,
    *,
    успех: bool,
    длительность_мс: int,
    время: int | None = None,
) -> None:
    """Сохранить последнее наблюдение поставщика в отдельный файл по отпечатку."""
    fingerprint = отпечаток_конфигурации_поставщика(settings)
    путь = Path(каталог) / f"{fingerprint}.json"
    записать_результат_каталога(
        путь,
        успех=успех,
        длительность_мс=длительность_мс,
        provider_fingerprint=fingerprint,
        время=время,
    )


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
    if not isinstance(payload, dict):
        raise ValueError("supplier health state has invalid fields")
    if set(payload) == _LEGACY_KEYS:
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
            raise ValueError("legacy supplier health state has invalid values")
        return {**payload, "provider_fingerprint": None}
    if set(payload) != _EXPECTED_KEYS:
        raise ValueError("supplier health state has invalid fields")
    checked_at = payload["checked_at"]
    duration = payload["duration_ms"]
    if (
        type(payload["version"]) is not int
        or payload["version"] != 2
        or isinstance(checked_at, bool)
        or not isinstance(checked_at, int)
        or checked_at < 0
        or type(payload["success"]) is not bool
        or isinstance(duration, bool)
        or not isinstance(duration, int)
        or not 0 <= duration <= _MAX_DURATION_MS
        or not isinstance(payload["provider_fingerprint"], str)
        or not _FINGERPRINT_PATTERN.fullmatch(payload["provider_fingerprint"])
    ):
        raise ValueError("supplier health state has invalid values")
    return payload


def компонент_состояния_поставщика(
    путь: str | Path,
    *,
    provider_fingerprint: str | None,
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
    if provider_fingerprint is None:
        return КомпонентСостояния(
            "API поставщиков",
            Состояние.НЕИЗВЕСТНО,
            подробности="Поставщик не настроен; сетевой запрос не выполнялся.",
        )
    if not isinstance(provider_fingerprint, str) or not _FINGERPRINT_PATTERN.fullmatch(provider_fingerprint):
        provider_fingerprint = None
        return КомпонентСостояния(
            "API поставщиков",
            Состояние.НЕИЗВЕСТНО,
            подробности="Текущая конфигурация поставщика не подтверждена; сетевой запрос не выполнялся.",
        )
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
    if state["provider_fingerprint"] is None:
        return КомпонентСостояния(
            "API поставщиков",
            Состояние.НЕИЗВЕСТНО,
            подробности="Сохранённая проверка создана предыдущей версией; выполните явную проверку каталога.",
        )
    if state["provider_fingerprint"] != provider_fingerprint:
        return КомпонентСостояния(
            "API поставщиков",
            Состояние.НЕИЗВЕСТНО,
            подробности="Последнее наблюдение относится к другой конфигурации; выполните явную проверку каталога.",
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


def компоненты_состояния_поставщиков(
    каталог: str | Path,
    providers: Sequence[Any],
    *,
    сейчас: float | None = None,
    устаревание_секунд: int = _FRESHNESS_SECONDS,
) -> tuple[КомпонентСостояния, ...]:
    """Собрать независимые статусы настроенных поставщиков без сетевых вызовов.

    Имя поставщика и endpoint не записываются в storage. Порядок компонентов
    соответствует порядку настроек, чтобы не раскрывать произвольные labels.
    """
    if isinstance(providers, (str, bytes)) or not isinstance(providers, Sequence):
        raise ValueError("список поставщиков задан неверно")
    if len(providers) > _MAX_CONFIGURED_PROVIDERS:
        raise ValueError("превышено допустимое число настроенных поставщиков")
    fingerprints = [отпечаток_конфигурации_поставщика(item) for item in providers]
    if len(fingerprints) != len(set(fingerprints)):
        raise ValueError("конфигурации поставщиков не должны дублироваться")
    root = Path(каталог)
    components = []
    for index, fingerprint in enumerate(fingerprints, start=1):
        component = компонент_состояния_поставщика(
            root / f"{fingerprint}.json",
            provider_fingerprint=fingerprint,
            сейчас=сейчас,
            устаревание_секунд=устаревание_секунд,
        )
        components.append(
            КомпонентСостояния(
                f"API поставщика {index}",
                component.состояние,
                задержка_мс=component.задержка_мс,
                ошибка=component.ошибка,
                подробности=component.подробности,
            )
        )
    return tuple(components)
