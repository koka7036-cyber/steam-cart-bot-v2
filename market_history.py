"""Безопасное локальное хранилище истории рыночных снимков."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from decimal import InvalidOperation
from pathlib import Path

from market_model import ИсторияРынка, РыночноеПредложение, СнимокРынка, собрать_снимок_рынка

MAX_MARKET_HISTORY_BYTES = 16 * 1024 * 1024


def _read_history_json(path: Path):
    try:
        with path.open("rb") as handle:
            contents = handle.read(MAX_MARKET_HISTORY_BYTES + 1)
    except OSError as exc:
        raise ValueError("история рынка повреждена; запись остановлена") from exc
    if len(contents) > MAX_MARKET_HISTORY_BYTES:
        raise ValueError("история рынка повреждена; запись остановлена")

    def reject_duplicate_json_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate market history JSON key")
            result[key] = value
        return result

    try:
        return json.loads(
            contents.decode("utf-8"), object_pairs_hook=reject_duplicate_json_keys
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("история рынка повреждена; запись остановлена") from exc


@dataclass(frozen=True)
class ЗаписьИсторииРынка:
    timestamp: float
    snapshot: СнимокРынка


def _timestamp(value: object) -> float:
    if isinstance(value, bool):
        raise ValueError("timestamp должен быть положительным конечным числом")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("timestamp должен быть числом") from None
    if result <= 0 or result != result or result in (float("inf"), float("-inf")):
        raise ValueError("timestamp должен быть положительным конечным числом")
    return result


def _serialize(entry: ЗаписьИсторииРынка) -> dict:
    return {"timestamp": _timestamp(entry.timestamp), "product_id": entry.snapshot.идентификатор_товара, "offers": [
        {"source": p.источник, "offer_id": p.идентификатор_предложения, "product_id": p.идентификатор_товара, "price": str(p.цена), "currency": p.валюта, "quantity": p.количество, "seller": p.продавец, "rating": None if p.рейтинг is None else str(p.рейтинг)}
        for p in entry.snapshot.предложения
    ]}


def _deserialize(raw: object) -> ЗаписьИсторииРынка:
    if not isinstance(raw, dict) or not isinstance(raw.get("offers"), list):
        raise ValueError("повреждённая запись истории рынка")
    product = raw.get("product_id")
    offers = []
    for item in raw["offers"]:
        if not isinstance(item, dict):
            raise ValueError("повреждённое предложение в истории рынка")
        offers.append(РыночноеПредложение(item["source"], item["offer_id"], item["product_id"], item["price"], item["currency"], item.get("quantity", 1), item.get("seller", ""), item.get("rating")))
    return ЗаписьИсторииРынка(_timestamp(raw.get("timestamp")), собрать_снимок_рынка(product, offers))


def загрузить_всю_историю_рынка(путь: str | Path) -> tuple[ЗаписьИсторииРынка, ...]:
    """Загрузить ограниченный файл истории один раз для агрегированной read-only панели."""
    path = Path(путь)
    if not path.exists():
        return ()
    try:
        raw = _read_history_json(path)
        entries = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(entries, list):
            raise ValueError("некорректная структура истории рынка")
        return tuple(_deserialize(item) for item in entries)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise ValueError("история рынка повреждена; запись остановлена") from exc


def загрузить_записи_истории(путь: str | Path, товар: str) -> tuple[ЗаписьИсторииРынка, ...] | None:
    filtered = tuple(
        item for item in загрузить_всю_историю_рынка(путь)
        if item.snapshot.идентификатор_товара == товар.strip()
    )
    return filtered or None


def загрузить_историю(путь: str | Path, товар: str) -> ИсторияРынка | None:
    records = загрузить_записи_истории(путь, товар)
    return ИсторияРынка(tuple(item.snapshot for item in records)) if records else None


def сохранить_снимок(путь: str | Path, entry: ЗаписьИсторииРынка, максимум: int = 1000) -> ИсторияРынка:
    if not isinstance(максимум, int) or isinstance(максимум, bool) or максимум < 1:
        raise ValueError("максимум должен быть положительным целым числом")
    path = Path(путь)
    existing: list[ЗаписьИсторииРынка] = []
    if path.exists():
        raw = _read_history_json(path)
        if not isinstance(raw, dict) or not isinstance(raw.get("entries"), list):
            raise ValueError("история рынка повреждена; запись остановлена")
        existing = [_deserialize(item) for item in raw["entries"]]
    all_entries = (existing + [entry])[-максимум:]
    payload = {"entries": [_serialize(item) for item in all_entries]}
    encoder = json.JSONEncoder(ensure_ascii=False, indent=2)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent), text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            size = 0
            for chunk in encoder.iterencode(payload):
                size += len(chunk.encode("utf-8"))
                if size > MAX_MARKET_HISTORY_BYTES:
                    raise ValueError("история рынка превышает допустимый размер; запись остановлена")
                handle.write(chunk)
            if size + 1 > MAX_MARKET_HISTORY_BYTES:
                raise ValueError("история рынка превышает допустимый размер; запись остановлена")
            handle.write("\n")
        os.replace(temp_name, path)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
    history = [item.snapshot for item in all_entries if item.snapshot.идентификатор_товара == entry.snapshot.идентификатор_товара]
    return ИсторияРынка(tuple(history))
