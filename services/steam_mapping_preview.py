"""Сводка явных привязок Steam по локальному снимку без сетевых запросов."""
from __future__ import annotations

import json
import math
from pathlib import Path
import stat

from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_product_mapping import загрузить_карту_товаров_steam

_LIMIT = 8 * 1024 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющийся ключ")
        result[key] = value
    return result


def _signature(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError("Недопустимый файл")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def прочитать_состояние_карты_steam(cache_path, mapping_path, products):
    """Считает уникальные единицы владельца из локального кэша и явной карты.

    products содержит ID каталога или объекты Product. «вне_снимка» считает
    записи карты других владельцев и отсутствующие в этом снимке единицы.
    Отсутствующие файлы различаются; повреждённые данные дают неизвестные
    количества. Результат не подтверждает свежесть, передачу или правильность
    операторской привязки и никогда не содержит идентификаторов.
    """
    def result(state, cards=None, mapped=None, unmapped=None, outside=None):
        return {"состояние": state, "карточек": cards, "привязано": mapped,
                "без_привязки": unmapped, "вне_снимка": outside}

    try:
        cache, mapping = Path(cache_path), Path(mapping_path)
        try:
            signature = _signature(cache)
        except FileNotFoundError:
            return result("нет_снимка")
        if signature[2] > _LIMIT:
            raise ValueError("Снимок слишком велик")
        with cache.open("rb") as stream:
            raw = stream.read(_LIMIT + 1)
        if len(raw) > _LIMIT or signature != _signature(cache):
            raise ValueError("Снимок изменился")
        snapshot = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("games"), dict):
            raise ValueError("Некорректный снимок")
        updated = snapshot.get("updated_at")
        if (isinstance(updated, bool) or not isinstance(updated, (int, float))
                or not math.isfinite(updated) or updated < 0):
            raise ValueError("Некорректное время снимка")
        owner = snapshot.get("steamid64")
        if not isinstance(owner, str):
            raise ValueError("Нет владельца")
        owner_unit = сформировать_идентификатор_единицы(owner, "1")
        if owner_unit.split(":")[2] != owner:
            raise ValueError("Неканонический владелец")
        units = set()
        for cards in snapshot["games"].values():
            if not isinstance(cards, dict):
                raise ValueError("Некорректная группа")
            for assets in cards.values():
                if not isinstance(assets, list):
                    raise ValueError("Некорректный список")
                for asset in assets:
                    if not isinstance(asset, str):
                        raise ValueError("Некорректный актив")
                    unit = сформировать_идентификатор_единицы(owner, asset)
                    if unit.rsplit(":", 1)[1] != asset or unit in units:
                        raise ValueError("Повторный или некорректный актив")
                    units.add(unit)
        total = snapshot.get("total_cards")
        if isinstance(total, bool) or not isinstance(total, int) or total != len(units):
            raise ValueError("Некорректное количество")
        if isinstance(products, (str, bytes)):
            raise ValueError("Некорректный каталог")
        product_ids = tuple(p if isinstance(p, str) else p.product_id for p in products)
        try:
            map_signature = _signature(mapping)
        except FileNotFoundError:
            return result("нет_карты", len(units), 0, len(units), 0)
        explicit = загрузить_карту_товаров_steam(mapping, product_ids)
        if map_signature != _signature(mapping) or signature != _signature(cache):
            raise ValueError("Файлы изменились")
        matched = len(units.intersection(explicit))
        return result("готово", len(units), matched, len(units) - matched, len(explicit) - matched)
    except (OSError, ValueError, TypeError, AttributeError, UnicodeError, RecursionError, OverflowError):
        return result("не_подтверждено")
