"""Явная карта физических Steam-единиц к товарам локального каталога."""
from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from types import MappingProxyType

from services.steam_asset_identity import разобрать_идентификатор_единицы


_MAX_MAPPING_BYTES = 1024 * 1024
_SUPPORTED_VERSION = 1


class _ПовторныйJsonКлюч(ValueError):
    pass


def _объект_json_без_повторных_ключей(
    пары: list[tuple[str, object]],
) -> dict[str, object]:
    результат: dict[str, object] = {}
    for ключ, значение in пары:
        if ключ in результат:
            raise _ПовторныйJsonКлюч("В карте Steam найден повторяющийся ключ")
        результат[ключ] = значение
    return результат


def загрузить_карту_товаров_steam(
    путь: str | Path,
    product_ids: Iterable[str],
) -> Mapping[str, str]:
    """Загрузить только явные канонические unit ID, связанные с каталогом.

    Отсутствующий файл означает пустую карту. Названия карточек, игр и
    другие поля Steam-инвентаря не используются для вывода product ID.
    """
    if isinstance(product_ids, (str, bytes)):
        raise ValueError("Список товаров каталога должен быть набором ID")
    try:
        разрешённые_id = frozenset(product_ids)
    except TypeError:
        raise ValueError("Список товаров каталога задан некорректно") from None
    if any(not isinstance(value, str) or not value.strip() for value in разрешённые_id):
        raise ValueError("Каталог содержит некорректный product ID")

    try:
        with Path(путь).open("rb") as поток:
            данные = поток.read(_MAX_MAPPING_BYTES + 1)
    except FileNotFoundError:
        return MappingProxyType({})
    except (OSError, TypeError, ValueError):
        raise ValueError("Файл карты Steam недоступен или повреждён") from None
    if len(данные) > _MAX_MAPPING_BYTES:
        raise ValueError("Файл карты Steam слишком велик")
    try:
        документ = json.loads(
            данные.decode("utf-8"),
            object_pairs_hook=_объект_json_без_повторных_ключей,
        )
    except _ПовторныйJsonКлюч:
        raise ValueError("В карте Steam найден повторяющийся ключ") from None
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        raise ValueError("Файл карты Steam недоступен или повреждён") from None
    if not isinstance(документ, dict) or set(документ) != {"version", "unit_to_product"}:
        raise ValueError("Формат карты Steam не поддерживается")
    версия = документ["version"]
    if (
        isinstance(версия, bool)
        or not isinstance(версия, int)
        or версия != _SUPPORTED_VERSION
    ):
        raise ValueError("Версия карты Steam не поддерживается")
    соответствия = документ["unit_to_product"]
    if not isinstance(соответствия, dict):
        raise ValueError("Поле unit_to_product должно быть объектом")

    результат: dict[str, str] = {}
    for unit_id, product_id in соответствия.items():
        if not isinstance(unit_id, str) or not isinstance(product_id, str) or not product_id.strip():
            raise ValueError("Карта Steam содержит некорректную запись")
        try:
            reference = разобрать_идентификатор_единицы(unit_id)
        except (TypeError, ValueError):
            raise ValueError("Карта Steam содержит некорректный Steam unit ID") from None
        if unit_id != f"steam-card:v1:{reference.steamid64}:{reference.asset_id}":
            raise ValueError("Карта Steam содержит неканонический Steam unit ID")
        if product_id not in разрешённые_id:
            raise ValueError("Товар из карты Steam не найден в локальном каталоге")
        результат[unit_id] = product_id
    return MappingProxyType(результат)
