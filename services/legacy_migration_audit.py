"""Предварительная проверка legacy заказов FunPay и Steam inventory без записи."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import stat
from typing import Any


_ИЗВЕСТНЫЕ_СОСТОЯНИЯ = {
    "new", "awaiting_input", "input_received", "reserved", "review",
    "retry_required", "sending", "delivery_uncertain", "offer_sent",
    "offer_pending_confirmation", "completion_review", "refund_review",
    "completed", "delivered", "cancelled", "refunded", "refunded_cancelled",
}
_АКТИВНЫЕ_СОСТОЯНИЯ = {
    "awaiting_input", "input_received", "reserved", "review", "retry_required",
    "sending", "delivery_uncertain", "offer_sent", "offer_pending_confirmation",
    "completion_review", "refund_review",
}
_СОСТОЯНИЯ_БЕЗ_РЕЗЕРВА_НЕДОПУСТИМЫ = {
    "reserved", "sending", "delivery_uncertain", "offer_sent",
    "offer_pending_confirmation", "completion_review", "refund_review",
}
_СОСТОЯНИЯ_ПОЛУЧАТЕЛЯ_БЕЗ_РЕЗЕРВА = {"wrong_recipient", "recipient_unverified"}
МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА = 64 * 1024 * 1024


class ОшибкаИсточникаМиграции(ValueError):
    """Источник нельзя безопасно прочитать; детали пути не включаются в текст."""


@dataclass(frozen=True)
class МетаданныеИсточника:
    роль: str
    байтов: int
    sha256: str


@dataclass(frozen=True)
class ОтчётПредварительнойПроверки:
    """Агрегированная сводка без идентификаторов заказов, покупателей и asset ID."""

    режим: str
    готово_к_импорту: bool
    всего_заказов: int
    активных_заказов: int
    заказов_с_резервом: int
    заказов_на_ручной_проверке: int
    единиц_инвентаря: int
    препятствия: tuple[str, ...]


def _объект_json_без_дублей(пары: list[tuple[str, Any]]) -> dict[str, Any]:
    объект: dict[str, Any] = {}
    for ключ, значение in пары:
        if ключ in объект:
            raise ОшибкаИсточникаМиграции("Источник содержит повторяющиеся ключи JSON")
        объект[ключ] = значение
    return объект


def прочитать_json_источник(
    путь: str | Path, роль: str,
) -> tuple[Any, МетаданныеИсточника]:
    """Прочитать один явно заданный файл и вернуть digest именно разобранных байтов."""
    if роль not in {"orders", "inventory"}:
        raise ОшибкаИсточникаМиграции("Неизвестная роль источника")
    try:
        источник = Path(путь).expanduser()
        сведения_пути = источник.lstat()
        if stat.S_ISLNK(сведения_пути.st_mode) or not stat.S_ISREG(сведения_пути.st_mode):
            raise ОшибкаИсточникаМиграции("Источник должен быть обычным файлом")
        if сведения_пути.st_size > МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА:
            raise ОшибкаИсточникаМиграции("Источник превышает допустимый размер")
        with источник.open("rb") as файл:
            до = os.fstat(файл.fileno())
            if not stat.S_ISREG(до.st_mode) or до.st_size > МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА:
                raise ОшибкаИсточникаМиграции("Источник изменился или превышает допустимый размер")
            if (
                сведения_пути.st_dev,
                сведения_пути.st_ino,
                сведения_пути.st_size,
                сведения_пути.st_mtime_ns,
            ) != (до.st_dev, до.st_ino, до.st_size, до.st_mtime_ns):
                raise ОшибкаИсточникаМиграции("Источник заменён перед чтением")
            содержимое = файл.read(МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА + 1)
            после = os.fstat(файл.fileno())
        if len(содержимое) > МАКСИМАЛЬНЫЙ_РАЗМЕР_ИСТОЧНИКА:
            raise ОшибкаИсточникаМиграции("Источник превышает допустимый размер")
        if (до.st_size, до.st_mtime_ns, до.st_ino) != (после.st_size, после.st_mtime_ns, после.st_ino):
            raise ОшибкаИсточникаМиграции("Источник изменился во время чтения")
        текст = содержимое.decode("utf-8-sig")
        документ = json.loads(текст, object_pairs_hook=_объект_json_без_дублей)
    except ОшибкаИсточникаМиграции:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError, ValueError):
        raise ОшибкаИсточникаМиграции("Источник недоступен или имеет неверный формат") from None
    метаданные = МетаданныеИсточника(
        роль=роль,
        байтов=len(содержимое),
        sha256=hashlib.sha256(содержимое).hexdigest(),
    )
    return документ, метаданные


def _идентификатор_актива(значение: Any) -> str | None:
    if isinstance(значение, bool) or not isinstance(значение, (str, int)):
        return None
    нормализовано = str(значение)
    if not нормализовано or not нормализовано.isascii() or not нормализовано.isdigit():
        return None
    return нормализовано


def _список_активов(значения: Any) -> tuple[str, ...] | None:
    if not isinstance(значения, list) or not значения:
        return None
    нормализованные = tuple(_идентификатор_актива(значение) for значение in значения)
    if any(значение is None for значение in нормализованные) or len(set(нормализованные)) != len(нормализованные):
        return None
    return tuple(значение for значение in нормализованные if значение is not None)


def проверить_структуры(заказы: object, инвентарь: object) -> ОтчётПредварительнойПроверки:
    """Проверить минимальные legacy инварианты без записи и импорта.

    Результат никогда не разрешает переключение: эта версия не создаёт SQLite
    записи и не может подтвердить связь площадочного заказа с товаром.
    """
    препятствия: list[str] = []

    if not isinstance(заказы, Mapping) or not isinstance(заказы.get("orders"), Mapping):
        ledger_orders: Mapping[str, Any] = {}
        consumed_source: Any = None
        препятствия.append("неподдерживаемая_структура_ledger")
    else:
        ledger_orders = заказы["orders"]
        consumed_source = заказы.get("consumed_asset_ids", [])

    всего = len(ledger_orders)
    активных = 0
    с_резервом = 0
    ручная_проверка = 0
    резервы: set[str] = set()
    списанные_единицы: set[str] = set()
    id_инвентаря: set[str] = set()
    единиц_по_содержимому = 0

    def добавить_списанные_единицы(значения: Any) -> None:
        if not isinstance(значения, list):
            препятствия.append("повреждённый_список_списанных_единиц")
            return
        локальные_единицы: set[str] = set()
        for значение in значения:
            id_актива = _идентификатор_актива(значение)
            if id_актива is None:
                препятствия.append("некорректный_asset_id")
                continue
            if id_актива in локальные_единицы:
                препятствия.append("дубликат_asset_id")
            локальные_единицы.add(id_актива)
            списанные_единицы.add(id_актива)

    if consumed_source is not None:
        добавить_списанные_единицы(consumed_source)
    elif isinstance(заказы, Mapping) and isinstance(заказы.get("orders"), Mapping) and "consumed_asset_ids" in заказы:
        препятствия.append("повреждённый_список_списанных_единиц")

    for запись in ledger_orders.values():
        if not isinstance(запись, Mapping):
            препятствия.append("повреждённая_запись_заказа")
            continue
        состояние = запись.get("status")
        if not isinstance(состояние, str) or состояние not in _ИЗВЕСТНЫЕ_СОСТОЯНИЯ:
            препятствия.append("неизвестное_состояние_заказа")
            continue
        if состояние in _АКТИВНЫЕ_СОСТОЯНИЯ:
            активных += 1
        if состояние in {"review", "refund_review", "delivery_uncertain", "completion_review"}:
            ручная_проверка += 1

        if "consumed_asset_ids" in запись:
            добавить_списанные_единицы(запись.get("consumed_asset_ids"))

        резерв = запись.get("reservation")
        if резерв is None:
            if состояние in _СОСТОЯНИЯ_БЕЗ_РЕЗЕРВА_НЕДОПУСТИМЫ or (
                состояние == "review"
                and запись.get("manual_review_reason") in _СОСТОЯНИЯ_ПОЛУЧАТЕЛЯ_БЕЗ_РЕЗЕРВА
            ):
                препятствия.append("активный_заказ_без_резерва")
            continue
        if not isinstance(резерв, Mapping):
            препятствия.append("повреждённая_структура_резерва")
            continue
        id_активов = _список_активов(резерв.get("asset_ids"))
        if id_активов is None:
            препятствия.append("некорректный_asset_id")
            continue
        с_резервом += 1
        for id_актива in id_активов:
            if id_актива in резервы:
                препятствия.append("конфликт_резервов_или_списаний")
            резервы.add(id_актива)

    if not isinstance(инвентарь, Mapping) or not isinstance(инвентарь.get("games"), Mapping):
        препятствия.append("неподдерживаемая_структура_инвентаря")
    else:
        for cards in инвентарь["games"].values():
            if not isinstance(cards, Mapping):
                препятствия.append("повреждённая_структура_инвентаря")
                continue
            for values in cards.values():
                if not isinstance(values, list):
                    препятствия.append("повреждённая_структура_инвентаря")
                    continue
                for значение in values:
                    единиц_по_содержимому += 1
                    id_актива = _идентификатор_актива(значение)
                    if id_актива is None:
                        препятствия.append("некорректный_asset_id")
                        continue
                    if id_актива in id_инвентаря:
                        препятствия.append("дубликат_asset_id")
                    id_инвентаря.add(id_актива)
        счётчик_инвентаря = инвентарь.get("total_cards")
        if (
            isinstance(счётчик_инвентаря, bool)
            or not isinstance(счётчик_инвентаря, int)
            or счётчик_инвентаря < 0
            or счётчик_инвентаря != единиц_по_содержимому
        ):
            препятствия.append("счётчик_инвентаря_не_совпадает")

    if резервы & списанные_единицы:
        препятствия.append("конфликт_резервов_или_списаний")
    if резервы - id_инвентаря:
        препятствия.append("резерв_не_сверен_с_инвентарём")
    if списанные_единицы & id_инвентаря:
        препятствия.append("списанная_единица_присутствует_в_инвентаре")
    if всего:
        препятствия.append("идентичность_заказа_и_товара_не_подтверждена")

    # Это диагностическая стадия; даже идеальные входы не создают импортируемую БД.
    препятствия.extend(("источник_ledger_не_подтверждён", "live_steam_inventory_не_сверен"))
    препятствия.append("импорт_в_sqlite_не_реализован")
    return ОтчётПредварительнойПроверки(
        режим="только_проверка",
        готово_к_импорту=False,
        всего_заказов=всего,
        активных_заказов=активных,
        заказов_с_резервом=с_резервом,
        заказов_на_ручной_проверке=ручная_проверка,
        единиц_инвентаря=len(id_инвентаря),
        препятствия=tuple(dict.fromkeys(препятствия)),
    )
