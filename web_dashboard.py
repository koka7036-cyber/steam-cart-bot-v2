"""Безопасная локальная read-only панель состояния магазина."""
from __future__ import annotations

import base64
import hashlib
import html
import hmac
from html.parser import HTMLParser
import json
import os
import re
import secrets
import threading
import unicodedata
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Mapping
from urllib.parse import parse_qs, urlsplit
from services.supplier_catalog_staging import LittleFoxRequiresQuote, StagingConflict
from services.steam_profile_snapshot_source import НеподтверждённаяПривязкаSteam
from services import steam_profile_import as импорт_steam
from services.steam_profile_drafts import DraftConflict, DraftInputError, DraftStorageError
from services.steam_account_metadata import КонфликтМетокSteam, версия_меток_steam
from services.steam_funpay_history import (
    ДОПУСТИМАЯ_СВЕРКА, ДОПУСТИМЫЕ_ПРИЧИНЫ, ДОПУСТИМЫЕ_СОСТОЯНИЯ, МАКСИМУМ_КАРТ,
    ОТМЕТКИ_БЕЗ_ДАТЫ, ОТМЕТКИ_С_ДАТОЙ, ПРИЧИНЫ_БЕЗ_ПРИВЯЗКИ,
    ЗаписьЖурналаFunPay, СнимокЖурналаFunPay,
)
from supplier_http import SupplierBalanceRateLimit

from plugin_preview import build_installed_plugin_catalog, build_plugin_catalog
from financial_preview import build_financial_dashboard_period_snapshot
from financial_expenses import attach_store_expenses
from inventory_turnover import build_inventory_turnover
from decimal_limits import is_within_monetary_range
from product_model import Product
from product_catalog import catalog_activity
from services.digital_marketplace_binding import ПодтверждённаяПокупка, проецировать_цифровую_покупку
from services.digital_binding_editor import BindingConflict, BindingBusy, BindingInputError, BindingStorageError
from services.digital_review_staging import ReviewConflict
from product_faq import preview_product_faq
from buyer_consultant import BuyerAnswer, BuyerKnowledge, preview_buyer_answer, suggest_buyer_answer, recommend_catalog_product
from services.buyer_faq_staging import FaqConflict
from admin_assistant import (
    ответ_администратору, сформировать_отчёт_администратора, уточнить_отчёт_локальной_моделью,
)
from local_ai import SelectionProvider
from listing_preview import build_listing_preview
from listing_snapshots import ListingSnapshot, reconcile_listing_preview
from services.listing_rules import MissingListingRules, RuleConflict, prepare_mapped_listings
from services.sqlite_trading_read_model import (
    ОшибкаЧтенияСводкиСклада,
    ОстаткиТовараЯдра,
    ЗаписьИсторииСклада,
    ЗаписьИсторииПрофиляSteam,
    ЗаписьИсторииЗаказа,
    ЗаписьСнимкаЗаказа,
)
from services.asf_read_only_client import safe_asf_farming_games, safe_asf_plugin_field, valid_asf_instance_version
from system_status import СнимокСостояния
from services.trading_core import СостояниеЗаказа
from scripts import update_signatures


_TOKEN_MIN_LENGTH = 32
_MAX_PLUGIN_IMPORT_BODY = 14_500_000
_MAX_SUPPLIER_COMPARISON_CHARS = 3500
_MAX_ORDERS_PER_RESPONSE = 100
_MAX_INVENTORY_PRODUCTS_PER_RESPONSE = 100
_MAX_MARKET_PRODUCTS_PER_RESPONSE = 100
_MAX_STEAM_ACCOUNTS_PER_RESPONSE = 100
_SteamHoldSource = Callable[[tuple[str, ...]], dict[str, dict[str, int]] | None]
_STEAM_HOLD_FIELDS = ("резервов", "карточек", "на_проверке", "неизвестных_выдач")
_RECONCILIATION_FIELDS = (
    "карт_в_снимке", "в_резерве", "на_проверке", "не_найдено_в_резерве", "не_найдено_на_проверке",
)
_MAX_PLAYEROK_CHATS_PER_RESPONSE = 24
_MAX_PLAYEROK_MESSAGES_PER_RESPONSE = 24
_DOTNET_RUNTIME_VERSION = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\Z")
_ASF_LOG_CHANGED_AT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
_ASF_LOG_VERSION = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){2,3}")
_ASF_LOG_EXCEPTIONS = {
    "ReflectionTypeLoadException", "TypeLoadException", "FileNotFoundException",
    "FileLoadException", "BadImageFormatException",
}
_ASF_LOG_PLUGINS = {
    "ASFEnhance", "ASFFreeGames", "FreePackages", "ASFAchievementManager",
    "FreeGamesClaimer", "AchievementUnlocker",
}
_ASF_LOG_SUMMARIES = {
    "интерфейс_ibotcommand2_недоступен": "При инициализации плагинов журнал указывает на недоступный интерфейс IBotCommand2. Проверьте совместимость сборок плагинов с версией ASF.",
    "dotnet_не_найден": "В журнале запуска ASF есть сообщение об отсутствии совместимой среды .NET.",
    "ошибка_загрузки_типов": "В последнем журнале есть ошибка загрузки типов при инициализации плагинов. Это не подтверждает, что ASF работает сейчас.",
    "достигнута_регистрация_ботов": "Последний журнал достиг регистрации ботов. Это не подтверждает, что ASF работает сейчас или что Steam-вход успешен.",
    "инициализация_глобальной_базы": "Последняя запись журнала показывает начало инициализации глобальной базы ASF. Это не доказывает, что запуск продолжается или что ASF зависла; сверьте время файла со свежим журналом.",
    "ошибка_запуска": "В последнем журнале найден распознаваемый признак ошибки запуска ASF. Текущий статус не проверялся.",
    "недостаточно_сведений": "В последнем журнале не найдены распознаваемые признаки запуска ASF.",
    "журнал_не_найден": "Файл последнего журнала ASF не найден в стандартном каталоге.",
    "журнал_недоступен": "Последний журнал ASF недоступен для безопасного чтения.",
    "журнал_слишком_большой": "В последнем 1 МиБ журнала ASF не найдено начало запуска.",
    "небезопасный_файл": "Файл последнего журнала ASF не прошёл проверку безопасности.",
    "демо_недоступно": "В демо режиме системные файлы не читаются; проверка журнала недоступна.",
}


def _json_unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторяющееся поле JSON")
        result[key] = value
    return result


_ASF_LOG_STAGES = {
    "интерфейс_ibotcommand2_недоступен": "Инициализация плагинов",
    "dotnet_не_найден": "Запуск среды .NET",
    "ошибка_загрузки_типов": "Инициализация плагинов",
    "достигнута_регистрация_ботов": "Регистрация ботов",
    "инициализация_глобальной_базы": "Инициализация базы ASF",
}
_MARKET_ROW_FIELDS = {
    "товар_id", "название", "цена_продажи", "валюта_продажи", "статус",
    "минимальная_цена", "валюта_рынка", "предложений", "доступно",
    "позиция_цены", "направление", "снимок_utc",
}
_PRICING_ROW_FIELDS = {
    "товар_id", "название", "валюта", "цена_сейчас", "себестоимость_сценария",
    "минимальная_цена", "минимум_рынка", "валюта_рынка", "предложенная_цена",
    "прибыль_после_комиссии", "изменение_процентов", "статус", "причина", "снимок_utc",
}


def _допустимое_десятичное_значение(value: object) -> bool:
    """Проверить ограниченное ASCII-десятичное число за линейное время."""
    if not isinstance(value, str) or not value or len(value) > 64:
        return False
    целая_часть, разделитель, дробная_часть = value.partition(".")
    if not целая_часть.isascii() or not целая_часть.isdecimal():
        return False
    return not разделитель or (
        bool(дробная_часть)
        and дробная_часть.isascii()
        and дробная_часть.isdecimal()
    )


class _ТекстовыйРендерер(HTMLParser):
    """Преобразовать доверенный HTML-предпросмотр в безопасный обычный текст."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)


def _только_текст(value: str) -> str:
    parser = _ТекстовыйРендерер()
    parser.feed(value)
    parser.close()
    return "".join(parser.parts)




_FUNPAY_SALE_LABELS = {"paid": "Оплачен", "closed": "Закрыт", "refunded": "Возврат"}


def _страница_продаж_funpay(payload: Any, cursor: str | None) -> dict[str, Any]:
    """Ограничить страницу истории разрешёнными полями без данных покупателя."""
    if not isinstance(payload, dict):
        raise ValueError("Некорректная страница FunPay")
    rows = payload.get("заказы")
    more = payload.get("есть_ещё")
    next_cursor = payload.get("следующий_курсор")
    if (
        not isinstance(rows, list) or len(rows) > 100 or type(more) is not bool
        or (more and (not rows or not isinstance(next_cursor, str)
                      or not re.fullmatch(r"[A-Z0-9]{4,24}", next_cursor) or next_cursor == cursor))
        or (not more and next_cursor is not None)
    ):
        raise ValueError("Некорректная пагинация FunPay")
    result, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Некорректная продажа FunPay")
        order_id, status = row.get("заказ_id"), row.get("статус")
        date, amount, currency = row.get("дата"), row.get("сумма"), row.get("валюта")
        if (
            not isinstance(order_id, str) or not re.fullmatch(r"[A-Z0-9]{4,24}", order_id)
            or order_id in seen or not isinstance(status, str) or status not in _FUNPAY_SALE_LABELS
            or not isinstance(date, str) or not date.strip() or len(date) > 64
            or any(ord(char) < 32 or 0x7F <= ord(char) <= 0x9F or 0xD800 <= ord(char) <= 0xDFFF
                   or char in "\u2028\u2029" for char in date)
            or not isinstance(amount, str) or not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,2})?", amount)
            or currency not in ("RUB", "USD", "EUR", "UAH")
        ):
            raise ValueError("Некорректные поля продажи FunPay")
        seen.add(order_id)
        result.append({"заказ_id": order_id, "статус": status, "название_статуса": _FUNPAY_SALE_LABELS[status],
                       "дата": date, "сумма": amount, "валюта": currency})
    return {"заказы": result, "есть_ещё": more, "следующий_курсор": next_cursor}


def _демо_продажи_funpay(cursor: str | None) -> dict[str, Any]:
    """Синтетическая история, не обращающаяся к сети и локальным заказам."""
    if cursor not in (None, "DEMO0001"):
        raise ValueError("Некорректный демонстрационный курсор")
    entries = [
        {"заказ_id": f"DEMO{1000 - index:04d}", "статус": ("paid", "closed", "refunded")[index % 3],
         "дата": "24.12.2026 10:00", "сумма": str(150 + index * 10) + ".00", "валюта": "RUB"}
        for index in range(25)
    ]
    return {"заказы": entries[:24] if cursor is None else entries[24:],
            "есть_ещё": cursor is None, "следующий_курсор": "DEMO0001" if cursor is None else None}


def _страница_продаж_playerok(payload: Any, limit: int, cursor: str | None) -> dict[str, Any]:
    """Проверить и сократить ответ до разрешённых полей истории."""
    from services.playerok_deal_history import _STATUS_LABELS, _cursor, _date, _id

    if not isinstance(payload, dict):
        raise ValueError("Некорректная страница продаж")
    rows = payload.get("сделки")
    more = payload.get("есть_ещё")
    next_cursor = payload.get("следующий_курсор")
    if (
        not isinstance(rows, list) or len(rows) > limit or type(more) is not bool
        or (more and (not rows or not _cursor(next_cursor) or next_cursor == cursor))
        or (not more and next_cursor is not None)
    ):
        raise ValueError("Некорректная пагинация продаж")
    result = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Некорректная продажа")
        deal_id, item_id, status = row.get("сделка_id"), row.get("лот_id"), row.get("статус")
        problem = row.get("спор")
        created, finished = row.get("создана"), row.get("завершена")
        if (
            not _id(deal_id) or not _id(item_id) or deal_id in seen
            or not isinstance(status, str) or status not in _STATUS_LABELS
            or (problem is not None and type(problem) is not bool)
            or (created is not None and _date(created) is None)
            or (finished is not None and _date(finished) is None)
        ):
            raise ValueError("Некорректные поля продажи")
        seen.add(deal_id)
        result.append({
            "сделка_id": deal_id, "лот_id": item_id, "статус": status,
            "название_статуса": _STATUS_LABELS[status], "спор": problem,
            "создана": _date(created), "завершена": _date(finished),
        })
    return {"сделки": result, "есть_ещё": more, "следующий_курсор": next_cursor}


def _демо_продажи_playerok(cursor: str | None, limit: int) -> dict[str, Any]:
    """Синтетическая история, независимая от сети и локальных данных."""
    from services.playerok_deal_history import _STATUS_LABELS

    if cursor is None:
        start = 0
    elif re.fullmatch(r"demo-([1-9]|1[0-9]|2[0-4])", cursor):
        start = int(cursor.removeprefix("demo-"))
    else:
        raise ValueError("Некорректный демонстрационный курсор")
    entries = [
        ("DEMO-1003", "DEMO-301", "PAID", False, "2026-12-03T10:00:00"),
        ("DEMO-1002", "DEMO-302", "CONFIRMED", False, "2026-12-02T10:00:00"),
        ("DEMO-1001", "DEMO-301", "ROLLED_BACK", True, "2026-12-01T10:00:00"),
    ]
    entries.extend(
        (f"DEMO-{1000 - i}", f"DEMO-{310 + i % 4}", "CONFIRMED", False,
         "2026-11-30T10:00:00") for i in range(22)
    )
    end = min(start + limit, len(entries))
    rows = [
        {"сделка_id": deal, "лот_id": item, "статус": status,
         "название_статуса": _STATUS_LABELS[status], "спор": problem,
         "создана": created, "завершена": None}
        for deal, item, status, problem, created in entries[start:end]
    ]
    return {"сделки": rows, "есть_ещё": end < len(entries),
            "следующий_курсор": f"demo-{end}" if end < len(entries) else None}


def _снимок_входящих_playerok(payload: Any, view: str) -> dict[str, Any]:
    collection_name = "чаты" if view == "чаты" else "сообщения"
    limit = _MAX_PLAYEROK_CHATS_PER_RESPONSE if view == "чаты" else _MAX_PLAYEROK_MESSAGES_PER_RESPONSE
    if not isinstance(payload, dict) or set(payload) != {collection_name}:
        raise ValueError("Источник Playerok вернул неподтверждённый ответ")
    rows = payload[collection_name]
    if not isinstance(rows, (tuple, list)) or len(rows) > limit:
        raise ValueError("Источник Playerok вернул недопустимое число записей")

    def field_text(row: dict[str, Any], key: str, max_length: int, *, required: bool = False) -> str:
        value = row.get(key)
        if not isinstance(value, str) or (required and not value.strip()):
            raise ValueError("Источник Playerok вернул некорректный текст")
        if len(value) > max_length or any(ord(char) < 32 and char not in "\r\n\t" for char in value):
            raise ValueError("Источник Playerok вернул слишком длинный текст")
        return _только_текст(value)[:max_length].strip()

    result: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Источник Playerok вернул некорректную запись")
        if view == "чаты":
            chat_id = field_text(row, "чат_id", 256, required=True)
            unread = row.get("непрочитано")
            if type(unread) is not int or unread < 0:
                raise ValueError("Источник Playerok вернул некорректный счётчик")
            result.append({
                "чат_id": chat_id,
                "заголовок": field_text(row, "заголовок", 128),
                "предпросмотр": field_text(row, "предпросмотр", 300),
                "непрочитано": unread,
                "дата": field_text(row, "дата", 64),
            })
        else:
            result.append({
                "сообщение_id": field_text(row, "сообщение_id", 256, required=True),
                "отправитель": field_text(row, "отправитель", 128),
                "текст": field_text(row, "текст", 2000),
                "дата": field_text(row, "дата", 64),
            })
    return {collection_name: result}


def _снимок_чата_funpay(payload: Any, chat_id: str) -> dict[str, Any]:
    """Проверить идентичность чата и вернуть только поля для просмотра."""
    if (not isinstance(payload, dict) or set(payload) != {"чат_id", "сообщения"}
            or payload["чат_id"] != chat_id):
        raise ValueError("Источник FunPay вернул другой чат")
    rows = payload["сообщения"]
    fields = {"сообщение_id", "отправитель", "текст", "дата"}
    if (not isinstance(rows, (tuple, list)) or len(rows) > _MAX_PLAYEROK_MESSAGES_PER_RESPONSE
            or any(not isinstance(row, dict) or set(row) != fields for row in rows)):
        raise ValueError("Источник FunPay вернул неподтверждённые сообщения")
    sanitized = _снимок_входящих_playerok({"сообщения": rows}, "сообщения")["сообщения"]
    ids = [row["сообщение_id"] for row in sanitized]
    if len(set(ids)) != len(ids):
        raise ValueError("Источник FunPay вернул повторные сообщения")
    return {"чат_id": chat_id, "сообщения": sanitized}


def _снимок_индекса_чатов_funpay(payload: Any) -> dict[str, Any]:
    """Проверить ограниченный индекс локальных заказов перед показом."""
    if (not isinstance(payload, dict) or set(payload) != {"источник", "чаты"}
            or payload["источник"] not in ("нет_файла", "локальный_журнал")
            or not isinstance(payload["чаты"], (list, tuple)) or len(payload["чаты"]) > 24
            or (payload["источник"] == "нет_файла" and payload["чаты"])):
        raise ValueError("Индекс FunPay не подтверждён")
    chats, seen_chats, seen_orders = [], set(), set()
    for row in payload["чаты"]:
        if not isinstance(row, dict) or set(row) != {"чат_id", "заказы", "число_заказов", "изменено"}:
            raise ValueError("Некорректная запись индекса FunPay")
        chat_id, orders, count, updated = (row["чат_id"], row["заказы"], row["число_заказов"], row["изменено"])
        if (not isinstance(chat_id, str) or not re.fullmatch(r"[1-9][0-9]{0,14}", chat_id)
                or chat_id in seen_chats or not isinstance(orders, (list, tuple))
                or not 1 <= len(orders) <= 20 or type(count) is not int or count < len(orders)
                or count > 1000000 or (updated is not None and
                    (type(updated) is not int or not 1 <= updated <= 9999999999))):
            raise ValueError("Некорректная запись индекса FunPay")
        for order in orders:
            if (not isinstance(order, str) or not re.fullmatch(r"[A-Z0-9]{4,24}", order, re.ASCII)
                    or order in seen_orders):
                raise ValueError("Некорректный номер заказа FunPay")
            seen_orders.add(order)
        seen_chats.add(chat_id)
        chats.append({"чат_id": chat_id, "заказы": list(orders), "число_заказов": count, "изменено": updated})
    return {"источник": payload["источник"], "чаты": chats}


def _метки_обмена_steam(counts, cards, total, limited) -> dict[str, int] | None:
    """Сверить итог полного снимка с отображаемыми строками."""
    keys = {True: "обмениваемые", False: "необмениваемые", None: "нет_данных"}
    shown = dict.fromkeys(keys.values(), 0)
    for row in cards:
        shown[keys[row.get("обменивается")]] += row["количество"]
    visible = sum(shown.values())
    if visible > total or (not limited and visible != total):
        raise ValueError("Число карточек в таблице не соответствует снимку")
    if counts is None:
        return None if limited else shown
    if (not isinstance(counts, dict) or set(counts) != set(shown)
            or any(type(counts[key]) is not int or counts[key] < lower for key, lower in shown.items())
            or sum(counts.values()) != total or (not limited and counts != shown)):
        raise ValueError("Итог по ограничениям обмена не соответствует снимку")
    return {key: counts[key] for key in shown}


def _ответ_инвентаря_steam(payload: dict) -> bytes:
    """Сокращать только таблицу до границы целой строки, сохраняя проверенные итоги."""
    def encode(data):
        return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    limit = 256 * 1024
    body = encode(payload)
    if len(body) <= limit:
        return body
    preview = {**payload, "список_обрезан": True, "карточки": []}
    remaining = limit - len(encode(preview))
    for index, card in enumerate(payload["карточки"]):
        remaining -= len(encode(card)) + (1 if index else 0)
        if remaining < 0:
            break
        preview["карточки"].append(card)
    if not preview["карточки"]:
        raise ValueError("Сводка снимка слишком большая")
    return encode(preview)


def _итог_истории_профиля_steam(events, *, attempts: bool = False) -> dict[str, Any]:
    if (not isinstance(events, tuple) or len(events) > 51
            or any(not isinstance(item, ЗаписьИсторииПрофиляSteam) or (item.обмен is not None) != attempts
                   for item in events)):
        raise ValueError("История профиля недоступна")
    return {
        "сокращено": len(events) > 50,
        "операции": [
            {"дата_время": event.дата_время,
             **({"обмен": event.обмен} if attempts else {"действие": event.действие}),
             "количество": event.количество, "состояние": event.состояние}
            for event in events[:50]
        ],
    }


def _верная_отметка_funpay(row: ЗаписьЖурналаFunPay, modified: int | None) -> bool:
    if row.отметка in ОТМЕТКИ_БЕЗ_ДАТЫ:
        return row.проверено is None and (row.отметка == "Нет отметки" or row.проверка)
    if (row.отметка not in ОТМЕТКИ_С_ДАТОЙ or type(row.проверено) is not int
            or not row.время or not modified or not row.время <= row.проверено <= modified
            or any(reason in row.причины for reason in ПРИЧИНЫ_БЕЗ_ПРИВЯЗКИ)):
        return False
    return row.состояние == "Завершено" or (
        row.отметка == "Отмечено принятие" and row.проверка
        and row.состояние in {"Исход неизвестен", "Проверка завершения"}
    )


def _страница_журнала_funpay(snapshot: СнимокЖурналаFunPay, review: bool, offset: int) -> dict[str, Any]:
    def timestamp(value):
        return value is None or (type(value) is int and 0 <= value <= 253402300799)

    if (not isinstance(snapshot, СнимокЖурналаFunPay) or snapshot.состояние not in {"готов", "нет_файла", "ошибка"}
            or snapshot.ядро not in {"доступно", "нет_файла", "ошибка", "не_проверялось"}
            or not timestamp(snapshot.изменён) or type(snapshot.есть_пропуски) is not bool
            or not isinstance(snapshot.записи, tuple) or (snapshot.состояние != "готов" and snapshot.записи)):
        raise ValueError("Неверный снимок журнала FunPay")
    rows = [r for r in snapshot.записи if not review or r.проверка]
    operations = []
    for row in rows[offset:offset + 50]:
        if (not isinstance(row, ЗаписьЖурналаFunPay) or row.состояние not in ДОПУСТИМЫЕ_СОСТОЯНИЯ
                or row.сверка not in ДОПУСТИМАЯ_СВЕРКА or not timestamp(row.время)
                or type(row.карт) is not int or not 1 <= row.карт <= МАКСИМУМ_КАРТ
                or not isinstance(row.причины, tuple) or len(row.причины) != len(set(row.причины))
                or not ДОПУСТИМЫЕ_ПРИЧИНЫ.issuperset(row.причины)
                or not _верная_отметка_funpay(row, snapshot.изменён)
                or (row.сверка == "Нужна проверка" and not row.проверка)):
            raise ValueError("Неверная запись журнала FunPay")
        operations.append({"время": row.время, "состояние": row.состояние, "карт": row.карт,
                           "отметка": row.отметка, "проверено": row.проверено,
                           "сверка": row.сверка, "проверка": row.проверка, "причины": list(row.причины)})
    return {
        "журнал": {"состояние": snapshot.состояние, "изменён": snapshot.изменён, "ядро": snapshot.ядро,
                   "есть_пропуски": snapshot.есть_пропуски},
        "сокращено": len(rows) > offset + 50,
        "операции": operations,
    }


def _итог_сверки_steam(result: Any) -> dict[str, int]:
    if not isinstance(result, dict) or not all(
        type(result.get(k)) is int and 0 <= result[k] < 2**53 for k in _RECONCILIATION_FIELDS
    ):
        raise ValueError("Сверка инвентаря не подтверждена")
    reserved = result["в_резерве"] - result["не_найдено_в_резерве"]
    review = result["на_проверке"] - result["не_найдено_на_проверке"]
    if min(reserved, review) < 0 or reserved + review > result["карт_в_снимке"]:
        raise ValueError("Счётчики сверки расходятся")
    return {key: result[key] for key in _RECONCILIATION_FIELDS}


_STEAM_MOVE_FIELDS = ("всего", "кандидаты", "резерв", "проверка", "ограничение", "нет_метки", "не_учтены", "исключены")


def _итог_предпросмотра_steam(result: Any) -> dict[str, int]:
    if (not isinstance(result, dict) or set(result) != set(_STEAM_MOVE_FIELDS)
            or any(type(n) is not int or not 0 <= n <= 1_000_000 for n in result.values())
            or result["всего"] != sum(result[key] for key in _STEAM_MOVE_FIELDS[1:])):
        raise ValueError("Не подтверждены итоги предпросмотра")
    return {key: result[key] for key in _STEAM_MOVE_FIELDS}


def _версия_привязки_steam(name: str, account: Mapping[str, Any]) -> str:
    data = json.dumps([name, account["steam_id"], account["asf_bot"]], separators=(",", ":"))
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _добавить_резервы_профилей(profiles: list[dict[str, Any]], source: _SteamHoldSource) -> None:
    """Дополняет уже отфильтрованные профили только подтверждёнными счётчиками."""
    owners = tuple(profile["steam_id"] for profile in profiles)
    if not owners or len(set(owners)) != len(owners):
        return
    try:
        counts = source(owners)
    except (ОшибкаЧтенияСводкиСклада, ValueError, OSError):
        return
    if not isinstance(counts, dict):
        return
    for profile in profiles:
        hold = counts.get(profile["steam_id"])
        if not isinstance(hold, dict) or not all(
            type(hold.get(key)) is int and 0 <= hold[key] < 2**53 for key in _STEAM_HOLD_FIELDS
        ):
            continue
        if (hold["резервов"] > hold["карточек"] or bool(hold["резервов"]) != bool(hold["карточек"])
                or hold["неизвестных_выдач"] > hold["на_проверке"]):
            continue
        profile["резервы_ядра"] = {key: hold[key] for key in _STEAM_HOLD_FIELDS}


def _снимок_профилей_steam(config: Any, mode: str) -> dict[str, Any]:
    if config is None:
        return {
            "состояние": "файл не найден",
            "режим": mode,
            "связь": "не проверена",
            "аккаунты": [],
        }
    if not isinstance(config, dict):
        raise ValueError("Источник профилей вернул неподдерживаемый тип")
    accounts = config.get("accounts")
    if not isinstance(accounts, dict) or len(accounts) > _MAX_STEAM_ACCOUNTS_PER_RESPONSE:
        raise ValueError("Источник профилей вернул недопустимое количество записей")

    result: list[dict[str, Any]] = []
    for name, account in accounts.items():
        if not isinstance(name, str) or not isinstance(account, dict):
            raise ValueError("Источник профилей вернул некорректную запись")
        values = {
            "имя": name,
            "отображаемое_имя": account.get("display_name"),
            "steam_id": account.get("steam_id"),
            "asf_bot": account.get("asf_bot"),
        }
        metadata_values = {
            "группа": (account.get("группа", ""), 64),
            "роль": (account.get("роль", ""), 48),
        }
        if "asf_ipc_scope" in account:
            values["asf_ipc_scope"] = account["asf_ipc_scope"]
        for field_name in ("имя", "отображаемое_имя", "steam_id", "asf_bot"):
            value = values[field_name]
            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > 80
                or any(ord(char) < 32 or ord(char) == 127 for char in value)
            ):
                raise ValueError(f"Источник профилей вернул некорректное поле {field_name}")
            values[field_name] = value.strip()
        for field_name, (value, limit) in metadata_values.items():
            if (
                not isinstance(value, str)
                or len(value) > limit
                or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value)
            ):
                raise ValueError(f"Источник профилей вернул некорректное поле {field_name}")
            if value.strip():
                values[field_name] = value.strip()
        legacy = account.get("старые_метки")
        if mode == "local_read_only" and legacy is not None:
            if not isinstance(legacy, dict) or set(legacy) != {"группа", "роль"}:
                raise ValueError("Источник профилей вернул некорректные старые метки")
            for field_name, limit in (("группа", 64), ("роль", 48)):
                value = legacy[field_name]
                if (not isinstance(value, str) or len(value) > limit
                        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value)):
                    raise ValueError("Источник профилей вернул некорректные старые метки")
            if legacy["группа"].strip() or legacy["роль"].strip():
                values["старые_метки"] = {key: legacy[key].strip() for key in ("группа", "роль")}
        if "asf_ipc_scope" in values and values["asf_ipc_scope"] not in {
            "shared", "per-profile", "not-configured", "demo",
        }:
            raise ValueError("Источник профилей вернул неподтверждённый тип ASF IPC")
        result.append(values)

    return {
        "состояние": "настроено" if result else "допустимые профили не найдены",
        "режим": mode,
        "связь": "не проверена",
        "аккаунты": result,
    }


_HTML = """<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Steam Cart Manager 3.0 — панель управления</title>
  <style>
    :root {
      color-scheme: dark;
      font-family: "Segoe UI", Inter, system-ui, sans-serif;
      background: #0b1120;
      color: #e8eef8;
      --фон-карточки: #131d30;
      --фон-поля: #0e1728;
      --граница: #28364d;
      --текст-вторичный: #a7b5ca;
      --акцент: #91b7ff;
    }
    * { box-sizing: border-box; }
    .пропустить-к-содержимому {
      position: fixed; top: 8px; left: 260px; z-index: 20;
      transform: translateY(calc(-100% - 16px));
      padding: 10px 14px; border: 2px solid var(--акцент); border-radius: 10px;
      background: var(--фон-карточки); color: inherit; font-weight: 700;
      box-shadow: 0 8px 24px rgb(0 0 0 / 28%); text-decoration: none;
      transition: transform .16s ease;
    }
    .пропустить-к-содержимому:focus-visible { transform: translateY(0); outline: 3px solid var(--акцент); outline-offset: 2px; }
    body {
      min-height: 100vh;
      max-width: 1600px;
      margin: 0 auto;
      padding: 28px clamp(16px, 3vw, 48px) 56px;
      display: grid;
      grid-template-columns: minmax(190px, 230px) minmax(0, 1fr);
      align-content: start;
      gap: 0 clamp(24px, 4vw, 56px);
    }
    body > h1, body > p, body > form, body > #сообщение, body > #сводка { grid-column: 2; min-width: 0; }
    body > h1 { margin: 18px 0 8px; font-size: clamp(1.8rem, 3vw, 2.6rem); line-height: 1.12; letter-spacing: -.035em; }
    body > p { margin: 0 0 16px; }
    nav {
      position: sticky;
      top: 24px;
      align-self: start;
      grid-column: 1;
      grid-row: 1 / span 6;
      margin-top: 24px;
      max-height: calc(100vh - 48px);
      overflow-y: auto;
      padding: 12px;
      border: 1px solid var(--граница);
      border-radius: 18px;
      background: linear-gradient(160deg, #151f32, #101827 78%);
      box-shadow: 0 18px 44px rgb(0 0 0 / 20%);
    }
    nav a {
      display: flex;
      align-items: center;
      min-height: 42px;
      color: #c4d0e2;
      text-decoration: none;
      padding: 9px 12px;
      border-radius: 10px;
      transition: background-color .16s ease, color .16s ease;
    }
    nav a::before { content: ""; width: 6px; height: 6px; margin-right: 11px; border-radius: 50%; background: #657793; }
    nav a:hover { background: #202e45; color: #fff; }
    nav a[aria-current="location"] { background: #202e45; color: #fff; }
    nav a[aria-current="location"]::before { background: var(--акцент); box-shadow: 0 0 0 4px color-mix(in srgb, var(--акцент) 14%, transparent); }
    nav a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible {
      outline: 3px solid var(--акцент);
      outline-offset: 2px;
    }
    h1, h2, h3 { color: #f3f6fc; }
    h1 { margin-bottom: .3rem; }
    h2 { margin: 34px 0 12px; scroll-margin-top: 1rem; font-size: 1.2rem; letter-spacing: -.015em; }
    h3 { margin-top: 24px; font-size: 1rem; }
    p { color: var(--текст-вторичный); line-height: 1.55; }
    form, .card {
      background: var(--фон-карточки);
      border: 1px solid var(--граница);
      border-radius: 16px;
      padding: clamp(16px, 2vw, 24px);
      margin: 12px 0;
      box-shadow: 0 14px 36px rgb(0 0 0 / 12%);
    }
    form { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: end; gap: 10px 14px; }
    form label { grid-column: 1 / -1; }
    label { display: block; margin-bottom: 7px; color: var(--текст-основной); font-size: .92rem; font-weight: 600; }
    input, select {
      min-height: 44px;
      max-width: 100%;
      padding: 10px 12px;
      border-radius: 10px;
      border: 1px solid var(--граница);
      background: var(--фон-поля);
      color: inherit;
    }
    input { width: min(100%, 34rem); }
    input::placeholder { color: var(--текст-вторичный); }
    select { margin: 4px 0; }
    button {
      min-height: 42px;
      padding: 9px 15px;
      margin: 4px 4px 4px 0;
      border: 1px solid transparent;
      border-radius: 10px;
      background: var(--акцент);
      color: #0c1422;
      font: inherit;
      font-weight: 700;
      cursor: pointer;
      transition: filter .16s ease, transform .16s ease;
    }
    button:hover:not(:disabled) { filter: brightness(1.08); transform: translateY(-1px); }
    button:disabled {
      background: var(--фон-поля);
      color: var(--текст-вторичный);
      border-color: var(--граница);
      opacity: 1;
      cursor: not-allowed;
    }
    ul { list-style: none; padding: 0; margin: 16px 0 0; }
    li { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 8px 16px; padding: 13px 0; border-bottom: 1px solid var(--граница); }
    li small { flex-basis: 100%; color: var(--текст-вторичный); }
    #модули { display: grid; gap: 12px; }
    #модули > .карточка-манифеста {
      display: grid; grid-template-columns: minmax(0, 1fr); align-items: start; gap: 12px;
      padding: 14px; border: 1px solid var(--граница); border-radius: 12px;
      background: var(--фон-карточки);
    }
    .карточка-манифеста-шапка { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; min-width: 0; }
    .карточка-манифеста-шапка h4 { flex: 1 1 220px; min-width: 0; margin: 0; overflow-wrap: anywhere; }
    .карточка-манифеста-версия, .карточка-манифеста-статус {
      display: inline-flex; align-items: center; min-height: 28px; padding: 4px 9px;
      border: 1px solid var(--граница); border-radius: 999px; color: var(--текст-вторичный);
      background: var(--фон-поля); font-size: .82rem; font-weight: 650;
    }
    .карточка-манифеста-статус { border-color: color-mix(in srgb, var(--акцент) 50%, var(--граница)); color: var(--текст-основной); }
    .карточка-манифеста-статус[data-status="rejected"] { border-color: var(--цвет-статус-ошибка); color: var(--цвет-статус-ошибка); }
    .карточка-манифеста-поля { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; margin: 0; }
    .карточка-манифеста-поля > div {
      min-width: 0; padding: 9px 10px; border: 1px solid var(--граница); border-radius: 9px;
      background: var(--фон-поля);
    }
    .карточка-манифеста-поля dt { color: var(--текст-вторичный); font-size: .76rem; }
    .карточка-манифеста-поля dd { margin: 4px 0 0; overflow-wrap: anywhere; font-weight: 620; }
    .карточка-манифеста-ошибка { margin: 0; color: var(--текст-вторичный); overflow-wrap: anywhere; }
    .таблица-прокрутка { overflow-x: auto; border: 1px solid var(--граница); border-radius: 12px; }
#funpay-sales-table, #playerok-sales-table { max-height: 440px; overflow: auto; }
#funpay-sales-table th, #playerok-sales-table th { position: sticky; top: 0; z-index: 1; background: var(--фон-поля); }
    .таблица-прокрутка[tabindex="0"]:focus-visible { outline:3px solid var(--акцент); outline-offset:2px; }
    .таблица-прокрутка[data-scroll-position="start"] { box-shadow: inset -17px 0 12px -14px var(--акцент); }
    .таблица-прокрутка[data-scroll-position="middle"] { box-shadow: inset 15px 0 11px -13px var(--акцент), inset -17px 0 12px -14px var(--акцент); }
    .таблица-прокрутка[data-scroll-position="end"] { box-shadow: inset 15px 0 11px -13px var(--акцент); }
    @media (max-width: 760px) {
      .карточка-манифеста-поля { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .карточка-манифеста-поля > div:last-child:nth-child(odd) {
        grid-column: 1 / -1; justify-self: center; width: calc((100% - 8px) / 2);
      }
      .таблица-прокрутка--динамика table {
        min-width: 420px; border-collapse: separate; border-spacing: 0;
      }
      .таблица-прокрутка--динамика td:first-child {
        position: sticky; left: 0; z-index: 1;
        background-color: var(--фон-карточки); box-shadow: 1px 0 0 var(--граница);
      }
      .таблица-прокрутка--динамика[data-scroll-position="middle"] td:first-child,
      .таблица-прокрутка--динамика[data-scroll-position="end"] td:first-child {
        box-shadow: inset 15px 0 11px -13px var(--акцент), 1px 0 0 var(--граница);
      }
    }
    .финансовая-диаграмма { max-width: 100%; overflow: hidden; border: 1px solid var(--граница); border-radius: 12px; background: var(--фон-карточки); }
    .финансовая-диаграмма svg { display: block; width: 100%; min-width: 0; height: auto; }
    .финансовая-диаграмма text { fill: var(--цвет-текста-графика); font: 13px "Segoe UI", Inter, system-ui, sans-serif; }
    .финансовая-диаграмма .ось-прибыли { stroke: var(--цвет-сетки-графика); stroke-width: 1.5; stroke-dasharray: 4 4; }
    .финансовая-диаграмма .полоса-фона { fill: var(--цвет-полосы-графика); }
    .финансовая-диаграмма .положительная-прибыль { fill: var(--цвет-прибыли); }
    .финансовая-диаграмма .отрицательная-прибыль { fill: var(--цвет-убытка); }
    .финансовая-диаграмма .нулевая-прибыль { fill: var(--цвет-сетки-графика); }
    .финансовая-диаграмма .значение-прибыли { font-weight: 650; }
    table { width: 100%; border-collapse: collapse; text-align: left; }
    th, td { padding: 12px 14px; border-bottom: 1px solid var(--граница); white-space: nowrap; }
    .обзор-заказы tbody td:nth-child(3) { padding-block: 8px; white-space: normal; }
    th { background: #17243a; color: #c6d5eb; font-size: .82rem; font-weight: 650; }
    tbody tr:hover { background: color-mix(in srgb, var(--акцент) 7%, transparent); }
    tbody tr:last-child td { border-bottom: 0; }
    #результат-архива-плагина-asf, #результат-сверки-dll-asf { font: inherit; line-height: 1.55; overflow-wrap: anywhere; }
    #результат-архива-плагина-asf:empty, #результат-сверки-dll-asf:empty { display: none; }
    pre { max-width: 100%; overflow: auto; padding: 14px; border-radius: 10px; background: var(--фон-поля); color: var(--текст-основной); white-space: pre-wrap; }
    .ok { color: var(--цвет-статус-успех); } .предупреждение { color: var(--цвет-статус-предупреждение); } .ошибка { color: var(--цвет-статус-ошибка); } .неизвестно { color: var(--текст-вторичный); }
    #сообщение { min-height: 1.5rem; }
    .подсказка-таблиц {
      display:inline-flex; align-items:center; max-width:100%; overflow-wrap:anywhere;
      margin-top:-6px; padding:5px 9px; border:1px solid var(--граница); border-radius:999px;
      background:var(--фон-карточки); color:var(--текст-вторичный); font-size:.78rem; line-height:1.35;
    }
    .подсказка-таблиц[hidden] { display:none; }
    .визуально-скрыто {
      position:absolute!important; width:1px; height:1px; padding:0; margin:-1px;
      overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0;
    }
    .панель-фильтров-заказов {
      display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr) minmax(0,2fr);
      align-items:end; gap:14px; margin:18px 0 12px;
    }
    .поле-фильтра-заказов { display:grid; min-width:0; gap:0; }
    .панель-фильтров-заказов label { margin-bottom:7px; }
    .панель-фильтров-заказов input,
    .панель-фильтров-заказов select { width:100%; min-width:0; max-width:none; margin:0; }
    .поиск-заказов-строка { display:flex; flex-wrap:wrap; min-width:0; gap:8px; }
    .поиск-заказов-строка input { flex:1 1 auto; }
    .поиск-заказов-строка button { flex:0 0 auto; margin:0; white-space:nowrap; }
    @media (min-width:761px) and (max-width:1180px) {
      .панель-фильтров-заказов { grid-template-columns:repeat(2,minmax(0,1fr)); }
      .поле-поиска-заказов { grid-column:1 / -1; }
    }
    @media (max-width: 760px) {
      body { display: block; padding: 16px 14px 36px; }
      body > h1 { margin-top: 14px; }
      nav { position: static; display: flex; gap: 4px; max-height: none; margin: 0 -2px 18px; padding: 8px; overflow-x: auto; }
      nav a { flex: 0 0 auto; min-height: 40px; padding: 8px 10px; }
      nav a::before { width: 5px; height: 5px; margin-right: 8px; }
      form { grid-template-columns: 1fr; }
      form label { grid-column: auto; }
      form button { width: 100%; margin: 0; }
      .панель-фильтров-заказов { grid-template-columns:minmax(0,1fr); gap:12px; }
      .поле-поиска-заказов { grid-column:auto; }
      .поиск-заказов-строка { flex-direction:column; }
      .поиск-заказов-строка button { width:100%; }
      .card { padding: 15px; }
      h2 { margin-top: 26px; }
    }
    @media (prefers-reduced-motion: reduce) {
      *, *::before, *::after { scroll-behavior: auto !important; transition: none !important; }
    }
    :root {
      color-scheme: dark;
      --текст-основной: #eceef0;
      --фон-приложения: #151719;
      --фон-боковой-панели: #111315;
      --фон-карточки: #1d2024;
      --фон-поля: #16191c;
      --граница: #32373d;
      --текст-вторичный: #a9afb6;
      --акцент: #f07e38;
      --радиус-панели: 16px;
      --радиус-элемента: 10px;
      --тень-панели: 0 16px 38px rgb(0 0 0 / 16%);
      --цвет-сетки-графика: #484c52;
      --цвет-текста-графика: #d7dbe0;
      --цвет-полосы-графика: #30343a;
      --цвет-выручки: #ef7c38;
      --цвет-прибыли: #58c987;
      --цвет-убытка: #ff7777;
      --цвет-статус-успех: #8be0ad;
      --цвет-статус-предупреждение: #ffd078;
      --цвет-статус-ошибка: #ff8c8c;
    }
    :root[data-theme="light"] {
      color-scheme: light;
      --текст-основной: #202328;
      --фон-приложения: #f1f3f5;
      --фон-боковой-панели: #f8f9fa;
      --фон-карточки: #fff;
      --фон-поля: #f7f8fa;
      --граница: #dce1e6;
      --текст-вторичный: #5d6570;
      --акцент: #bf571e;
      --тень-панели: 0 12px 30px rgb(28 36 44 / 7%);
      --цвет-сетки-графика: #d5d9de;
      --цвет-текста-графика: #343940;
      --цвет-полосы-графика: #e4e6e9;
      --цвет-выручки: #bf571e;
      --цвет-прибыли: #20804b;
      --цвет-убытка: #c63939;
      --цвет-статус-успех: #176b3a;
      --цвет-статус-предупреждение: #805400;
      --цвет-статус-ошибка: #a52626;
    }
    body {
      width: 100%; max-width: none; min-height: 100vh; margin: 0; padding: 0;
      display: grid; grid-template-columns: 252px minmax(0, 1fr); gap: 0;
      background: var(--фон-приложения); color: var(--текст-основной);
    }
    :root:not([data-theme="light"]) body {
      background:
        radial-gradient(ellipse at 86% -12%, color-mix(in srgb,var(--акцент) 8%,transparent), transparent 36rem),
        var(--фон-приложения);
    }
    :root[data-theme="light"] body { color: var(--текст-основной); }
    :root[data-theme="light"] body { background:var(--фон-приложения); }
    nav[hidden] { display:none !important; }
    nav[aria-label="Основная навигация"] {
      position: sticky; top: 0; grid-column: 1; grid-row: 1; align-self: start;
      display: block; width: 252px; height: 100vh; max-height: 100vh; overflow-y: auto;
      margin: 0; padding: 18px 12px; border: 0; border-right: 1px solid var(--граница);
      border-radius: 0; background: var(--фон-боковой-панели); box-shadow: none;
    }
    nav .бренд { position:sticky; top:-18px; z-index:2; display:flex; gap:11px; align-items:center; padding:25px 10px 20px; background:var(--фон-боковой-панели); font-size:1rem; font-weight:750; color:inherit; }
    nav .значок-бренда { display:grid; place-items:center; width:34px; height:34px; border-radius:10px; background:var(--акцент); color:#17191c; }
    nav .группа { margin: 7px 0 15px; }
    nav .группа-переключатель { display:flex; align-items:center; justify-content:space-between; width:100%; min-height:32px; padding:0 8px 0 0; border:0; border-radius:7px; background:transparent; color:var(--текст-вторичный); cursor:pointer; }
    nav .группа-переключатель:hover { color:inherit; background:color-mix(in srgb,var(--акцент) 8%,transparent); }
    nav .группа-заголовок { padding: 8px 11px 5px; margin:0; color:inherit; font-size:.72rem; text-transform:uppercase; letter-spacing:.09em; }
    nav .стрелка-группы { width:13px; height:13px; flex:0 0 13px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; transition:transform .16s ease; }
    nav .группа-переключатель[aria-expanded="true"] .стрелка-группы { transform:rotate(90deg); }
    nav .группа-ссылки { display:grid; }
    nav .группа-ссылки[hidden] { display:none; }
    nav .выбор-мобильной-группы { display:none; }
    nav a { min-height:38px; padding:8px 11px; gap:9px; color:var(--текст-вторичный); font-size:.9rem; }
    nav .подсказка-прокрутки-навигации { position:absolute; inset-inline:0; bottom:0; z-index:3; display:flex; align-items:center; justify-content:center; height:42px; margin:0; padding:12px 0; background:linear-gradient(to bottom,transparent,var(--фон-боковой-панели) 72%); color:var(--акцент); font-size:1.1rem; line-height:1; pointer-events:none; }
    nav .подсказка-прокрутки-навигации[hidden] { display:none; }
    .иконка-навигации { display:block; width:16px; height:16px; flex:0 0 16px; fill:none; stroke:currentColor; stroke-width:1.75; stroke-linecap:round; stroke-linejoin:round; }
    nav a::before { content:none; }
    nav a:hover, nav a[aria-current="page"] { color:inherit; background:color-mix(in srgb, var(--акцент) 12%, var(--фон-карточки)); }
    nav a[aria-current="page"] { box-shadow:inset 3px 0 var(--акцент); font-weight:680; }
    .оболочка { grid-column:2; min-width:0; min-height:100vh; display:flex; flex-direction:column; }
    .верхняя-панель { position:sticky; top:0; z-index:4; display:grid; grid-template-columns:max-content minmax(0,1fr); align-items:center; gap:16px; min-height:68px; padding:0 clamp(20px,3vw,48px); border-bottom:1px solid var(--граница); background:color-mix(in srgb,var(--фон-приложения) 92%,transparent); backdrop-filter:blur(16px); }
    .бренд-приложения { display:flex; align-items:center; gap:10px; min-width:0; }
    .значок-приложения { display:grid; place-items:center; flex:0 0 34px; width:34px; height:34px; border-radius:10px; background:var(--акцент); color:#17191c; font-size:.78rem; font-weight:800; }
    .название-приложения { font-size:.96rem; font-weight:760; white-space:nowrap; }
    .версия-приложения { padding:3px 7px; border:1px solid var(--граница); border-radius:999px; color:var(--текст-вторичный); font-size:.7rem; font-weight:650; }
    .кнопки-панели { display:flex; min-width:0; flex-wrap:wrap; align-items:center; justify-content:flex-end; gap:8px; }
    .кнопки-панели button, #форма-доступа > summary { display:inline-flex; align-items:center; justify-content:center; gap:7px; min-height:36px; margin:0; padding:7px 11px; border:1px solid var(--граница); border-radius:10px; background:var(--фон-карточки); color:inherit; font:inherit; font-size:.82rem; cursor:pointer; }
    .кнопки-панели button:hover, #форма-доступа > summary:hover { border-color:color-mix(in srgb,var(--акцент) 60%,var(--граница)); }
    .кнопки-панели .кнопка-обновления { border-color:transparent; background:var(--акцент); color:#17191c; font-weight:700; }
    #режим-режима, #состояние-снимка, #состояние-сервисов { display:inline-flex; align-items:center; gap:7px; min-height:30px; padding:5px 9px; border:1px solid var(--граница); border-radius:999px; color:var(--текст-вторичный); font-size:.76rem; white-space:nowrap; }
    #состояние-снимка::before { content:""; width:7px; height:7px; border-radius:50%; background:#818891; }
    #состояние-снимка[data-state="ok"]::before { background:#49c98b; }
    #состояние-снимка[data-state="error"]::before { background:#f27878; }
    #состояние-снимка[data-state="loading"]::before { background:#f0a94a; }
    #состояние-сервисов::before { content:""; width:7px; height:7px; flex:0 0 7px; border-radius:50%; background:#818891; }
    #состояние-сервисов[data-state="ok"]::before { background:#49c98b; }
    #состояние-сервисов[data-state="warning"]::before, #состояние-сервисов[data-state="partial"]::before, #состояние-сервисов[data-state="loading"]::before { background:#f0a94a; }
    #состояние-сервисов[data-state="error"]::before { background:#f27878; }
    #форма-доступа, .контейнер-уведомлений { position:relative; }
    #форма-доступа { list-style:none; }
    #форма-доступа > summary { list-style:none; }
    #форма-доступа > summary::-webkit-details-marker { display:none; }
    #форма-доступа > form { position:absolute; top:calc(100% + 10px); right:0; z-index:12; width:min(500px,calc(100vw - 28px)); margin:0; padding:18px; border:1px solid var(--граница); background:var(--фон-карточки); box-shadow:0 20px 56px rgb(0 0 0 / 36%); }
    #форма-доступа > form label { grid-column:1 / -1; }
    #форма-доступа > form input { width:100%; }
    #центр-уведомлений { position:absolute; top:calc(100% + 10px); right:0; z-index:12; width:min(370px,calc(100vw - 28px)); padding:16px; border:1px solid var(--граница); border-radius:14px; background:var(--фон-карточки); box-shadow:0 20px 56px rgb(0 0 0 / 36%); }
    #центр-уведомлений[hidden] { display:none; }
    #центр-уведомлений h2 { margin:0 0 10px; font-size:.98rem; }
    #список-уведомлений { display:grid; gap:8px; margin:0; padding:0; list-style:none; }
    #список-уведомлений li { display:block; padding:10px 11px; border:1px solid var(--граница); border-left:3px solid var(--акцент); border-radius:8px; color:inherit; line-height:1.4; }
    #счётчик-уведомлений { display:inline-grid; place-items:center; min-width:19px; height:19px; padding:0 5px; border-radius:999px; background:var(--акцент); color:#17191c; font-size:.7rem; font-weight:750; }
    #счётчик-уведомлений[hidden] { display:none; }
    .кнопки-панели svg { display:block; width:16px; height:16px; flex:0 0 16px; fill:none; stroke:currentColor; stroke-width:1.8; stroke-linecap:round; stroke-linejoin:round; }
    .рабочая-область { width:100%; max-width:2100px; margin:0 auto; padding:28px clamp(24px,3vw,52px) 52px; min-width:0; }
    .рабочая-область > h1 { margin:6px 0 10px; font-size:clamp(1.85rem,2.5vw,2.3rem); line-height:1.16; letter-spacing:-.035em; }
    .рабочая-область > p { margin:0 0 9px; }
    .рабочая-область > #сообщение {
      display:flex; align-items:flex-start; width:fit-content; max-width:100%; min-height:0;
      margin:4px 0 0; padding:7px 11px; border:1px solid color-mix(in srgb,var(--акцент) 25%,var(--граница));
      border-left:3px solid var(--акцент); border-radius:7px;
      background:color-mix(in srgb,var(--акцент) 7%,var(--фон-карточки));
      color:var(--текст-вторичный); font-size:.82rem; line-height:1.4; overflow-wrap:anywhere;
    }
    .рабочая-область > #сообщение[data-state="neutral"],
    .рабочая-область > #сообщение[data-state="loading"],
    .рабочая-область > #сообщение[data-state="success"] {
      align-items:center; margin:2px 0 0; padding:0; border:0; border-radius:0;
      background:transparent; font-size:.78rem;
    }
    .рабочая-область > #сообщение[data-state="neutral"],
    .рабочая-область > #сообщение[data-state="loading"] { color:var(--текст-вторичный); }
    .рабочая-область > #сообщение[data-state="success"] { color:var(--цвет-статус-успех); }
    .рабочая-область > #сообщение[data-state="warning"] {
      border-color:color-mix(in srgb,var(--цвет-статус-предупреждение) 30%,var(--граница));
      border-left-color:var(--цвет-статус-предупреждение);
      background:color-mix(in srgb,var(--цвет-статус-предупреждение) 8%,var(--фон-карточки));
      color:var(--цвет-статус-предупреждение);
    }
    .рабочая-область > #сообщение[data-state="error"] {
      border-color:color-mix(in srgb,var(--цвет-статус-ошибка) 30%,var(--граница));
      border-left-color:var(--цвет-статус-ошибка);
      background:color-mix(in srgb,var(--цвет-статус-ошибка) 8%,var(--фон-карточки));
      color:var(--цвет-статус-ошибка);
    }
    .рабочая-область > .режим-просмотра {
      display:flex; align-items:center; gap:8px; width:fit-content; max-width:100%;
      margin:0 0 9px; padding:8px 11px; border:1px solid color-mix(in srgb,var(--акцент) 25%,var(--граница));
      border-left:3px solid var(--акцент); border-radius:7px;
      background:color-mix(in srgb,var(--акцент) 7%,var(--фон-карточки));
      color:var(--текст-основной); font-size:.86rem;
    }
    .рабочая-область form { margin-top:16px; }
    #сводка { min-width:0; }
    .страница { min-width:0; }
    .страница > h2 { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0; }
    .страница > .card { margin:12px 0 18px; }
    .страница[data-page="раздел-настройки"] > .card { max-width:72rem; }
    #настройки-режима { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px 12px; padding:0; list-style:none; }
    #настройки-режима li { min-width:0; padding:12px 14px; border:1px solid var(--граница); border-radius:12px; background:color-mix(in srgb,var(--фон-поля) 72%,var(--фон-карточки)); color:var(--текст-основной); line-height:1.45; }
    @media (max-width:700px) { #настройки-режима { grid-template-columns:minmax(0,1fr); } }
    .сетка-модулей { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); align-items:stretch; gap:16px; }
    .сетка-модулей > .card { min-width:0; margin:0; padding:20px; }
    .сетка-модулей > .card > h3 { margin:0 0 14px; font-size:1.06rem; }
    #импорт-подписанного-модуля { margin:14px 0; padding-top:12px; border-top:1px solid var(--граница); }
    #импорт-подписанного-модуля summary { cursor:pointer; font-weight:700; }
    #импорт-подписанного-модуля > label:not(.плагин-обновление) { margin-top:12px; }
    #импорт-подписанного-модуля input[type="file"] { display:block; width:100%; margin:4px 0 8px; padding:8px; }
    #импорт-подписанного-модуля .плагин-обновление { display:flex; align-items:center; gap:9px; margin:12px 0; }
    #импорт-подписанного-модуля input[type="checkbox"] { width:18px; min-height:18px; margin:0; accent-color:var(--акцент); }
    #сведения-подписанного-модуля { max-height:220px; overflow:auto; white-space:pre-wrap; overflow-wrap:anywhere; }
    @media (max-width:1600px) { .сетка-модулей { grid-template-columns:repeat(2,minmax(0,1fr)); } .сетка-модулей > .карточка-каталога-модулей { grid-column:1 / -1; } }
    @media (max-width:1300px) { .сетка-модулей { grid-template-columns:minmax(0,1fr); } .сетка-модулей > .карточка-каталога-модулей { grid-column:auto; } }
    .состояние-модулей { display:grid; grid-template-columns:42px minmax(0,1fr); align-items:start; gap:12px; min-height:116px; margin:0 0 14px; padding:16px; border:1px dashed color-mix(in srgb,var(--акцент) 42%,var(--граница)); border-radius:12px; background:linear-gradient(140deg,color-mix(in srgb,var(--акцент) 9%,var(--фон-карточки)),var(--фон-карточки) 76%); }
    .состояние-модулей > span { display:grid; place-items:center; width:40px; height:40px; border:1px solid color-mix(in srgb,var(--акцент) 44%,var(--граница)); border-radius:12px; background:color-mix(in srgb,var(--акцент) 14%,var(--фон-поля)); color:var(--акцент); font-weight:750; }
    #статус-установленных-модулей { margin:0; color:var(--текст-основной); font-weight:700; line-height:1.4; }
    #подготовленные-модули { display:grid; gap:10px; padding:0; list-style:none; }
    #подготовленные-модули li { display:grid; gap:10px; padding:14px; border:1px solid var(--граница); border-radius:10px; background:var(--фон-карточки); }
    .действия-подготовленного-модуля { display:flex; flex-wrap:wrap; gap:7px; }
    .действия-подготовленного-модуля button { margin:0; min-height:34px; padding:6px 11px; font-size:.82rem; }
    .действия-подготовленного-модуля button:not(.основное-действие) { background:var(--фон-поля); color:var(--текст-основной); border:1px solid var(--граница); }
    #описание-установленных-модулей { margin:5px 0 0; color:var(--текст-вторичный); font-size:.82rem; line-height:1.5; }

    .обзор-управление { display:flex; align-items:center; justify-content:space-between; gap:14px 28px; margin:2px 0 16px; padding:2px 0 14px; border-bottom:1px solid color-mix(in srgb,var(--граница) 72%,transparent); }
    .обзор-примечания { flex:0 1 auto; margin:0; color:var(--текст-вторичный); }
    .обзор-примечания summary { width:fit-content; color:var(--текст-вторичный); cursor:pointer; font-size:.84rem; }
    .обзор-примечания summary:focus-visible { outline:2px solid var(--акцент); outline-offset:3px; border-radius:3px; }
    .обзор-примечания-содержимое { display:grid; gap:5px; max-width:76ch; padding:10px 0 0 14px; }
    .обзор-примечания-содержимое p { margin:0; color:var(--текст-вторичный); font-size:.84rem; line-height:1.5; }
    .обзор-фильтры { display:flex; align-items:center; justify-content:flex-end; flex-wrap:wrap; gap:8px 12px; margin:0; }
    .обзор-фильтры label { color:var(--текст-вторичный); font-size:.86rem; }
    .обзор-фильтры select { min-width:190px; margin:0; border-radius:var(--радиус-элемента); }
    .обзор-фильтры span { color:var(--текст-вторичный); font-size:.78rem; }
    .обзор-метрики { display:grid; grid-template-columns:repeat(12,minmax(0,1fr)); gap:12px; margin:14px 0; }
    .обзор-метрика {
      grid-column:span 3; position:relative; display:flex; flex-direction:column; gap:7px;
      min-width:0; padding:16px 18px; border:1px solid var(--граница);
      border-radius:var(--радиус-панели); background:var(--фон-карточки); overflow-wrap:anywhere;
    }
    .обзор-метрика span { display:flex; align-items:center; gap:8px; color:var(--текст-вторичный); font-size:.86rem; line-height:1.35; }
    .обзор-метрика strong { font-size:clamp(1.45rem,2vw,1.9rem); line-height:1.12; letter-spacing:-.03em; font-variant-numeric:tabular-nums; }
    .обзор-метрика small { color:var(--текст-вторичный); font-size:.78rem; line-height:1.35; }
    .обзор-метрика svg { display:block; flex:none; width:18px; height:18px; stroke:currentColor; stroke-linecap:round; stroke-linejoin:round; stroke-width:1.8; fill:none; }
    .обзор-метрика span svg { color:var(--акцент); }
    .обзор-метрика:nth-child(2) span svg { color:var(--цвет-статус-успех); }
    .обзор-метрика:nth-child(n+5) { padding:12px 16px; gap:5px; background:var(--фон-поля); }
    .обзор-метрика:nth-child(n+5) strong { font-size:1.35rem; }
    .обзор-метрика:has(.обзор-переход) span { padding-right:30px; }
    .обзор-переход { position:absolute; top:7px; right:8px; display:grid; place-items:center; width:32px; height:32px; min-height:0; padding:0; border:0; border-radius:8px; background:transparent; color:var(--текст-вторичный); }
    .обзор-переход:hover, .обзор-переход:focus-visible { color:var(--текст-основной); background:var(--фон-карточки); outline:1px solid var(--акцент); }
    .обзор-метрика[data-attention="true"] strong { color:var(--цвет-статус-предупреждение); }
    .обзор-результат { display:flex; align-items:baseline; gap:4px 8px; flex-wrap:wrap; margin:0 0 10px; font-size:.83rem; }
    .обзор-результат b { color:var(--текст-основной); font-size:.95rem; }
    .каталог-счётчики { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; }
    .каталог-счётчики button {
      display:flex; flex-direction:column; align-items:flex-start; gap:6px; min-width:0;
      margin:0; padding:14px 16px; border:1px solid var(--граница); border-radius:12px;
      background:var(--фон-поля); color:var(--текст-вторичный); font-weight:500;
      text-align:left; font-size:.86rem; overflow-wrap:anywhere; white-space:normal;
    }
    .каталог-счётчики strong { font-size:1.32rem; font-variant-numeric:tabular-nums; color:var(--текст-основной); }
    .каталог-счётчики button:is(:hover,:focus-visible,[aria-pressed="true"]) {
      border-color:var(--акцент); color:var(--текст-основной);
      background:color-mix(in srgb,var(--акцент) 9%,var(--фон-карточки));
    }
    .каталог-счётчики button[aria-pressed="true"] strong { color:var(--акцент); }
    .каталог-счётчики [data-activity="active"] strong { color:var(--цвет-статус-успех); }
    #обзор-каталог .каталог-счётчики { gap:6px; }
    #обзор-каталог button { padding:10px 8px; font-size:.8rem; }
    #обзор-каталог button strong { margin-top:auto; }
    #обзор-каталог-пояснение { margin:10px 0 0; }
    .каталог-поиск { display:flex; align-items:end; flex-wrap:wrap; gap:12px; margin:18px 0 10px; }
    .каталог-поиск label { display:grid; gap:6px; flex:1 1 270px; min-width:0; margin:0; color:var(--текст-вторичный); font-size:.86rem; }
    .каталог-поиск :is(button,input) { margin:0; min-height:42px; }
    .каталог-поиск input { width:100%; min-width:0; }
    .каталог-таблица :is(th,td) { white-space:normal; overflow-wrap:anywhere; }
    .каталог-таблица table { min-width:880px; }
    .каталог-таблица td:nth-child(4) { white-space:nowrap; font-variant-numeric:tabular-nums; }
    .каталог-статус { display:inline-block; padding:4px 9px; border-radius:16px; background:var(--фон-поля); font-size:.8rem; color:var(--текст-вторичный); white-space:nowrap; }
    .каталог-статус[data-activity="active"] { color:var(--цвет-статус-успех); background:color-mix(in srgb,currentColor 10%,var(--фон-поля)); }
    .каталог-страницы { display:flex; align-items:center; flex-wrap:wrap; gap:10px; margin:12px 0; }
    .каталог-страницы button { margin:0; }
    @media (max-width:760px) {
      .каталог-счётчики { grid-template-columns:repeat(2,minmax(0,1fr)); gap:6px; }
      .каталог-счётчики button { padding:10px; }
      .каталог-поиск button { width:100%; }
    }
    #обзор-история-склада { list-style:none; margin:0; padding:0; }
    #обзор-история-склада li { display:flex; align-items:center; flex-wrap:wrap; gap:4px 16px; padding:10px 0; border-top:1px solid var(--граница); font-size:.86rem; overflow-wrap:anywhere; }
    #обзор-история-склада time { margin-left:auto; color:var(--текст-вторичный); font-variant-numeric:tabular-nums; }
    @media (max-width:760px) {
      .обзор-метрики { gap:8px; }
      .обзор-метрики .обзор-метрика { padding:12px; }
      .обзор-метрика span { display:block; font-size:.8rem; }
      .обзор-метрика span svg { margin-bottom:6px; }
      .обзор-метрика:has(.обзор-переход) span { padding-right:0; }
      .обзор-метрика:has(.обзор-переход) { padding-bottom:44px; }
      .обзор-переход { top:auto; bottom:6px; left:8px; width:calc(100% - 16px); display:flex; justify-content:center; gap:5px; background:var(--фон-карточки); }
      .обзор-переход::before { content:"Заказы"; }
      #обзор-история-склада time { width:100%; }
    }
    .автоматизация-вступление { display:grid; grid-template-columns:auto minmax(0,1fr); align-items:center; gap:8px 14px; margin:0 0 14px; }
    .автоматизация-вступление p { margin:0; }
    .автоматизация-вступление p:last-child { grid-column:2; color:var(--текст-вторичный); font-size:.82rem; }
    .автоматизация-метка { grid-row:1 / span 2; padding:7px 10px; border:1px solid color-mix(in srgb,var(--акцент) 45%,var(--граница)); border-radius:999px; background:color-mix(in srgb,var(--акцент) 12%,var(--фон-поля)); color:var(--акцент); font-size:.76rem; font-weight:700; white-space:nowrap; }
    .автоматизация-сетка { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:12px; align-items:stretch; }
    .автоматизация-карточка { display:flex; flex-direction:column; gap:9px; min-width:0; margin:0; padding:17px 18px; }
    .автоматизация-карточка > span { color:var(--текст-вторичный); font-size:.82rem; }
    .автоматизация-карточка > strong { width:fit-content; max-width:100%; padding:5px 9px; border:1px solid var(--граница); border-radius:999px; overflow-wrap:anywhere; font-size:.86rem; line-height:1.35; }
    .автоматизация-карточка > strong[data-state="off"] { border-color:color-mix(in srgb,var(--цвет-статус-успех) 45%,var(--граница)); color:var(--цвет-статус-успех); }
    .автоматизация-карточка > strong[data-state="info"] { border-color:color-mix(in srgb,var(--акцент) 45%,var(--граница)); color:var(--акцент); }
    .автоматизация-карточка > strong[data-state="unknown"] { color:var(--текст-вторичный); }
    .автоматизация-карточка > small,.автоматизация-очередь small { color:var(--текст-вторичный); line-height:1.5; }
    .автоматизация-очередь { margin:12px 0 0; }
    .автоматизация-очередь h3 { margin:0 0 7px; }
    .автоматизация-очередь p { margin:0 0 7px; }
    .обзор-график { max-width:100%; overflow:hidden; border:1px solid var(--граница); border-radius:var(--радиус-элемента); background:var(--фон-карточки); }
    .обзор-график svg { display:block; width:100%; height:auto; }
    .обзор-график text { fill:var(--цвет-текста-графика); font:12px "Segoe UI", Inter, system-ui, sans-serif; }
    .обзор-график .сетка { stroke:var(--цвет-сетки-графика); stroke-width:1; }
    .обзор-график .ноль { stroke-width:1.5; stroke-dasharray:4 4; }
    .обзор-график .столбец-выручки { fill:var(--цвет-выручки); }
    .обзор-график .положительная-прибыль { fill:var(--цвет-прибыли); }
    .обзор-график .отрицательная-прибыль { fill:var(--цвет-убытка); }
    .обзор-график .нулевая-прибыль { fill:var(--цвет-сетки-графика); }
    .обзор-график-легенда { display:flex; flex-wrap:wrap; gap:8px 18px; padding:10px 14px 12px; color:var(--текст-вторичный); font-size:.82rem; }
    .обзор-график-легенда span { display:inline-flex; align-items:center; gap:7px; }
    .обзор-график-легенда i { width:10px; height:10px; border-radius:3px; background:var(--цвет-выручки); }
    .обзор-график-легенда .легенда-прибыли { background:var(--цвет-прибыли); }
    .обзор-сетка { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:16px; align-items:stretch; }
    .обзор-блок { min-width:0; margin:0; padding:20px; border-radius:var(--радиус-панели); background:color-mix(in srgb,var(--фон-карточки) 96%,var(--текст-основной) 4%); box-shadow:var(--тень-панели); }
    .обзор-заголовок { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:10px; }
    .обзор-заголовок h3 { margin:0; font-size:1rem; }
    .обзор-заголовок > span,.обзор-заголовок > a { color:var(--текст-вторичный); font-size:.78rem; }
    .обзор-не-live { margin:0 0 12px; color:var(--текст-вторичный); font-size:.82rem; }
    .обзор-сервисы { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }
    .обзор-сервис { display:flex; align-items:center; justify-content:space-between; gap:8px; min-width:0; padding:10px 12px; font-size:.88rem; border:1px solid var(--граница); border-radius:9px; background:var(--фон-поля); }
    .обзор-сервис span { overflow-wrap:anywhere; }
    .обзор-сервис strong { flex:0 0 auto; }
    .обзор-безопасность { display:grid; gap:8px; margin-top:12px; padding-top:12px; border-top:1px solid var(--граница); }
    .обзор-безопасность-заголовок { display:flex; align-items:center; justify-content:space-between; gap:10px; }
    .обзор-безопасность-заголовок strong { font-size:.86rem; }
    .обзор-безопасность-заголовок a { color:var(--текст-вторичный); font-size:.78rem; }
    .обзор-безопасность-строка { display:flex; align-items:center; justify-content:space-between; gap:10px; color:var(--текст-вторичный); font-size:.82rem; }
    .обзор-безопасность-строка strong { color:var(--текст-основной); font-size:.78rem; }
    .обзор-безопасность-строка strong[data-state="off"] { color:var(--цвет-статус-успех); }
    .обзор-предупреждения { display:grid; gap:8px; margin:0; padding:0; list-style:none; }
    .обзор-предупреждения li { padding:9px 11px; border-left:3px solid var(--акцент); border-radius:5px; background:color-mix(in srgb,var(--акцент) 10%,var(--фон-карточки)); }
    .обзор-заказы, .обзор-тренд { grid-column:auto; }
    .обзор-заказы .таблица-прокрутка { max-height:250px; }
    .обзор-заказы table { min-width:460px; }
    .обзор-заказы td { white-space:normal; overflow-wrap:anywhere; }
    @media (max-width:1499px) {
      .обзор-заказы :is(th,td) { padding-inline:9px; font-size:.88rem; }
    }
    .обзор-таблица-подробности { margin-top:10px; }
    .обзор-таблица-подробности summary { width:fit-content; color:var(--текст-вторичный); cursor:pointer; font-size:.82rem; }
    .обзор-таблица-подробности summary:focus-visible { outline:2px solid var(--акцент); outline-offset:3px; border-radius:3px; }
    .обзор-таблица-подробности .таблица-прокрутка { margin-top:9px; }
    @media (min-width:1151px) and (max-width:1200px) {
      .обзор-сетка { grid-template-columns:minmax(0,1fr); }
    }
    .обзор-быстрые-ссылки { display:flex; flex-wrap:wrap; gap:8px; margin:14px 0 24px; }
    .обзор-быстрые-ссылки a { display:inline-flex; align-items:center; min-height:36px; padding:7px 12px; border:1px solid var(--граница); border-radius:9px; background:var(--фон-карточки); color:inherit; font-size:.84rem; text-decoration:none; }
    .обзор-быстрые-ссылки a:hover { border-color:var(--акцент); }
    .steam-обзор-метрики { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:14px; margin:18px 0; }
    .steam-обзор-метрики .обзор-метрика { grid-column:auto; min-height:112px; }
    .steam-обзор-разделы { margin-top:20px; }
    .steam-обзор-разделы h3 { margin:0 0 8px; }
    .steam-обзор-разделы > p { color:var(--текст-вторичный); }
    .steam-обзор-ссылки { display:flex; flex-wrap:wrap; gap:8px; margin:14px 0 0; padding:10px 12px; border:1px solid var(--граница); border-radius:12px; background:var(--фон-поля); }
    .steam-обзор-ссылки a { display:inline-flex; align-items:center; min-height:36px; padding:7px 12px; border:1px solid var(--граница); border-radius:9px; background:var(--фон-карточки); color:inherit; font-size:.84rem; text-decoration:none; }
    .steam-обзор-ссылки a:hover { border-color:var(--акцент); }
    form, .card { box-shadow:0 8px 24px rgb(0 0 0 / 8%); }
    button { background:var(--акцент); }
    h1,h2,h3 { color:inherit; }
    th { background:color-mix(in srgb,var(--фон-карточки) 75%,var(--акцент) 5%); color:inherit; }
    .финансовая-диаграмма { background:var(--фон-карточки); }
    .профили-заголовок { display:flex; align-items:flex-start; justify-content:space-between; gap:20px; margin-bottom:18px; }
    .профили-заголовок h3 { margin:0 0 6px; font-size:1.04rem; }
    .профили-заголовок p { margin:0; max-width:760px; }
    .профили-заголовок .кнопка-загрузки { flex:0 0 auto; }
    .профили-метрики { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:12px; margin:16px 0 20px; }
    #импорт-профилей-steam { padding:14px 16px; margin:0 0 16px; border:1px solid var(--граница); border-radius:12px; background:var(--фон-поля); overflow-wrap:anywhere; }
    #импорт-профилей-steam summary { cursor:pointer; font-weight:650; }
    #импорт-профилей-steam summary::marker { color:var(--акцент); }
    #импорт-профилей-steam p { margin:10px 0 0; color:var(--текст-вторичный); font-size:.88rem; line-height:1.55; }
    #импорт-профилей-steam p.ошибка { color:var(--цвет-статус-ошибка); }
    #импорт-профилей-steam .профили-выбор { margin:14px 0 0; }
    #импорт-профилей-steam button:not([data-import="file"]) { background:var(--фон-карточки); color:inherit; border:1px solid var(--граница); }
    #импорт-профилей-steam button:enabled:hover { border-color:var(--акцент); }
    #импорт-профилей-steam .таблица-прокрутка { margin-top:12px; max-height:min(48vh,520px); overflow:auto; }
    #импорт-профилей-steam [hidden] { display:none; }
    #импорт-профилей-steam td:nth-child(2) { font-weight:650; }
    #импорт-профилей-steam td { white-space:normal; }
    #импорт-профилей-steam td input[type=checkbox] { width:17px; height:17px; min-height:0; min-width:0; padding:0; margin:0 8px 0 0; vertical-align:middle; accent-color:var(--акцент); }
    .профили-пустое-состояние { margin:14px 0; padding:17px 19px; border:1px dashed var(--граница); border-radius:12px; background:color-mix(in srgb,var(--фон-поля) 62%,var(--фон-карточки)); }
    .профили-пустое-состояние strong { display:block; margin-bottom:5px; }
    .профили-пустое-состояние p { margin:0; color:var(--текст-вторичный); line-height:1.5; }
    .профили-пустое-состояние[hidden],.профили-метки[hidden],#список-профилей-steam[hidden] { display:none !important; }
    .профили-метки { display:grid; grid-template-columns:minmax(180px,1.1fr) repeat(2,minmax(160px,1fr)) auto; align-items:end; gap:12px; margin:14px 0; padding:15px; border:1px solid var(--граница); border-radius:12px; background:color-mix(in srgb,var(--фон-поля) 62%,var(--фон-карточки)); }
    .профили-метки [hidden] { display:none !important; }
    .метки-неподтверждены { grid-column:1/-1; margin:0; padding:10px 12px; border:1px solid color-mix(in srgb,var(--цвет-статус-предупреждение) 42%,var(--граница)); border-radius:10px; background:color-mix(in srgb,var(--цвет-статус-предупреждение) 8%,var(--фон-карточки)); }
    .профили-метки[data-trial] { border-color:color-mix(in srgb,var(--акцент) 40%,var(--граница)); }
    #действия-пробных-меток { display:flex; flex-wrap:wrap; gap:10px; align-items:center; grid-column:1/-1; }
    #действия-пробных-меток span { margin-right:auto; font-size:.85rem; color:var(--текст-вторичный); }
    #действия-пробных-меток button { padding:6px 12px; min-height:34px; background:var(--фон-карточки); color:inherit; border:1px solid var(--граница); }
    #действия-пробных-меток button:hover { border-color:var(--акцент); }
    .профили-метки label { grid-column:auto; min-width:0; margin:0; color:var(--текст-вторичный); font-size:.82rem; }
    .профили-метки input,.профили-метки select { display:block; width:100%; min-width:0; margin-top:6px; }
    .профили-метки button { min-height:40px; margin:0; white-space:nowrap; }
    @media (min-width:761px) and (max-width:1280px) {
      .профили-метки { grid-template-columns:repeat(2,minmax(0,1fr)); }
    }
    .профили-метки p { grid-column:1 / -1; margin:0; color:var(--текст-вторичный); font-size:.82rem; line-height:1.45; }
    .профили-метрика { min-width:0; padding:14px 16px; border:1px solid var(--граница); border-radius:12px; background:linear-gradient(145deg,color-mix(in srgb,var(--акцент) 7%,var(--фон-карточки)),var(--фон-карточки) 70%); }
    .профили-метрика span,.профили-метрика small { display:block; color:var(--текст-вторичный); font-size:.8rem; }
    .профили-метрика strong { display:block; margin:6px 0 3px; font-size:1.16rem; }
    .профили-панели { display:grid; grid-template-columns:minmax(0,1fr); gap:16px; }
    .профили-панели > .card { min-width:0; margin:0; }
    @media (min-width:1260px) {
      .профили-панели { grid-template-columns:minmax(0,1fr) minmax(0,1fr); }
      .профили-панели > .профили-инвентарь { grid-column:1 / -1; }
    }
    .профили-фильтры { display:grid; grid-template-columns:minmax(220px,1fr) repeat(3,minmax(150px,.45fr)); align-items:end; gap:12px; margin:14px 0; }
    .профили-фильтры label { margin:0; color:var(--текст-вторичный); font-size:.82rem; }
    .профили-фильтры input,.профили-фильтры select { display:block; width:100%; margin-top:6px; }
    .профили-выбор { display:flex; flex-wrap:wrap; align-items:center; gap:10px; margin:4px 0 14px; }
    .профили-выбор p { margin:0 auto 0 0; color:var(--текст-вторичный); }
    .профили-ячейка input[type="checkbox"] { flex:none; width:18px; height:18px; margin:0; accent-color:var(--акцент); }
    .профили-таблица table { min-width:1240px; }
    .подсказка-прокрутки-профилей-steam { margin:8px 0; color:var(--текст-вторичный); font-size:.82rem; }
    #список-профилей-steam:has(.профили-таблица[data-scroll-position="none"]) .подсказка-прокрутки-профилей-steam { display:none; }
    .профили-выбор button { margin:0; }
    #связь-профилей-steam { margin:0; font-size:.86rem; overflow-wrap:anywhere; }
    .профили-идентификатор { min-width:0; }
    .профили-идентификатор summary { color:var(--акцент); cursor:pointer; font-weight:650; }
    .профили-идентификатор code { display:block; margin-top:6px; overflow-wrap:anywhere; color:var(--текст-вторичный); font:.84rem/1.4 Consolas,"Courier New",monospace; }
    @media (min-width: 1800px) {
      .профили-таблица table { width:100%; min-width:0; table-layout:fixed; }
      .профили-таблица th,.профили-таблица td { white-space:normal; overflow-wrap:anywhere; }
      .профили-таблица th:nth-child(1) { width:18%; }
      .профили-таблица th:nth-child(2) { width:14%; }
      .профили-таблица th:nth-child(3) { width:11%; }
      .профили-таблица th:nth-child(4) { width:10%; }
      .профили-таблица th:nth-child(5) { width:12%; }
      .профили-таблица th:nth-child(6) { width:10%; }
      .профили-таблица th:nth-child(7) { width:14%; }
      .профили-таблица th:nth-child(8) { width:11%; }
      .профили-ячейка,.текст-профиля { min-width:0; }
    }
    @media (min-width: 1200px) and (max-width: 1799px) {
      .профили-таблица table { width:1240px; min-width:1240px; table-layout:fixed; }
      .профили-таблица th,.профили-таблица td { white-space:normal; overflow-wrap:anywhere; }
      .профили-таблица th:nth-child(1) { width:20%; }
      .профили-таблица th:nth-child(2) { width:14%; }
      .профили-таблица th:nth-child(3) { width:10%; }
      .профили-таблица th:nth-child(4) { width:11%; }
      .профили-таблица th:nth-child(5) { width:10%; }
      .профили-таблица th:nth-child(6) { width:11%; }
      .профили-таблица th:nth-child(7) { width:13%; }
      .профили-таблица th:nth-child(8) { width:11%; }
      .профили-ячейка,.текст-профиля { min-width:0; }
    }
    .профили-таблица th { position:sticky; top:0; z-index:1; }
    .профили-таблица td:first-child { font-weight:650; }
    .профили-ячейка { display:flex; align-items:center; gap:10px; min-width:175px; white-space:normal; }
    .инициал-профиля { display:grid; place-items:center; width:34px; height:34px; flex:0 0 34px; border:1px solid color-mix(in srgb,var(--акцент) 40%,var(--граница)); border-radius:10px; background:color-mix(in srgb,var(--акцент) 14%,var(--фон-поля)); color:var(--акцент); font-weight:800; }
    .текст-профиля strong,.текст-профиля small { display:block; }
    .текст-профиля button {
      display:block; margin:5px 0 0; padding:4px 0; background:transparent; color:var(--акцент);
      text-align:left; font-size:.82rem; white-space:normal; overflow-wrap:anywhere; min-width:0;
    }
    .текст-профиля button:hover { text-decoration:underline; }
    .профиль-подробно {
      color:var(--текст-основной); background:var(--фон-карточки); width:min(720px,94vw);
      max-width:94vw; max-height:90dvh; padding:0; border:1px solid var(--граница);
      border-radius:17px; box-shadow:0 20px 70px #0005; overflow-wrap:anywhere;
    }
    .профиль-подробно::backdrop { background:#080b10a6; }
    .профиль-шапка { position:sticky; top:0; display:flex; align-items:center; gap:14px; padding:18px 22px;
      background:var(--фон-карточки); border-bottom:1px solid var(--граница); z-index:1; }
    .профиль-шапка h3 { margin:0; font-size:1.16rem; }
    .профиль-шапка small,.профиль-подробно dt,.профиль-подробно time,.профиль-примечание { color:var(--текст-вторичный); font-size:.82rem; }
    .профиль-шапка .инициал-профиля { height:44px; width:44px; flex-basis:44px; font-size:1.24rem; }
    .профиль-подробно button { margin:0; font-size:.86rem; padding:9px 13px; }
    .профиль-шапка button,.профиль-проверка button { background:var(--фон-поля); color:var(--текст-основной); border:1px solid var(--граница); }
    .профиль-шапка button { margin-left:auto; }
    .профиль-подробно button:hover { border-color:var(--акцент); }
    .профиль-сведения { padding:18px 22px; }
    .профиль-сведения dl { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:14px; margin:0 0 15px; }
    .профиль-сведения dd { margin:4px 0 0; font-weight:600; }
    .резервы-шапка { display:flex; flex-wrap:wrap; gap:4px 12px; align-items:baseline; justify-content:space-between; }
    .профиль-сведения .резервы-профиля { grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px; margin:9px 0 16px; }
    .резервы-профиля div { display:flex; flex-direction:column; justify-content:space-between;
      border:1px solid var(--граница); border-radius:10px; padding:10px 12px; background:var(--фон-поля); }
    .резервы-профиля dd { font-size:1.28rem; font-variant-numeric:tabular-nums; }
    .резервы-профиля dd[data-review="true"],.профили-таблица small[data-review="true"] { color:var(--цвет-статус-предупреждение); }
    .профили-таблица .резервы-строка { display:block; }
    .профиль-проверка { display:grid; grid-template-columns:minmax(0,1fr) auto; gap:4px 16px;
      align-items:center; padding:14px 0; border-top:1px solid var(--граница); }
    .профиль-проверка button { grid-column:2; grid-row:1 / 4; }
    .профиль-проверка p { margin:0; font-size:.9rem; white-space:pre-line; }
    .профиль-проверка[data-phase="error"] p { color:var(--цвет-статус-предупреждение); }
    .профиль-примечание { margin:10px 0 14px; line-height:1.45; }
    #история-в-карточке-steam:enabled { color:inherit; background:var(--фон-поля); border:1px solid var(--граница); }
    #история-в-карточке-steam:enabled:hover { border-color:var(--акцент); }
    #выдачи-в-карточке-steam { margin:0 0 14px; border-color:var(--граница);
      background:var(--фон-поля); color:var(--цвет-статус-предупреждение); }
    #выдачи-в-карточке-steam:hover { border-color:currentColor; }
    @media (max-width:560px) {
      .профиль-шапка,.профиль-сведения { padding:14px; gap:9px; }
      .профиль-сведения .резервы-профиля { grid-template-columns:repeat(2,minmax(0,1fr)); }
      .профиль-шапка .инициал-профиля { display:none; }
      .профиль-шапка h3 { font-size:1rem; }
      .профиль-проверка { grid-template-columns:minmax(0,1fr); gap:6px; }
      .профиль-проверка button { grid-area:auto; }
      .профиль-сведения > button { width:100%; }
    }
    .текст-профиля small,.профили-таблица td small { margin-top:3px; color:var(--текст-вторичный); font-size:.75rem; font-weight:400; }
    .профили-таблица td { vertical-align:middle; }
    .статус-профиля { display:inline-flex; align-items:center; gap:7px; color:var(--текст-вторичный); }
    .статус-профиля::before { content:""; width:7px; height:7px; border-radius:50%; background:var(--текст-вторичный); }
    .статус-профиля[data-state="confirmed"] { color:var(--цвет-статус-успех); }
    .статус-профиля[data-state="confirmed"]::before { background:var(--цвет-статус-успех); }
    .статус-профиля[data-state="mismatch"],.статус-профиля[data-state="offline"] { color:var(--цвет-статус-предупреждение); }
    .статус-профиля[data-state="mismatch"]::before,.статус-профиля[data-state="offline"]::before { background:var(--цвет-статус-предупреждение); }
    .профили-действия { display:grid; grid-template-columns:minmax(220px,.55fr) minmax(0,1fr); gap:16px; align-items:end; }
    .инвентарь-загрузка-профилей { display:flex; flex-wrap:wrap; align-items:center; gap:10px; margin:0 0 16px; }
    .инвентарь-загрузка-профилей p { margin:0; color:var(--текст-вторичный); font-size:.82rem; }
    .профили-действия label { margin:0; color:var(--текст-вторичный); font-size:.82rem; }
    .профили-действия select { display:block; width:100%; margin-top:6px; }
    #профиль-фарма-asf :is(#проверить-статус-asf, #проверить-привязку-steamid-asf,
      #снять-снимок-инвентаря-steam, #статус-asf, #статус-привязки-steam-asf, #статус-инвентаря-steam) {
      display:none;
    }
    .профили-кнопки { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }
    .профили-кнопки button { min-width:0; margin:0; white-space:normal; }
    .плагины-asf-кнопки { display:flex; flex-wrap:wrap; align-items:end; gap:8px; }
    .плагины-asf-кнопки button { min-width:190px; margin:0; }
    .таблица-прокрутка:has(#строки-плагинов-asf:empty) { display:none; }
    .плагины-asf-примечание { margin:14px 0 0; color:var(--текст-вторичный); font-size:.82rem; }
    .сетка-кандидатов-asf { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; margin-top:12px; }
    .карточка-кандидата-asf { min-width:0; padding:14px; border:1px solid var(--граница); border-radius:var(--радиус-элемента); background:var(--фон-поля); overflow-wrap:anywhere; }
    .сетка-кандидатов-asf > #кандидат-asfenhance { grid-column:1 / -1; }
    .карточка-кандидата-asf h4 { margin:0 0 8px; color:var(--текст-основной); }
    .карточка-кандидата-asf p { margin:8px 0; color:var(--текст-вторичный); line-height:1.5; }
    .карточка-кандидата-asf p:last-child { margin-bottom:0; }
    .карточка-кандидата-asf a { color:var(--акцент); text-underline-offset:3px; }
    .статус-кандидата-asf { color:var(--текст-основной) !important; }
    .подробности-кандидата-asf { margin-top:10px; padding-top:10px; border-top:1px solid var(--граница); }
    .подробности-кандидата-asf summary { color:var(--текст-основной); font-weight:600; cursor:pointer; }
    .подробности-кандидата-asf summary:focus-visible { outline:2px solid var(--акцент); outline-offset:3px; border-radius:3px; }
    .подробности-кандидата-asf > div { padding-top:4px; }
    #форма-снимка-gengine { max-width:48rem; }
    #форма-снимка-gengine button, #форма-подготовки-gengine button { justify-self:start; }
    #форма-подготовки-gengine { max-width:48rem; }
    .результат-сравнения-поставщиков { min-width:0; margin-top:14px; padding:16px; border:1px solid var(--граница); border-radius:14px; background:color-mix(in srgb,var(--фон-поля) 72%,var(--фон-карточки)); overflow-wrap:anywhere; }
    .сравнение-заголовок { margin:0 0 12px; color:var(--текст-основной); font-size:1.04rem; }
    .сравнение-сводка { margin:8px 0; color:var(--текст-вторичный); line-height:1.5; overflow-wrap:anywhere; }
    .сравнение-кандидаты { display:grid; gap:9px; margin:12px 0 0; padding:0; list-style:none; }
    .кандидат-поставщика { min-width:0; padding:12px 14px; border:1px solid var(--граница); border-radius:12px; background:var(--фон-карточки); color:var(--текст-основной); line-height:1.5; overflow-wrap:anywhere; }
    .сравнение-предупреждение { margin:14px 0 0; padding:12px 14px; border-left:3px solid var(--акцент); border-radius:8px; background:color-mix(in srgb,var(--акцент) 10%,var(--фон-карточки)); color:var(--текст-вторичный); line-height:1.5; overflow-wrap:anywhere; }
    .таблица-заказов table { min-width:920px; table-layout:fixed; }
    .таблица-заказов th, .таблица-заказов td { white-space:normal; vertical-align:top; overflow-wrap:anywhere; }
    .таблица-заказов th:nth-child(1) { width:27%; }
    .таблица-заказов th:nth-child(2) { width:19%; }
    .таблица-заказов th:nth-child(3) { width:27%; }
    .таблица-заказов th:nth-child(4) { width:27%; }
    .ячейка-заказа, .ячейка-товара, .ячейка-состояния, .ячейка-проверки { display:grid; justify-items:start; gap:6px; min-width:0; }
    .ячейка-заказа strong, .ячейка-товара strong { color:var(--текст-основной); font-weight:700; }
    .ячейка-заказа small, .ячейка-товара small, .ячейка-состояния small { color:var(--текст-вторичный); line-height:1.45; }
    .ячейка-проверки small { color:var(--текст-вторичный); line-height:1.45; }
    .метка-состояния-заказа { display:inline-flex; align-items:center; max-width:100%; padding:4px 8px; border:1px solid var(--граница); border-radius:999px; background:var(--фон-поля); color:var(--текст-основной); font-size:.8rem; font-weight:650; line-height:1.35; }
    .ячейка-проверки button { min-height:32px; margin:3px 0 0; padding:5px 10px; border:1px solid var(--граница); background:var(--фон-поля); color:var(--текст-основной); font-size:.8rem; }
    .строка-истории-заказа td { padding:16px 20px; background:color-mix(in srgb,var(--фон-поля) 72%,var(--фон-карточки)); }
    .строка-истории-заказа ul { display:grid; gap:8px; margin:0; }
    .строка-истории-заказа li { display:flex; flex-wrap:wrap; justify-content:space-between; gap:6px 16px; padding:8px 0; border-bottom:1px solid var(--граница); }
    .карточка-плана-выдачи { display:grid; gap:12px; min-width:0; }
    .карточка-плана-выдачи dl { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(150px,100%),1fr)); gap:8px; margin:0; }
    .карточка-плана-выдачи dl > div { background:var(--фон-карточки); border:1px solid var(--граница); border-radius:8px; padding:9px 12px; }
    .карточка-плана-выдачи dt, .карточка-плана-выдачи small { color:var(--текст-вторичный); font-size:.8rem; }
    .карточка-плана-выдачи dd { margin:3px 0 0; font-weight:650; overflow-wrap:anywhere; }
    .профили-диагностика { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; margin-top:14px; }
    .профили-диагностика p { min-width:0; margin:0; padding:11px 12px; border:1px solid var(--граница); border-radius:9px; background:var(--фон-поля); font-size:.82rem; }
    .профили-dotnet { display:grid; gap:8px; margin-top:14px; padding:12px; border:1px solid var(--граница); border-radius:10px; background:var(--фон-поля); }
    .сетка-системы-asf { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:14px; align-items:start; margin-top:14px; }
    .сетка-системы-asf .профили-dotnet { min-width:0; margin-top:0; }
    .профили-dotnet h4,.профили-dotnet p { margin:0; }
    .профили-dotnet p { color:var(--текст-вторичный); font-size:.84rem; }
    .профили-dotnet button { justify-self:start; }
    #поля-удалённых-asf, #редактор-удалённых-asf fieldset { min-width:0; border:1px solid var(--граница); border-radius:8px; padding:10px; }
    #поля-удалённых-asf[hidden] { display:none; }
    #редактор-удалённых-asf { display:grid; gap:10px; margin-bottom:10px; }
    #редактор-удалённых-asf fieldset { display:grid; gap:8px; }
    #редактор-удалённых-asf label { display:grid; gap:4px; min-width:0; }
    #редактор-удалённых-asf input { width:100%; min-width:0; }
    #редактор-удалённых-asf button, #добавить-удалённый-asf {
      background:var(--фон-поля); color:var(--текст-основной); border-color:var(--граница);
    }
    #редактор-удалённых-asf button:hover { border-color:#c96c65; color:var(--текст-основной); }
    #панель-процесса-asf[hidden] { display:none; }
    .профили-инвентарь { margin-top:14px; }
    #демо-сценарий-склада-steam[hidden] { display:none; }
    .профили-инвентарь h3 { margin:0 0 10px; }
    .профили-панели .профили-действия { grid-template-columns:minmax(0,1fr); gap:10px; }
    .профили-панели :is(.профили-кнопки,.инвентарь-загрузка-профилей) button { padding:8px 12px; font-size:.86rem; }
    .профили-панели :is(.профили-кнопки,.инвентарь-загрузка-профилей) button:enabled {
      background:var(--фон-поля); color:inherit; border-color:var(--граница);
    }
    .профили-панели .профили-кнопки button:hover:enabled,.инвентарь-загрузка-профилей button:hover { border-color:var(--акцент); }
    .профили-панели #снять-снимок-инвентаря-steam { grid-column:1 / -1; }
    .профили-панели .профили-диагностика { grid-template-columns:repeat(2,minmax(0,1fr)); }
    .диагностика-инвентаря { margin-top:14px; }
    .диагностика-инвентаря summary { cursor:pointer; font-size:.85rem; color:var(--текст-вторичный); }
    .профили-панели .пояснение-инвентаря { margin:8px 0 12px; font-size:.86rem; }
    #сверка-резервов-steam { display:flex; flex-direction:column; gap:12px; overflow-wrap:anywhere; }
    #сверка-резервов-steam .обзор-заголовок { flex-wrap:wrap; margin:0; }
    #сверка-резервов-steam p { margin:0; font-size:.85rem; }
    #сверка-резервов-steam[data-state="ok"] { --сигнал:var(--цвет-статус-успех); }
    #сверка-резервов-steam[data-state="review"] { --сигнал:var(--цвет-статус-предупреждение); }
    #сверка-резервов-steam[data-state="error"] { --сигнал:var(--цвет-статус-ошибка); }
    #сверка-резервов-steam [data-warning="true"] { color:var(--сигнал); font-weight:700; }
    #сверка-резервов-steam #статус-сверки-steam {
      color:var(--сигнал,var(--текст-вторичный)); padding:5px 10px; border-radius:20px; font-weight:600;
      background:color-mix(in srgb,currentColor 9%,transparent);
    }
    .итоги-сверки { display:grid; gap:10px; grid-template-columns:repeat(2,minmax(0,1fr)); }
    .итоги-сверки .профили-метрика { padding:12px 15px; }
    .итоги-сверки strong { font-size:1.55rem; margin-bottom:0; }
    #сверка-резервов-steam table { font-size:.85rem; font-variant-numeric:tabular-nums; }
    #сверка-резервов-steam :is(th,td) { white-space:normal; padding:10px; text-align:right; }
    #сверка-резервов-steam th:first-child { text-align:left; }
    #сверка-резервов-steam tbody th { background:transparent; font-weight:500; }
    #сверка-резервов-steam tbody tr:last-child th { border-bottom:0; }
    .действие-сверки,.фильтр-снимка { display:flex; align-items:center; flex-wrap:wrap; justify-content:space-between; gap:10px; }
    .действие-сверки { margin-top:auto; }
    .действие-сверки button { margin:0; }
    .действие-сверки time,.фильтр-снимка span { color:var(--текст-вторичный); font-size:.82rem; }
    .фильтр-снимка { margin-bottom:12px; justify-content:flex-start; gap:12px 20px; }
    .метки-обмена { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:10px; margin:16px 0; }
    .метки-обмена strong { font-variant-numeric:tabular-nums; }
    #перемещение-steam { overflow-wrap:anywhere; }
    #перемещение-steam .обзор-заголовок { flex-wrap:wrap; margin-bottom:10px; }
    #перемещение-steam .обзор-заголовок h3 { margin:0; }
    .маршрут-перемещения { display:grid; grid-template-columns:minmax(0,1fr) 24px minmax(0,1fr) auto; align-items:end; gap:14px; }
    .маршрут-перемещения :is(label,button) { margin:0; min-width:0; }
    .маршрут-перемещения select { display:block; width:100%; min-width:0; margin:6px 0 0; min-height:42px; }
    .маршрут-перемещения svg { margin-bottom:10px; color:var(--акцент); }
    #перемещение-steam .действие-сверки { font-size:.88rem; }
    #перемещение-steam [data-move="кандидаты"] { color:var(--акцент); }
    #перемещение-steam[data-state="error"] [role="status"] { color:var(--цвет-статус-ошибка); }
    #история-профиля-steam { scroll-margin-top:100px; overflow-wrap:anywhere; }
    #история-профиля-steam .обзор-заголовок { flex-wrap:wrap; }
    #история-профиля-steam :is(h3,button) { margin:0; }
    #вид-истории-steam { display:flex; flex-wrap:wrap; gap:4px; background:var(--фон-поля); padding:4px; border-radius:12px; }
    #вид-истории-steam button { min-height:34px; font-size:.86rem; padding:6px 12px; }
    #вид-истории-steam button[aria-pressed="false"] { background:transparent; color:var(--текст-вторичный); }
    #вид-истории-steam button[aria-pressed="true"] { background:var(--фон-карточки); color:inherit; border-color:var(--акцент); }
    #история-профиля-steam .фильтр-снимка { margin-bottom:0; }
    #источник-журнала-steam:not([hidden]) { display:flex; flex-wrap:wrap; gap:8px 18px; margin:0 0 16px;
      font-size:.86rem; padding:12px 14px; background:var(--фон-поля); border-radius:10px; }
    #источник-журнала-steam span:first-child { font-variant-numeric:tabular-nums; }
    #история-профиля-steam .фильтр-снимка select { width:auto; }
    #история-профиля-steam [role="status"] { font-size:.88rem; margin:14px 0 0; }
    #история-профиля-steam .таблица-прокрутка { margin-top:14px; max-height:min(56vh,660px); overflow:auto; }
    #история-профиля-steam th { position:sticky; top:0; background:var(--фон-поля); }
    #страницы-истории-steam:not([hidden]) { display:flex; gap:8px; align-items:center; margin-left:auto; }
    #страницы-истории-steam button { padding:7px 12px; font-size:.86rem; }
    #страницы-истории-steam button:enabled { color:inherit; border-color:var(--граница); background:var(--фон-поля); }
    #страницы-истории-steam button:enabled:hover { border-color:var(--акцент); }
    #страницы-истории-steam button:disabled { opacity:.58; }
    #страницы-истории-steam span { min-width:78px; text-align:center; font-variant-numeric:tabular-nums; }
    #история-профиля-steam .таблица-прокрутка[hidden] { display:none; }
    #история-профиля-steam td { white-space:normal; font-size:.88rem; }
    #история-профиля-steam td time { display:block; font-size:.82rem; margin-top:5px;
      color:var(--текст-вторичный); font-variant-numeric:tabular-nums; }
    #история-профиля-steam td small { display:block; font-size:.82rem; margin-top:5px; line-height:1.45;
      color:var(--текст-вторичный); }
    #история-профиля-steam td:first-child { font-variant-numeric:tabular-nums; color:var(--текст-вторичный); }
    #история-профиля-steam td:last-child span { padding:4px 9px; display:inline-block; width:fit-content;
      border-radius:8px; background:var(--фон-поля); font-size:.82rem; font-weight:600; }
    #история-профиля-steam [data-state="review"] { color:var(--цвет-статус-предупреждение); }
    #история-профиля-steam [data-state="done"] { color:var(--цвет-статус-успех); }
    @media (max-width:760px) {
      #история-профиля-steam { scroll-margin-top:235px; }
      #история-профиля-steam button { width:100%; }
      #вид-истории-steam { width:100%; }
      #вид-истории-steam button { flex:1 1 auto; width:auto; padding-inline:6px; }
      #история-профиля-steam .фильтр-снимка label { width:100%; flex-wrap:wrap; }
      #история-профиля-steam .фильтр-снимка select { flex:1; }
      #страницы-истории-steam:not([hidden]) { width:100%; gap:4px; }
      #страницы-истории-steam button { flex:1; padding-inline:4px; }
      #история-профиля-steam tbody td { grid-template-columns:88px minmax(0,1fr); }
      #история-профиля-steam tbody td small { grid-column:1 / -1; margin-top:0; }
    }
    @media (max-width:1000px) {
      .маршрут-перемещения { grid-template-columns:minmax(0,1fr); gap:10px; }
      .маршрут-перемещения svg { display:none; }
    }
    .метки-обмена .профили-метрика { overflow-wrap:anywhere; }
    #таблица-снимка-steam tr[data-exchange="yes"] td:last-child { color:var(--цвет-статус-успех); }
    #таблица-снимка-steam tr[data-exchange="no"] td:last-child { color:var(--цвет-статус-предупреждение); }
    #таблица-снимка-steam tr[data-exchange="unknown"] td:last-child { color:var(--текст-вторичный); }
    #таблица-снимка-steam tr td:last-child { font-weight:600; }
    .фильтр-снимка label { display:flex; align-items:center; gap:10px; margin:0; min-width:0; max-width:100%; }
    .фильтр-снимка select { min-width:0; width:min(270px,100%); }
    #таблица-снимка-steam td { white-space:normal; overflow-wrap:anywhere; }
    #таблица-снимка-steam tr[hidden] { display:none; }
    @media (max-width:640px) {
      .метки-обмена { grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }
      .метки-обмена .профили-метрика { padding:10px; }
      #таблица-снимка-steam table { table-layout:fixed; }
      #таблица-снимка-steam :is(th,td) { white-space:normal; padding:8px 4px; font-size:.78rem; }
      #таблица-снимка-steam th:nth-child(3) { width:17%; }
      #таблица-снимка-steam th:nth-child(4) { width:23%; }
      .профили-панели .профили-диагностика { grid-template-columns:1fr; }
      #сверка-резервов-steam :is(th,td) { padding:8px 4px; font-size:.78rem; }
      .фильтр-снимка select { width:100%; }
      .фильтр-снимка label,.действие-сверки button { width:100%; }
    }
    .faq-preview-form { display:grid; grid-template-columns:minmax(0,1fr); gap:8px; max-width:820px; margin:14px 0; }
    .faq-preview-form label { margin:0; color:var(--текст-вторичный); font-size:.82rem; }
    #метка-сохранения-наблюдений { display:flex; align-items:center; gap:9px; }
    #метка-сохранения-наблюдений input[type="checkbox"] { flex:none; width:18px; height:18px; min-height:0; margin:0; padding:0; accent-color:var(--акцент); }
    #метка-сохранения-наблюдений[hidden] { display:none; }
    #действия-журнала-лотов[hidden] { display:none; }
    #журнал-черновиков pre { white-space:pre-wrap; overflow-wrap:anywhere; }
    #панель-правил-лотов[hidden], #подготовить-по-правилам[hidden] { display:none; }
    #панель-правил-лотов { margin:14px 0; }
    #панель-правил-лотов summary { cursor:pointer; font-weight:650; }
    .ручные-поля-лотов { display:grid; gap:8px; }
    .ручные-поля-лотов[hidden], #ручной-режим-лотов[hidden] { display:none; }
    .faq-preview-form select,.faq-preview-form textarea { width:100%; margin:0; }
    .faq-preview-form textarea { min-height:7.5rem; resize:vertical; padding:10px 12px; border:1px solid var(--граница); border-radius:10px; background:var(--фон-поля); color:inherit; font:inherit; }
    #faq-stage-fields { min-width:0; border:0; padding:0; }
    #faq-stage-fields .параметр-помощника { display:flex; align-items:center; gap:9px; }
    #faq-stage-fields button { justify-self:start; }
    #faq-stage-fields textarea { min-height:4rem; }
    #faq-stage-conflict-details { white-space:pre-wrap; overflow-wrap:anywhere; max-height:18rem; overflow:auto; }
    .параметр-помощника { display:flex; align-items:center; gap:9px; margin:0; }
    .параметр-помощника input[type="checkbox"] { width:18px; height:18px; min-height:0; margin:0; padding:0; accent-color:var(--акцент); }
    #проверить-помощника { justify-self:start; }
    .faq-preview-answer { margin:0; font-weight:650; }
    .faq-редактор-сетка { display:grid; grid-template-columns:minmax(0,1fr); gap:16px; margin:12px 0 18px; }
    .faq-редактор-сетка > .card { min-width:0; margin:0; }
    @media (min-width:1440px) {
      .faq-редактор-сетка { grid-template-columns:repeat(2,minmax(0,1fr)); align-items:start; }
    }
    .playerok-inbox-grid { display:grid; grid-template-columns:minmax(220px,.8fr) minmax(0,1.2fr); gap:14px; margin-top:14px; }
    .playerok-inbox-pane { min-width:0; border:1px solid var(--граница); border-radius:12px; padding:12px; }
    .playerok-inbox-pane h4 { margin:0 0 10px; }
    .playerok-inbox-list,.playerok-inbox-messages { display:grid; gap:8px; max-height:420px; overflow:auto; }
    .playerok-chat-button { display:grid; gap:4px; width:100%; text-align:left; white-space:normal; background:var(--фон-поля); color:var(--текст-основной); border-color:var(--граница); }
    .playerok-chat-button[aria-pressed="true"] { border-color:var(--акцент); background:color-mix(in srgb,var(--акцент) 14%,var(--фон-поля)); }
    .playerok-chat-preview,.playerok-message-date { color:var(--текст-вторичный); font-size:.82rem; }
    .playerok-message-date { display:block; margin-top:3px; }
    .playerok-message { overflow-wrap:anywhere; border-bottom:1px solid var(--граница); padding:8px 0; }
    .playerok-message p { margin:6px 0; white-space:pre-wrap; }
    #funpay-index-list .playerok-chat-button { min-width:0; overflow-wrap:anywhere; }
    #funpay-inbox-form { display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:end; max-width:620px; }
    #funpay-inbox-form label { grid-column:1 / -1; }
    #funpay-inbox-form input { width:100%; min-width:0; margin:0; }
    .playerok-message button { background:var(--фон-карточки); color:inherit; border-color:var(--граница); }
    @media (max-width:560px) { #funpay-inbox-form { grid-template-columns:minmax(0,1fr); } }
    @media (max-width: 760px) {
      .профили-заголовок { flex-direction:column; }
      .инвентарь-загрузка-профилей { align-items:stretch; flex-direction:column; }
      .playerok-inbox-grid { grid-template-columns:minmax(0,1fr); }
      .инвентарь-загрузка-профилей button { width:100%; }
      .профили-метрики { grid-template-columns:1fr; }
      .профили-фильтры,.профили-метки,.профили-действия,.профили-диагностика,.профили-кнопки { grid-template-columns:1fr; }
      .плагины-asf-кнопки { display:grid; grid-template-columns:1fr; }
      .плагины-asf-кнопки button { width:100%; min-width:0; }
      .сетка-кандидатов-asf { grid-template-columns:minmax(0,1fr); }
      .сетка-кандидатов-asf > #кандидат-asfenhance { grid-column:auto; }
      .сетка-системы-asf { grid-template-columns:minmax(0,1fr); }
      .профили-заголовок .кнопка-загрузки { width:100%; }
      .профили-метки button { width:100%; white-space:normal; }
      .профили-таблица { overflow:visible; border:0; border-radius:0; }
      .профили-таблица table { display:block; width:100%; min-width:0; table-layout:fixed; }
      .профили-таблица thead { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); clip-path:inset(50%); white-space:nowrap; border:0; }
      .профили-таблица tbody { display:grid; gap:10px; }
      .профили-таблица tbody tr { display:grid; min-width:0; border:1px solid var(--граница); border-radius:11px; background:var(--фон-карточки); }
      .профили-таблица tbody td { display:grid; grid-template-columns:minmax(0,100px) minmax(0,1fr); align-items:start; gap:8px; min-width:0; padding:10px 12px; border-bottom:1px solid var(--граница); white-space:normal; overflow-wrap:anywhere; }
      .профили-таблица tbody td:last-child { border-bottom:0; }
      .профили-таблица tbody td::before { content:attr(data-label); color:var(--текст-вторичный); font-size:.75rem; font-weight:650; }
      .профили-ячейка { min-width:0; align-items:flex-start; gap:7px; }
      .инициал-профиля { width:28px; height:28px; flex-basis:28px; }
    }
    body[data-sidebar="collapsed"] { grid-template-columns:76px minmax(0,1fr); }
    body[data-sidebar="collapsed"] nav[aria-label="Основная навигация"] { width:76px; padding-inline:8px; }
    body[data-sidebar="collapsed"] nav .бренд-текст,
    body[data-sidebar="collapsed"] nav .группа-заголовок,
    body[data-sidebar="collapsed"] nav a .название-ссылки {
      position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden;
      clip:rect(0,0,0,0); white-space:nowrap; border:0;
    }
    body[data-sidebar="collapsed"] nav .бренд { justify-content:center; padding-inline:0; }
    body[data-sidebar="collapsed"] nav .группа-переключатель { justify-content:center; min-height:30px; padding:0; }
    body[data-sidebar="collapsed"] nav .группа-заголовок { padding:0; }
    body[data-sidebar="collapsed"] nav a { justify-content:center; padding-inline:4px; font-size:0; }
    @media (min-width: 761px) and (max-width: 1750px) {
      .верхняя-панель { grid-template-columns:minmax(0,1fr); align-items:start; gap:8px; padding:8px clamp(16px,2vw,28px); }
      .бренд-приложения { width:100%; }
      .кнопки-панели { width:100%; flex-wrap:wrap; justify-content:flex-start; gap:5px; }
    }
    @media (min-width: 1320px) and (max-width: 1750px) {
      .верхняя-панель { grid-template-columns:max-content minmax(0,1fr); align-items:center; gap:12px; }
      .бренд-приложения { width:auto; }
      .кнопки-панели { justify-content:flex-end; }
      #форма-доступа > summary span, #кнопка-уведомлений > span:not(#счётчик-уведомлений),
      #переключить-тему > span, #быстрые-настройки > span, #переключить-меню > span,
      .кнопка-поиска kbd { display:none; }
      .кнопки-панели button, #форма-доступа > summary { min-width:36px; padding-inline:9px; }
    }
    @media (min-width: 1320px) and (max-width: 1650px) {
      body:not([data-sidebar="collapsed"]) .название-приложения {
        position:absolute; width:1px; height:1px; padding:0; margin:-1px;
        overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0;
      }
    }
    @media (min-width: 1320px) and (max-width: 1450px) {
      #открыть-поиск-разделов > span, #обновить-снимок > span { display:none; }
    }
    @media (max-width: 1150px) {
      .обзор-метрики { grid-template-columns:repeat(4,minmax(0,1fr)); }
      .обзор-метрика { grid-column:span 2; }
      .автоматизация-сетка { grid-template-columns:repeat(2,minmax(0,1fr)); }
      .обзор-сетка { grid-template-columns:minmax(0,1fr); }
      .обзор-заказы { grid-column:auto; }
    }
    @media (max-width: 760px) {
      .пропустить-к-содержимому { left: 8px; }
      .обзор-метрики { grid-template-columns:repeat(2,minmax(0,1fr)); }
      .обзор-метрика { grid-column:auto; }
      .обзор-тренд .обзор-график svg { height:110px; }
      .обзор-тренд .обзор-график text { font-size:20px; }
      body, body[data-sidebar="collapsed"] { display:block; padding:0; }
      nav[aria-label="Основная навигация"], body[data-sidebar="collapsed"] nav[aria-label="Основная навигация"] {
        position:relative; top:auto; z-index:3; display:flex; flex-direction:column; align-items:stretch; width:100%; height:auto; max-height:none;
        gap:6px; padding:8px 12px; overflow:visible; border-right:0; border-bottom:1px solid var(--граница);
      }
      nav .бренд { display:none; }
      nav .выбор-мобильной-группы { display:block; width:100%; min-height:38px; padding:7px 10px; border:1px solid var(--граница); border-radius:9px; background:var(--фон-карточки); color:inherit; font:inherit; }
      nav .группа { display:none; margin:0; }
      nav .группа[data-mobile-active="true"] { display:block; }
      nav .группа[data-mobile-active="true"][data-mobile-singleton="true"] .группа-ссылки { display:none; }
      nav .группа-переключатель { display:none; }
      nav .группа-ссылки { display:flex; flex-wrap:wrap; align-items:stretch; gap:5px; }
      nav .группа-ссылки[hidden] { display:none; }
      nav .группа-ссылки a { flex:0 1 auto; max-width:100%; min-height:38px; font-size:.86rem !important; }
      nav .подсказка-прокрутки-навигации { display:none !important; }
      nav a .название-ссылки {
        display:inline !important; position:static; width:auto; height:auto; margin:0; padding:0;
        overflow:visible; clip:auto; white-space:normal; border:0;
      }
      .оболочка { min-height:calc(100vh - 68px); }
      .верхняя-панель { min-height:60px; grid-template-columns:minmax(0,1fr); gap:8px; padding:8px 14px; }
      .бренд-приложения { width:100%; }
      .кнопки-панели { width:100%; flex-wrap:wrap; justify-content:flex-start; gap:5px; }
      .кнопки-панели button, #форма-доступа > summary { min-width:36px; padding:7px 8px; }
      .название-приложения { font-size:.9rem; }
      #режим-режима, #состояние-снимка, #состояние-сервисов { min-height:28px; padding:4px 7px; font-size:.68rem; }
      #центр-уведомлений, #форма-доступа > form { right:0; }
      .рабочая-область { padding:18px 14px 32px; }
      .steam-обзор-метрики { grid-template-columns:minmax(0,1fr); }
      .обзор-управление { align-items:flex-start; flex-direction:column; gap:12px; }
      .обзор-фильтры { justify-content:flex-start; }
      .кнопки-панели button { font-size:0; }
      .кнопки-панели button span { font-size:.8rem; }
      .обзор-сетка { grid-template-columns:minmax(0,1fr); }
      .обзор-заказы { grid-column:auto; }
      .обзор-сервисы { grid-template-columns:minmax(0,1fr); }
      .автоматизация-вступление { grid-template-columns:minmax(0,1fr); align-items:start; }
      .автоматизация-вступление p:last-child { grid-column:auto; }
      .автоматизация-метка { grid-row:auto; width:fit-content; }
      .автоматизация-сетка { grid-template-columns:minmax(0,1fr); }
      .обзор-заголовок { align-items:flex-start; }
      .обзор-заголовок-сервисов { flex-direction:column; gap:4px; }
      .система-карточка { gap:18px; padding:15px; }
      .система-шапка { align-items:flex-start; padding:15px; }
      .система-метрики { grid-template-columns:repeat(2,minmax(0,1fr)); gap:9px; }
      .система-метрика { padding:13px; }
      .система-метрика strong { font-size:1.3rem; }
      .система-подробности { grid-template-columns:minmax(0,1fr); }
    }
    .система-карточка { display:grid; gap:24px; padding:clamp(18px,2vw,28px); }
    .система-шапка { display:flex; align-items:center; justify-content:space-between; gap:20px; padding:18px 20px; border:1px solid var(--граница); border-left:3px solid var(--акцент); border-radius:12px; background:color-mix(in srgb,var(--акцент) 7%,var(--фон-поля)); }
    .система-шапка > div { display:grid; gap:6px; }
    .система-метка { margin:0; color:var(--текст-вторичный); font-size:.8rem; font-weight:650; letter-spacing:.035em; text-transform:uppercase; }
    .система-статус-значение { display:inline-flex; align-items:center; width:fit-content; padding:5px 11px; border:1px solid var(--граница); border-radius:999px; background:var(--фон-карточки); font-size:.9rem; }
    .система-пояснение { margin:0; color:var(--текст-вторичный); font-size:.88rem; }
    .система-метрики { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; }
    .система-метрика { display:grid; align-content:start; gap:9px; min-width:0; padding:16px; border:1px solid var(--граница); border-radius:12px; background:var(--фон-карточки); }
    .система-метрика span { color:var(--текст-вторичный); font-size:.84rem; }
    .система-метрика strong { overflow-wrap:anywhere; font-size:1.55rem; line-height:1.15; }
    .система-секция { display:grid; gap:12px; min-width:0; }
    .система-секция-заголовок { display:flex; align-items:baseline; justify-content:space-between; gap:12px; }
    .система-секция h3 { margin:0; font-size:1rem; }
    .система-секция-заголовок small { color:var(--текст-вторичный); }
    #советы-помощника, #ответ-помощника { display:grid; gap:9px; margin:0; padding:0; }
    #советы-помощника > li, #ответ-помощника > li { display:grid; justify-content:stretch; align-items:start; gap:6px; min-width:0; margin:0; padding:12px 14px; border:1px solid var(--граница); border-left:3px solid color-mix(in srgb,var(--акцент) 72%,var(--граница)); border-radius:10px; background:var(--фон-поля); line-height:1.45; overflow-wrap:anywhere; }
    .карточка-совета-помощника-тема { font-size:.9rem; }
    .карточка-совета-помощника-текст { margin:0; line-height:1.45; }
    .карточка-совета-помощника-действие { margin:0; padding-top:6px; border-top:1px solid var(--граница); color:var(--текст-вторичный); font-size:.84rem; line-height:1.45; }
    .карточка-совета-помощника-действие strong { color:var(--текст-основной); }
    .система-подробности { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; }
    .система-подробности p { min-width:0; margin:0; padding:13px 15px; border:1px solid var(--граница); border-radius:10px; background:var(--фон-поля); line-height:1.5; overflow-wrap:anywhere; }
    #компоненты { display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr)); gap:12px; margin:0; padding:0; list-style:none; }
    #компоненты li { display:flex; flex-direction:column; align-items:flex-start; gap:9px; min-width:0; padding:15px; border:1px solid var(--граница); border-radius:12px; background:var(--фон-карточки); }
    #компоненты li span { width:100%; font-weight:650; overflow-wrap:anywhere; }
    #компоненты li strong { display:inline-flex; align-items:center; min-height:26px; padding:3px 9px; border:1px solid var(--граница); border-radius:999px; background:var(--фон-поля); font-size:.78rem; line-height:1.25; }
    #компоненты li small { flex:0 1 auto; align-self:stretch; width:auto; min-width:0; color:var(--текст-вторичный); line-height:1.45; overflow-wrap:anywhere; }
    #компоненты li small:empty { display:none; }
    .система-обновлено { margin:0; padding-top:14px; border-top:1px solid var(--граница); color:var(--текст-вторичный); font-size:.8rem; overflow-wrap:anywhere; }
    @media (max-width: 760px) {
      .система-карточка { gap:18px; padding:15px; }
      .система-шапка { align-items:flex-start; flex-direction:column; padding:15px; }
      .система-метрики { grid-template-columns:repeat(2,minmax(0,1fr)); gap:9px; }
      .система-метрика { padding:13px; }
      .система-метрика strong { font-size:1.3rem; }
      .система-подробности { grid-template-columns:minmax(0,1fr); }
    }
    @media (max-width: 360px) {
      .система-метрики { grid-template-columns:minmax(0,1fr); }
      .система-секция-заголовок { align-items:flex-start; flex-direction:column; }
    }
    @media (max-width: 760px) {
      .таблица-заказов { overflow:visible; border:0; border-radius:0; }
      .таблица-заказов table { display:block; min-width:0; width:100%; }
      .таблица-заказов thead { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); clip-path:inset(50%); white-space:nowrap; border:0; }
      .таблица-заказов tbody { display:grid; gap:10px; }
      .таблица-заказов tbody tr:not(.строка-истории-заказа) { display:grid; border:1px solid var(--граница); border-radius:11px; background:var(--фон-карточки); }
      .таблица-заказов tbody tr:not(.строка-истории-заказа) td { display:grid; grid-template-columns:74px minmax(0,1fr); align-items:start; gap:10px; padding:10px 12px; border-bottom:1px solid var(--граница); }
      .таблица-заказов tbody tr:not(.строка-истории-заказа) td:last-child { border-bottom:0; }
      .таблица-заказов tbody tr:not(.строка-истории-заказа) td::before { content:attr(data-label); color:var(--текст-вторичный); font-size:.75rem; font-weight:650; }
      .ячейка-заказа, .ячейка-товара, .ячейка-состояния, .ячейка-проверки { gap:5px; }
      .строка-истории-заказа { display:block !important; }
      .строка-истории-заказа td { display:block; border:1px solid var(--граница); border-radius:10px; }
      .строка-истории-заказа td::before { content:none; }
    }
    @media (max-width: 760px) {
      :is(.таблица-склада, .каталог-таблица) { overflow:visible; border:0; border-radius:0; }
      :is(.таблица-склада, .каталог-таблица) table { display:block; min-width:0; width:100%; table-layout:fixed; }
      :is(.таблица-склада, .каталог-таблица) thead { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); clip-path:inset(50%); white-space:nowrap; border:0; }
      :is(.таблица-склада, .каталог-таблица) tbody { display:grid; gap:10px; }
      :is(.таблица-склада, .каталог-таблица) tbody tr { display:grid; min-width:0; border:1px solid var(--граница); border-radius:11px; background:var(--фон-карточки); }
      :is(.таблица-склада, .каталог-таблица) tbody td { display:grid; grid-template-columns:120px minmax(0,1fr); align-items:start; gap:10px; min-width:0; padding:10px 12px; border-bottom:1px solid var(--граница); white-space:normal; overflow-wrap:anywhere; }
      :is(.таблица-склада, .каталог-таблица) tbody td:last-child { border-bottom:0; }
      :is(.таблица-склада, .каталог-таблица) tbody td::before { content:attr(data-label); color:var(--текст-вторичный); font-size:.75rem; font-weight:650; }
      .каталог-таблица tbody td { grid-template-columns: minmax(0, 34%) minmax(0, 1fr); padding:8px 10px; }
      .каталог-таблица tbody td:nth-child(4) { white-space:normal; }
      .каталог-статус { justify-self:start; white-space:normal; max-width:100%; }
    }
    @media (max-width: 760px) {
      #queue-review-table { overflow:visible; border:0; border-radius:0; }
      #queue-review-table table { display:block; min-width:0; width:100%; table-layout:fixed; }
      #queue-review-table thead { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); clip-path:inset(50%); white-space:nowrap; border:0; }
      #queue-review-table tbody { display:grid; gap:10px; }
      #queue-review-table tbody tr { display:grid; min-width:0; border:1px solid var(--граница); border-radius:11px; background:var(--фон-карточки); }
      #queue-review-table tbody td { display:grid; grid-template-columns:90px minmax(0,1fr); align-items:start; gap:10px; min-width:0; padding:10px 12px; border-bottom:1px solid var(--граница); white-space:normal; overflow-wrap:anywhere; }
      #queue-review-table tbody td:last-child { border-bottom:0; }
      #queue-review-table tbody td::before { content:attr(data-label); color:var(--текст-вторичный); font-size:.75rem; font-weight:650; }
    }
    .сводка-funpay-заголовок, .сводка-playerok-заголовок { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:8px 16px; }
    .сводка-funpay-заголовок h3, .сводка-playerok-заголовок h3 { margin:0; font-size:1.05rem; }
    .сводка-funpay-источник, .сводка-playerok-источник { margin:8px 0 0; color:var(--текст-вторичный); font-size:.85rem; }
    .сводка-funpay-метрики, .сводка-playerok-метрики, .сводка-playerok-уведомления { display:grid; gap:12px; margin:18px 0; }
    .сводка-funpay-метрики { grid-template-columns:repeat(2,minmax(0,1fr)); }
    .сводка-playerok-метрики, .сводка-playerok-уведомления { grid-template-columns:repeat(3,minmax(0,1fr)); }
    .сводка-funpay-метрика, .сводка-playerok-метрика { display:grid; align-content:start; gap:9px; min-width:0; padding:16px; border:1px solid var(--граница); border-radius:12px; background:var(--фон-поля); }
    .сводка-funpay-метрика dt, .сводка-playerok-метрика dt { color:var(--текст-вторичный); font-size:.82rem; }
    .сводка-funpay-метрика dd, .сводка-playerok-метрика dd { min-width:0; margin:0; font-size:1.35rem; font-weight:700; overflow-wrap:anywhere; }
    .сводка-funpay-подробности, .сводка-playerok-подробности { margin:0; color:var(--текст-вторичный); line-height:1.55; overflow-wrap:anywhere; }
    .сводка-площадки-действия { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:12px; margin-top:18px; padding-top:16px; border-top:1px solid var(--граница); }
    .сводка-площадки-действия p { margin:0; color:var(--текст-вторичный); font-size:.88rem; }
    .панель-лотов { display:flex; flex-wrap:wrap; align-items:end; gap:12px; }
    .панель-лотов select { min-width: min(185px, 100%); }
    @media (max-width: 760px) {
      .сводка-funpay-метрики { grid-template-columns:minmax(0,1fr); gap:9px; margin:14px 0; }
      .сводка-playerok-метрики, .сводка-playerok-уведомления { grid-template-columns:repeat(2,minmax(0,1fr)); gap:9px; margin:14px 0; }
      .сводка-funpay-метрика, .сводка-playerok-метрика { padding:13px 14px; }
    }
    @media (max-width: 360px) {
      .сводка-playerok-метрики, .сводка-playerok-уведомления { grid-template-columns:minmax(0,1fr); }
    }
    .диалог-поиска-разделов {
      width:min(620px,calc(100vw - 28px)); max-height:min(78vh,680px); margin:min(13vh,128px) auto auto; padding:0;
      overflow:hidden; border:1px solid var(--граница); border-radius:18px; background:var(--фон-карточки);
      color:var(--текст-основной); box-shadow:0 28px 90px rgb(0 0 0 / 42%);
    }
    .визуально-скрытый { position:absolute; width:1px; height:1px; padding:0; margin:-1px; overflow:hidden; clip:rect(0,0,0,0); white-space:nowrap; border:0; }
    .диалог-поиска-разделов::backdrop { background:rgb(5 7 9 / 64%); backdrop-filter:blur(3px); }
    .поиск-заголовок { display:flex; align-items:flex-start; justify-content:space-between; gap:16px; padding:22px 24px 14px; }
    .поиск-заголовок h2 { margin:0; font-size:1.12rem; }
    .поиск-заголовок p { margin:5px 0 0; font-size:.84rem; }
    .поиск-закрыть { display:grid; place-items:center; flex:0 0 34px; width:34px; height:34px; padding:0; border:1px solid var(--граница); border-radius:9px; background:var(--фон-поля); color:inherit; font:inherit; font-size:1.2rem; cursor:pointer; }
    .поиск-поле { display:flex; align-items:center; gap:10px; margin:0 24px; padding:0 13px; border:1px solid color-mix(in srgb,var(--акцент) 55%,var(--граница)); border-radius:12px; background:var(--фон-поля); }
    .поиск-поле svg { width:18px; height:18px; flex:0 0 18px; fill:none; stroke:var(--текст-вторичный); stroke-width:1.8; stroke-linecap:round; }
    .поиск-поле input { min-width:0; flex:1; margin:0; padding:13px 0; border:0; outline:0; background:transparent; color:inherit; font:inherit; }
    .поиск-поле input:focus-visible { outline:0; }
    .поиск-поле:focus-within { outline:3px solid color-mix(in srgb,var(--акцент) 35%,transparent); outline-offset:2px; }
    .поиск-резюме { min-height:20px; margin:13px 24px 7px; color:var(--текст-вторичный); font-size:.78rem; }
    .поиск-результаты { display:grid; gap:5px; max-height:min(48vh,400px); padding:0 14px 14px; overflow:auto; }
    .поиск-результат { display:flex; align-items:center; justify-content:space-between; gap:14px; width:100%; min-height:48px; padding:9px 12px; border:1px solid transparent; border-radius:10px; background:transparent; color:inherit; text-align:left; font:inherit; cursor:pointer; }
    .поиск-результат:hover,.поиск-результат:focus-visible { border-color:var(--граница); outline:0; background:color-mix(in srgb,var(--акцент) 11%,var(--фон-поля)); }
    .поиск-результат strong { font-size:.9rem; font-weight:650; }
    .поиск-результат span { color:var(--текст-вторичный); font-size:.75rem; }
    .поиск-подсказка-клавиш { display:flex; justify-content:flex-end; gap:14px; padding:11px 24px; border-top:1px solid var(--граница); color:var(--текст-вторичный); font-size:.73rem; }
    .поиск-подсказка-клавиш kbd { padding:2px 5px; border:1px solid var(--граница); border-radius:5px; color:var(--текст-вторичный); font:inherit; font-size:.68rem; }
    .кнопки-панели button.кнопка-поиска { gap:8px; }
    .кнопка-поиска kbd { padding:2px 5px; border:1px solid var(--граница); border-radius:5px; color:var(--текст-вторичный); font:inherit; font-size:.68rem; }
    @media (max-width: 760px) {
      .поиск-заголовок { padding:18px 18px 12px; }
      .поиск-поле { margin-inline:18px; }
      .поиск-резюме { margin-inline:18px; }
      .поиск-результаты { padding-inline:10px; }
      .поиск-подсказка-клавиш { padding-inline:18px; }
      .кнопка-поиска kbd { display:none; }
    }
    .аналитика-источники { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:14px; margin-top:16px; }
    .аналитика-источники > .карточка-источника-аналитики:last-child:nth-child(odd) { grid-column:1 / -1; width:min(100%,calc((100% - 14px) / 2)); justify-self:center; }
    .карточка-источника-аналитики { display:flex; flex-direction:column; align-items:flex-start; gap:9px; min-width:0; margin:0; }
    .карточка-источника-аналитики h3 { margin:0; font-size:1rem; }
    .карточка-источника-аналитики p { margin:0; color:var(--текст-вторичный); font-size:.86rem; line-height:1.5; }
    .карточка-источника-аналитики .кнопка-перехода { display:inline-flex; align-items:center; min-height:36px; margin-top:auto; padding:7px 11px; border:1px solid var(--граница); border-radius:9px; color:var(--текст-основной); font-size:.82rem; font-weight:650; text-decoration:none; }
    .карточка-источника-аналитики .кнопка-перехода:hover { border-color:color-mix(in srgb,var(--акцент) 60%,var(--граница)); background:color-mix(in srgb,var(--акцент) 9%,var(--фон-карточки)); }
    .карточка-источника-аналитики .кнопка-перехода:focus-visible { outline:3px solid var(--акцент); outline-offset:2px; }
    .аналитика-пояснение { margin:14px 0 0; color:var(--текст-вторичный); font-size:.82rem; }
    @media (max-width:760px) {
      .аналитика-источники { grid-template-columns:minmax(0,1fr); }
      .аналитика-источники > .карточка-источника-аналитики:last-child:nth-child(odd) { grid-column:auto; width:auto; }
    }
    #форма-импорта-поставщика { display:grid; grid-template-columns:minmax(140px, 220px) minmax(0,1fr); gap:8px 14px; align-items:center; max-width:920px; margin:14px 0; }
    #форма-импорта-поставщика label { grid-column:1; margin:0; color:var(--текст-вторичный); font-size:.85rem; }
    #форма-импорта-поставщика input, #форма-импорта-поставщика select { grid-column:2; }
    #форма-импорта-поставщика [hidden] { display:none !important; }
    #форма-импорта-поставщика input, #форма-импорта-поставщика select, #источник-импорта { min-width:0; width:100%; }
    .действия-импорта { grid-column:1 / -1; display:flex; flex-wrap:wrap; gap:8px; margin-top:6px; }
    .пакет-импорта { margin:16px 0; border-top:1px solid var(--граница); padding-top:12px; }
    .пакет-импорта summary { cursor:pointer; font-weight:650; }
    .баланс-поставщика { display:flex; flex-wrap:wrap; align-items:center; gap:8px 12px; margin:12px 0; }
    .баланс-поставщика p { flex-basis:100%; margin:0; color:var(--текст-вторичный); }
    #форма-пакета-импорта { display:grid; grid-template-columns:minmax(0,1fr); gap:10px; }
    .строка-пакета-импорта { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px 14px; padding:12px; margin:8px 0; border:1px solid var(--граница); border-radius:10px; }
    .строка-пакета-импорта h4 { grid-column:1 / -1; margin:0; overflow-wrap:anywhere; }
    .строка-пакета-импорта input { width:100%; min-width:0; }
    .строка-пакета-импорта label { grid-column:auto; display:grid; gap:4px; margin:0; font-size:.82rem; }
    #предпросмотр-пакета-импорта { white-space:pre-wrap; overflow-wrap:anywhere; }
    #описание-источника-импорта { white-space:pre-wrap; overflow-wrap:anywhere; }
    .подготовленный-товар { padding:10px 0; border-bottom:1px solid var(--граница); overflow-wrap:anywhere; }
    .действия-подготовленного { display:flex; flex-wrap:wrap; gap:8px; margin:8px 0; }
    .форма-правки-товара { display:grid; grid-template-columns:minmax(0,1fr); gap:8px; margin:10px 0; }
    .форма-правки-товара label { grid-column:auto; display:grid; gap:4px; margin:0; }
    #ручная-сверка .параметр-помощника { display:flex; align-items:center; gap:9px; }
    .история-подготовленного { white-space:pre-wrap; overflow-wrap:anywhere; }
    #предпросмотр-импорта { white-space:pre-wrap; overflow-wrap:anywhere; color:var(--текст-основной); font:inherit; line-height:1.55; }
    #предпросмотр-импорта:not(:empty) { padding:14px 18px; border:1px solid var(--граница); border-radius:12px; background:var(--фон-поля); }
    #предпросмотр-импорта:empty { display:none; }
    @media (max-width:760px) {
      #форма-импорта-поставщика { grid-template-columns:minmax(0,1fr); }
      #форма-импорта-поставщика label, #форма-импорта-поставщика input, #форма-импорта-поставщика select { grid-column:1; }
      .строка-пакета-импорта { grid-template-columns:minmax(0,1fr); }
    }
    #форма-активности-товара { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,1fr); gap:12px; align-items:end; max-width:760px; }
    #форма-активности-товара label { min-width:0; }
    #форма-активности-товара input:not([type="checkbox"]), #форма-активности-товара select { width:100%; min-width:0; }
    #форма-активности-товара button { width:auto; justify-self:start; }
    #форма-активности-товара label:has(#активность-подтверждение) { grid-column:1 / -1; }
    #форма-активности-товара label span { display:flex; align-items:center; gap:9px; }
    #активность-подтверждение { width:18px; height:18px; min-width:18px; min-height:0; margin:0; padding:0; flex:none; accent-color:var(--акцент); }
    @media (max-width:700px) { #форма-активности-товара { grid-template-columns:minmax(0,1fr); } }
    #редактор-привязок { display:grid; grid-template-columns:minmax(0,2fr) minmax(140px,1fr); gap:12px; align-items:end; }
    #редактор-привязок label { min-width:0; }
    #редактор-привязок input:not([type="checkbox"]), #редактор-привязок select { width:100%; min-width:0; }
    #редактор-загрузить, #редактор-привязок label:has(#редактор-подтверждение) { grid-column:1 / -1; }
    #редактор-привязок button { justify-self:start; width:auto; }
    #редактор-привязок label:has(#редактор-подтверждение) span { display:flex; align-items:center; gap:9px; }
    #редактор-подтверждение { width:18px; height:18px; min-width:18px; margin:0; padding:0; flex:none; accent-color:#f58232; }
    #редактор-удалить { background:transparent; color:var(--текст-основной); border:1px solid var(--граница); }
    @media (max-width:700px) { #редактор-привязок { grid-template-columns:minmax(0,1fr); } }
      #форма-цифровой-привязки { display:grid; grid-template-columns:minmax(120px, .8fr) minmax(140px, 2fr) minmax(100px, .7fr) auto; gap:12px; align-items:end; }
    #форма-цифровой-привязки > div { display:grid; min-width:0; gap:6px; }
    #форма-цифровой-привязки input, #форма-цифровой-привязки select { min-width:0; width:100%; }
    @media (max-width: 700px) {
      #форма-цифровой-привязки { grid-template-columns:minmax(0, 1fr); }
    }
</style>
</head>
<body>
  <a class="пропустить-к-содержимому" href="#основное-содержимое">К содержимому</a>
  <nav aria-label="Основная навигация" hidden>
    <div class="бренд"><span class="значок-бренда">SC</span><span class="бренд-текст">Steam Cart<br>Manager</span></div>
    <select class="выбор-мобильной-группы" id="выбор-группы-навигации" aria-label="Группа разделов"></select>
    <section class="группа" data-nav-group="основное" data-group-label="Главное" aria-label="Главное">
      <button class="группа-переключатель" type="button" aria-expanded="true" aria-controls="содержимое-группы-основное" aria-label="Свернуть группу Главное"><span class="группа-заголовок">Главное</span><svg class="стрелка-группы" aria-hidden="true" viewBox="0 0 16 16"><path d="m5 3 5 5-5 5"/></svg></button>
      <div class="группа-ссылки" id="содержимое-группы-основное">
      <a href="#сводка" aria-label="Главная" title="Главная"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="m3.5 10 8.5-7 8.5 7"/><path d="M5.5 9v11h5v-6h3v6h5V9"/></svg><span class="название-ссылки">Главная</span></a>
      <a href="#раздел-система" aria-label="Система" title="Система"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/></svg><span class="название-ссылки">Система</span></a>
      <a href="#раздел-заказы" aria-label="Заказы" title="Заказы"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M7 3.5h8l4 4V20H7z"/><path d="M15 3.5V8h4M10 12h6M10 16h6"/></svg><span class="название-ссылки">Заказы</span></a>
      <a href="#раздел-сообщения" aria-label="Сообщения покупателей" title="Сообщения покупателей"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 5.5h16v11H9l-5 3v-14Z"/><path d="M8 9h8M8 13h5"/></svg><span class="название-ссылки">Сообщения покупателей</span></a>
      <a href="#раздел-каталог" aria-label="Каталог" title="Каталог"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="m12 3 8.5 4.5L12 12 3.5 7.5 12 3Z"/><path d="m3.5 12 8.5 4.5 8.5-4.5M3.5 16.5 12 21l8.5-4.5"/></svg><span class="название-ссылки">Каталог</span></a>
      <a href="#раздел-склад" aria-label="Склад" title="Склад"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="m3 7 9-4 9 4-9 4-9-4Z"/><path d="M3 7v10l9 4 9-4V7M12 11v10"/></svg><span class="название-ссылки">Склад</span></a>
      <a href="#раздел-лоты" aria-label="Лоты" title="Лоты"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 4h7l9 9-7 7-9-9V4Z"/><circle cx="8" cy="8" r="1"/></svg><span class="название-ссылки">Лоты</span></a>
      </div>
    </section>
    <section class="группа" data-nav-group="площадки" data-group-label="Площадки" aria-label="Площадки">
      <button class="группа-переключатель" type="button" aria-expanded="true" aria-controls="содержимое-группы-площадки" aria-label="Свернуть группу Площадки"><span class="группа-заголовок">Площадки</span><svg class="стрелка-группы" aria-hidden="true" viewBox="0 0 16 16"><path d="m5 3 5 5-5 5"/></svg></button>
      <div class="группа-ссылки" id="содержимое-группы-площадки">
      <a href="#раздел-funpay" aria-label="FunPay" title="FunPay"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 10h16l-1.5-5h-13L4 10Z"/><path d="M5 10v10h14V10M9 20v-6h6v6M4 10c0 2 3 2 3 0 0 2 3 2 3 0 0 2 4 2 4 0 0 2 3 2 3 0"/></svg><span class="название-ссылки">FunPay</span></a>
      <a href="#раздел-playerok" aria-label="Playerok" title="Playerok"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="4"/><path d="M9 16V8h4a2.5 2.5 0 0 1 0 5h-4"/></svg><span class="название-ссылки">Playerok</span></a>
      <a href="#раздел-рынок" aria-label="Рынок" title="Рынок"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 19V5M4 19h16"/><path d="m7 15 4-4 3 2 5-6"/></svg><span class="название-ссылки">Рынок</span></a>
      </div>
    </section>
    <section class="группа" data-nav-group="steam-asf" data-group-label="Steam и ASF" aria-label="Steam и ASF">
      <button class="группа-переключатель" type="button" aria-expanded="true" aria-controls="содержимое-группы-steam-asf" aria-label="Свернуть группу Steam и ASF"><span class="группа-заголовок">Steam и ASF</span><svg class="стрелка-группы" aria-hidden="true" viewBox="0 0 16 16"><path d="m5 3 5 5-5 5"/></svg></button>
      <div class="группа-ссылки" id="содержимое-группы-steam-asf">
      <a href="#раздел-steam" aria-label="Steam" title="Steam"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><circle cx="15.5" cy="8.5" r="2.5"/><circle cx="8" cy="15.5" r="2.5"/><path d="m10 14 3.7-3.7"/></svg><span class="название-ссылки">Steam</span></a>
      <a href="#раздел-steam-аккаунты" aria-label="Профили Steam" title="Профили Steam"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><circle cx="9" cy="8" r="3"/><path d="M3.5 20v-1.5a5.5 5.5 0 0 1 11 0V20M16 5.5a3 3 0 0 1 0 5.8M18 14a4 4 0 0 1 2.5 3.7V20"/></svg><span class="название-ссылки">Профили Steam</span></a>
      <a href="#раздел-steam-инвентарь" aria-label="Инвентарь Steam" title="Инвентарь Steam"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 5h16v14H4z"/><path d="M8 5v4h8V5M8 13h3M8 16h8"/></svg><span class="название-ссылки">Инвентарь Steam</span></a>
      <a href="#раздел-steam-asf-система" aria-label="Система ASF" title="Система ASF"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="3"/><path d="M8 8h8v8H8zM2 9h2m-2 6h2m16-6h2m-2 6h2m-9-13v2m-4-2v2m8-2v2m-4 18v-2m-4 2v-2m8 2v-2"/></svg><span class="название-ссылки">Система ASF</span></a>
      <a href="#раздел-steam-фарм" aria-label="Фарм ASF" title="Фарм ASF"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 13h4l3-7 3 12 3-5h3"/></svg><span class="название-ссылки">Фарм ASF</span></a>
      <a href="#раздел-steam-плагины-asf" aria-label="Плагины ASF" title="Плагины ASF"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3"/><rect x="6" y="6" width="12" height="12" rx="3"/><path d="M10 10h4v4h-4z"/></svg><span class="название-ссылки">Плагины ASF</span></a>
      <a href="#раздел-steam-команды-asf" aria-label="Команды ASF" title="Команды ASF"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 5h16v14H4zM8 10l3 2-3 2m5 1h4"/></svg><span class="название-ссылки">Команды ASF</span></a>
      </div>
    </section>
    <section class="группа" data-nav-group="автоматизация" data-group-label="Автоматизация" aria-label="Автоматизация">
      <button class="группа-переключатель" type="button" aria-expanded="true" aria-controls="содержимое-группы-автоматизация" aria-label="Свернуть группу Автоматизация"><span class="группа-заголовок">Автоматизация</span><svg class="стрелка-группы" aria-hidden="true" viewBox="0 0 16 16"><path d="m5 3 5 5-5 5"/></svg></button>
      <div class="группа-ссылки" id="содержимое-группы-автоматизация">
      <a href="#раздел-автоматизация" aria-label="Автоматизация" title="Автоматизация"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/></svg><span class="название-ссылки">Автоматизация</span></a>
      <a href="#раздел-очереди" aria-label="Очереди" title="Очереди"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4" cy="6" r="1"/><circle cx="4" cy="12" r="1"/><circle cx="4" cy="18" r="1"/></svg><span class="название-ссылки">Очереди</span></a>
      <a href="#раздел-тестовый-магазин" aria-label="Тестовый магазин" title="Тестовый магазин"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M9 3h6M10 3v6l-5.5 9.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.5-2.5L14 9V3M8 16h8"/></svg><span class="название-ссылки">Тестовый магазин</span></a>
      </div>
    </section>
    <section class="группа" data-nav-group="финансы" data-group-label="Финансы" aria-label="Финансы">
      <button class="группа-переключатель" type="button" aria-expanded="true" aria-controls="содержимое-группы-финансы" aria-label="Свернуть группу Финансы"><span class="группа-заголовок">Финансы</span><svg class="стрелка-группы" aria-hidden="true" viewBox="0 0 16 16"><path d="m5 3 5 5-5 5"/></svg></button>
      <div class="группа-ссылки" id="содержимое-группы-финансы">
      <a href="#раздел-цены" aria-label="Цены" title="Цены"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M20 13 12 21l-9-9V4h8l9 9Z"/><circle cx="7.5" cy="8" r="1"/></svg><span class="название-ссылки">Цены</span></a>
      <a href="#раздел-аналитика" aria-label="Аналитика" title="Аналитика"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 19V5M4 19h16"/><rect x="7" y="12" width="3" height="5" rx=".5"/><rect x="12" y="9" width="3" height="8" rx=".5"/><rect x="17" y="6" width="3" height="11" rx=".5"/></svg><span class="название-ссылки">Аналитика</span></a>
      <a href="#раздел-финансы" aria-label="Финансы" title="Финансы"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><rect x="3" y="6" width="18" height="14" rx="2"/><path d="M3 10h18M16 15h2"/><path d="M6 6V4h12v2"/></svg><span class="название-ссылки">Финансы</span></a>
      </div>
    </section>
    <section class="группа" data-nav-group="поставщики" data-group-label="Поставщики" aria-label="Поставщики">
      <button class="группа-переключатель" type="button" aria-expanded="true" aria-controls="содержимое-группы-поставщики" aria-label="Свернуть группу Поставщики"><span class="группа-заголовок">Поставщики</span><svg class="стрелка-группы" aria-hidden="true" viewBox="0 0 16 16"><path d="m5 3 5 5-5 5"/></svg></button>
      <div class="группа-ссылки" id="содержимое-группы-поставщики">
      <a href="#раздел-поставщики" aria-label="Поставщики" title="Поставщики"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 8h14M14 4l4 4-4 4M20 16H6M10 12l-4 4 4 4"/></svg><span class="название-ссылки">Поставщики</span></a>
      </div>
    </section>
    <section class="группа" data-nav-group="модули" data-group-label="Модули" aria-label="Модули">
      <button class="группа-переключатель" type="button" aria-expanded="true" aria-controls="содержимое-группы-модули" aria-label="Свернуть группу Модули"><span class="группа-заголовок">Модули</span><svg class="стрелка-группы" aria-hidden="true" viewBox="0 0 16 16"><path d="m5 3 5 5-5 5"/></svg></button>
      <div class="группа-ссылки" id="содержимое-группы-модули">
      <a href="#раздел-модули" aria-label="Модули" title="Модули"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/><rect x="4" y="14" width="6" height="6" rx="1"/><rect x="14" y="14" width="6" height="6" rx="1"/></svg><span class="название-ссылки">Модули</span></a>
      <a href="#раздел-помощник-администратора" aria-label="Помощник администратора" title="Помощник администратора"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 13v-2a8 8 0 0 1 16 0v2M4 13h3v6H6a2 2 0 0 1-2-2v-4Zm16 0h-3v6h1a2 2 0 0 0 2-2v-4ZM9 20h6"/></svg><span class="название-ссылки">Помощник администратора</span></a>
      </div>
    </section>
    <section class="группа" data-nav-group="настройки" data-group-label="Настройки" aria-label="Настройки">
      <button class="группа-переключатель" type="button" aria-expanded="true" aria-controls="содержимое-группы-настройки" aria-label="Свернуть группу Настройки"><span class="группа-заголовок">Настройки</span><svg class="стрелка-группы" aria-hidden="true" viewBox="0 0 16 16"><path d="m5 3 5 5-5 5"/></svg></button>
      <div class="группа-ссылки" id="содержимое-группы-настройки">
      <a href="#раздел-настройки" aria-label="Настройки" title="Настройки"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/></svg><span class="название-ссылки">Настройки</span></a>
      <a href="#раздел-журналы" aria-label="Журналы" title="Журналы"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M7 4h13v17H7zM4 7v14M10 9h7M10 13h7M10 17h4"/></svg><span class="название-ссылки">Журналы</span></a>
      <a href="#раздел-резервные-копии" aria-label="Резервные копии" title="Резервные копии"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M4 5h16v14H4zM8 5v5h8V5M8 16h8"/><path d="m12 11 0 4m-2-2 2 2 2-2"/></svg><span class="название-ссылки">Резервные копии</span></a>
      <a href="#раздел-обновления" aria-label="Обновления" title="Обновления"><svg class="иконка-навигации" aria-hidden="true" viewBox="0 0 24 24"><path d="M20 7v5h-5M4 17v-5h5"/><path d="M5.5 9a7 7 0 0 1 11.6-2L20 12M4 12l2.8 5a7 7 0 0 0 11.6-2"/></svg><span class="название-ссылки">Обновления</span></a>
      </div>
    </section>
    <span class="подсказка-прокрутки-навигации" aria-hidden="true" hidden>›</span>
  </nav>
  <div class="оболочка">
  <header class="верхняя-панель">
    <div class="бренд-приложения"><span class="значок-приложения" aria-hidden="true">SC</span><strong id="название-приложения" class="название-приложения">Steam Cart Manager</strong><span id="версия-приложения" class="версия-приложения">3.0</span></div>
    <div class="кнопки-панели">
      <span id="режим-режима">Локально · только чтение</span>
      <span id="состояние-снимка" data-state="unknown">Нет снимка</span>
      <span id="состояние-сервисов" data-state="unknown" title="Сводка последнего локального снимка; внешнее подключение отдельно не проверяется." aria-label="Состояние сервисов по снимку: нет данных">Снимок сервисов: нет данных</span>
      <button id="открыть-поиск-разделов" class="кнопка-поиска" type="button" aria-label="Найти раздел (Ctrl+K)" aria-haspopup="dialog" aria-controls="диалог-поиска-разделов"><svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="10.8" cy="10.8" r="6.4"/><path d="m16 16 4.5 4.5"/></svg><span>Найти раздел</span><kbd>Ctrl K</kbd></button>
      <button id="обновить-снимок" class="кнопка-обновления" type="button" aria-label="Обновить снимок"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M20 7v5h-5M4 17v-5h5"/><path d="M5.6 9a7 7 0 0 1 11.6-2L20 12M4 12l2.8 5a7 7 0 0 0 11.6-2"/></svg><span>Обновить</span></button>
      <details title="Настроить локальный доступ" id="форма-доступа"><summary aria-label="Настроить локальный доступ"><svg aria-hidden="true" viewBox="0 0 24 24"><rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/></svg><span>Доступ</span></summary><form id="форма"><label for="токен">Локальный токен доступа</label><input id="токен" type="password" autocomplete="current-password" required><button type="submit">Обновить состояние</button></form></details>
      <div class="контейнер-уведомлений"><button title="Уведомления" id="кнопка-уведомлений" type="button" aria-label="Открыть уведомления" aria-expanded="false" aria-controls="центр-уведомлений"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/></svg><span>Уведомления</span><span id="счётчик-уведомлений" aria-live="polite" hidden>0</span></button><section id="центр-уведомлений" role="region" aria-label="Уведомления" hidden><h2>Требуют внимания</h2><ul id="список-уведомлений"></ul></section></div>
      <button title="Переключить тему" id="переключить-тему" type="button" aria-label="Светлая тема">◐ <span>Тема</span></button>
      <button title="Настройки" id="быстрые-настройки" type="button" aria-label="Открыть настройки"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4"/><circle cx="12" cy="12" r="6"/><circle cx="12" cy="12" r="2"/></svg><span>Настройки</span></button>
      <button title="Свернуть или развернуть меню" id="переключить-меню" type="button" aria-label="Свернуть меню">⇤ <span>Меню</span></button>
    </div>
  </header>
  <dialog id="диалог-поиска-разделов" class="диалог-поиска-разделов" aria-labelledby="заголовок-быстрого-перехода">
    <div class="поиск-заголовок">
      <div><h2 id="заголовок-быстрого-перехода">Быстрый переход</h2><p>Найдите нужный раздел по названию или группе.</p></div>
      <button id="закрыть-поиск-разделов" class="поиск-закрыть" type="button" aria-label="Закрыть поиск">×</button>
    </div>
    <label class="визуально-скрытый" for="поиск-разделов">Найти раздел</label>
    <div class="поиск-поле"><svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="10.8" cy="10.8" r="6.4"/><path d="m16 16 4.5 4.5"/></svg><input id="поиск-разделов" type="search" autocomplete="off" placeholder="Например, Steam или склад"></div>
    <p id="поиск-разделов-резюме" class="поиск-резюме" aria-live="polite">Введите запрос, чтобы найти раздел.</p>
    <div id="результаты-поиска-разделов" class="поиск-результаты" aria-label="Результаты поиска"></div>
    <div class="поиск-подсказка-клавиш"><span><kbd>↑</kbd>/<kbd>↓</kbd> перемещаться</span><span><kbd>Enter</kbd> открыть</span><span><kbd>Esc</kbd> закрыть</span></div>
  </dialog>
  <main id="основное-содержимое" class="рабочая-область" tabindex="-1">
  <h1 id="заголовок-страницы">Обзор магазина</h1>
  <p class="режим-просмотра">Локальная панель только для просмотра. Заказы, цены, склад и выдача не изменяются.</p>
  <p class="подсказка-таблиц" hidden>Широкие таблицы можно прокручивать вбок, чтобы увидеть остальные столбцы.</p>
  <p id="сообщение" data-state="neutral" role="status" aria-live="polite">Введите токен и запросите состояние.</p>
  <section id="сводка" hidden>
    <section class="страница" data-page="главная" hidden>
      <h2>Обзор магазина</h2>
      <div class="обзор-управление">
      <details id="обзор-подробности-сводки" class="обзор-примечания">
        <summary>Как читать сводку</summary>
        <div class="обзор-примечания-содержимое">
          <p>Показатели основаны на подтверждённых локальных снимках; сеть и торговые действия не запускаются.</p>
          <p id="обзор-сводка-заказов-ядра">Получаю сводку заказов…</p>
          <p>Счётчики используют записи SQLite торгового ядра. При переходе в заказы список также включает журналы площадок, поэтому число строк может отличаться.</p>
          <p>Доступность площадок в сети отдельно не проверялась.</p>
        </div>
      </details>
      <div class="обзор-фильтры">
        <label for="период-обзора">Период финансовых показателей</label>
        <select id="период-обзора">
          <option value="all">За всё время</option>
          <option value="7d" selected>Последние 7 дней</option>
          <option value="30d">Последние 30 дней</option>
          <option value="90d">Последние 90 дней</option>
        </select>
        <span id="обзор-период-статус" class="визуально-скрыто" role="status" aria-live="polite">Период не выбран.</span>
      </div>
      </div>
      <div class="обзор-метрики" aria-label="Основные показатели магазина">
        <article class="обзор-метрика"><span><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M3 18V5m0 14h18M6 14l5-5 4 3 6-7m-5 0h5v5"/></svg>Подтверждённая выручка</span><strong id="обзор-выручка">Загрузка…</strong><small id="обзор-выручка-детали"></small></article>
        <article class="обзор-метрика"><span><svg aria-hidden="true" viewBox="0 0 24 24"><rect x="3" y="6" width="18" height="14" rx="3"/><path d="M4 7l13-4v3m4 5h-5a2 2 0 0 0 0 4h5"/></svg>Чистая прибыль магазина</span><strong id="обзор-чистая-прибыль">Загрузка…</strong><small id="обзор-чистая-прибыль-детали"></small></article>
        <article class="обзор-метрика"><span><svg aria-hidden="true" viewBox="0 0 24 24"><rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 3h6v3H9zm0 8h6m-6 5h4"/></svg>Всего заказов</span><strong id="обзор-заказы-всего">Загрузка…</strong><small>За всё время в локальном реестре</small></article>
        <article class="обзор-метрика"><span><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M3 7l9-5 9 5v10l-9 5-9-5zM3 7l9 5 9-5m-9 5v10M8 4.5l9 5"/></svg>Доступно на складе</span><strong id="обзор-склад-доступно">—</strong><small id="обзор-склад-детали">Остаток не подтверждён</small></article>
        <article class="обзор-метрика"><span>Заказы в работе</span><strong id="обзор-заказы-в-работе">Загрузка…</strong><small id="обзор-заказы-в-работе-детали">Только локальные заказы</small></article>
        <article class="обзор-метрика"><span>Заказы требуют проверки</span><strong id="обзор-заказы-ручная-проверка">Загрузка…</strong><small id="обзор-заказы-ручная-проверка-детали">Только локальные заказы</small><button type="button" class="обзор-переход" data-order-state="manual_review" aria-label="Перейти к заказам на ручной проверке"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 19 19 5M6 5h13v13"/></svg></button></article>
        <article class="обзор-метрика"><span>Выдача не подтверждена</span><strong id="обзор-выдача-не-подтверждена">Загрузка…</strong><small id="обзор-выдача-не-подтверждена-детали">Только локальные заказы</small><button type="button" class="обзор-переход" data-order-state="delivery_uncertain" aria-label="Перейти к выдачам без подтверждения"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M5 19 19 5M6 5h13v13"/></svg></button></article>
        <article class="обзор-метрика"><span>Playerok: требуют проверки</span><strong id="обзор-очередь">—</strong><small id="обзор-очередь-детали">Последний локальный снимок</small></article>
      </div>
      <div class="обзор-сетка">
        <section id="обзор-заказы" class="card обзор-блок обзор-заказы">
          <div class="обзор-заголовок"><h3>Последние доступные заказы</h3><a href="#раздел-заказы">Все заказы</a></div>
          <p id="обзор-заказы-статус" class="обзор-не-live">Снимки заказов не загружены.</p>
          <div class="таблица-прокрутка"><table>
            <thead><tr><th>Площадка</th><th>ID заказа</th><th>Состояние</th><th aria-label="Количество" title="Количество">Кол-во</th></tr></thead>
            <tbody id="обзор-заказы-строки"></tbody>
          </table></div>
        </section>
        <section class="card обзор-блок обзор-тренд">
          <div class="обзор-заголовок"><h3>Динамика</h3><a href="#раздел-финансы" aria-label="Динамика: открыть финансы">Финансы</a></div>
          <p class="обзор-результат">Прибыль <b id="обзор-прибыль">Загрузка…</b> <span id="обзор-прибыль-детали"></span></p>
          <div id="обзор-динамика" class="обзор-не-live"><p>Выберите период, чтобы увидеть финансовую динамику по дням.</p></div>
        </section>
        <section class="card обзор-блок">
          <div class="обзор-заголовок обзор-заголовок-сервисов"><h3>Состояние сервисов</h3><span id="обзор-снимок">Ожидает загрузки</span></div>
          <p class="обзор-не-live">Последний локальный снимок; доступность площадок в сети отдельно не проверялась.</p>
          <div id="обзор-площадки" class="обзор-сервисы"></div>
          <div class="обзор-безопасность" aria-label="Состояние автоматизации">
            <div class="обзор-безопасность-заголовок"><strong>Автоматизация</strong><a href="#раздел-автоматизация">Подробнее</a></div>
            <div class="обзор-безопасность-строка"><span>Автовыдача</span><strong id="обзор-статус-автовыдачи" data-state="unknown">Не подтверждено</strong></div>
            <div class="обзор-безопасность-строка"><span>Публикация цен и лотов</span><strong id="обзор-статус-публикации" data-state="unknown">Не подтверждено</strong></div>
          </div>
        </section>
        <section class="card обзор-блок">
          <div class="обзор-заголовок"><h3>Требуют внимания</h3><a href="#раздел-система">Открыть систему</a></div>
          <ul id="обзор-предупреждения" class="обзор-предупреждения"><li>Состояние не загружено.</li></ul>
        </section>
        <section id="обзор-каталог" class="card обзор-блок">
          <div class="обзор-заголовок"><h3>Активность товаров</h3></div>
          <div class="каталог-счётчики" role="group" aria-label="Открыть товары по статусу"></div>
          <p id="обзор-каталог-пояснение" class="обзор-не-live" aria-live="polite">Загрузка…</p>
        </section>
        <section class="card обзор-блок обзор-активность">
          <div class="обзор-заголовок"><h3>Последние операции на складе</h3><a href="#раздел-склад">Открыть склад</a></div>
          <ul id="обзор-история-склада" aria-live="polite"><li>Загрузка…</li></ul>
        </section>
      </div>
      <div class="обзор-быстрые-ссылки" aria-label="Быстрый переход">
        <a href="#раздел-заказы" aria-label="Быстрый переход: Заказы">Заказы</a><a href="#раздел-каталог" aria-label="Быстрый переход: Каталог">Каталог</a>
        <a href="#раздел-склад" aria-label="Быстрый переход: Склад">Склад</a><a href="#раздел-steam-аккаунты" aria-label="Быстрый переход: Профили Steam">Профили Steam</a>
      </div>
    </section>
    <section class="страница" data-page="раздел-система" hidden>
    <h2 id="раздел-система">Система</h2>
    <div class="card система-карточка">
      <div class="система-шапка">
        <div>
          <p class="система-метка">Общее состояние</p>
          <strong id="общий-статус" class="система-статус-значение">Не подтверждено</strong>
        </div>
        <p class="система-пояснение">Показан последний локальный снимок. Внешние службы отдельно не запускаются.</p>
      </div>
      <div class="система-метрики" aria-label="Ключевые показатели системы">
        <div class="система-метрика"><span>Задач в очереди</span><strong id="очередь">—</strong></div>
        <div class="система-метрика"><span>Ошибок</span><strong id="ошибки">—</strong></div>
        <div class="система-метрика"><span>Доступные полные Steam-сеты</span><strong id="доступные-сеты">не подтверждено</strong></div>
        <div class="система-метрика"><span>Записи в журнале заказов FunPay</span><strong id="заказы-funpay">не подтверждено</strong></div>
      </div>
      <section class="система-секция" aria-labelledby="заголовок-сводки-системы">
        <div class="система-секция-заголовок"><h3 id="заголовок-сводки-системы">Очередь и данные</h3></div>
        <div class="система-подробности">
          <p id="сводка-очереди">Сводка очереди Playerok: не подтверждена.</p>
          <p id="склад-ядра">Локальный склад торгового ядра: не подтверждён.</p>
          <p id="статус-последней-копии">Последняя найденная резервная копия: не подтверждена.</p>
          <p id="статус-восстановления-обновлений">Восстановление обновления: не подтверждено.</p>
        </div>
      </section>
      <section class="система-секция" aria-labelledby="заголовок-состояния-сервисов">
        <div class="система-секция-заголовок">
          <h3 id="заголовок-состояния-сервисов">Состояние сервисов</h3>
          <small>Неподтверждённое состояние не считается доступностью.</small>
        </div>
        <ul id="компоненты" aria-label="Состояние компонентов"></ul>
      </section>
      <p id="обновлено" class="система-обновлено"></p>
    </div>
    </section>
    <section class="страница" data-page="раздел-очереди" hidden>
      <h2 id="раздел-очереди">Очереди</h2>
      <section class="card система-секция" aria-labelledby="queue-review-title">
        <h3 id="queue-review-title">События на ручной проверке</h3>
        <p>Локальная очередь ядра. Просмотр не повторяет обработку и не изменяет заказы.</p>
        <label for="queue-review-source">Площадка</label>
        <select id="queue-review-source"><option value="funpay">FunPay</option><option value="playerok">Playerok</option></select>
        <button id="queue-review-load" type="button">Загрузить события</button>
        <button id="queue-review-next" type="button" disabled>Следующая страница</button>
        <p id="queue-review-status" role="status" aria-live="polite">События ещё не загружены.</p>
        <div class="таблица-прокрутка" id="queue-review-table" hidden>
          <table><thead><tr><th>Номер записи</th><th>Заказ</th><th>Тип</th><th>Попытки</th></tr></thead>
            <tbody id="queue-review-rows"></tbody></table>
        </div>
      </section>
    </section>
    <section class="страница" data-page="раздел-тестовый-магазин" hidden>
      <h2 id="раздел-тестовый-магазин">Тестовый магазин</h2>
      <div class="card" id="тестовый-магазин-недоступен" hidden>
        <p>Запуск сценариев доступен только в изолированном демонстрационном режиме. В локальном режиме просмотра проверки не выполняются.</p>
      </div>
      <section class="card" id="демо-магазин-сценарии" hidden>
        <div class="обзор-заголовок"><h3>Изолированные сценарии</h3><span>Внешние операции отключены</span></div>
        <p>Проверки площадок, оплаты, склада, цифровой выдачи, поставщика и восстановления SQLite в памяти. Внешние операции отключены.</p>
        <button id="запустить-сценарии-магазина" type="button">Запустить проверки магазина</button>
        <p id="статус-сценариев-магазина" role="status" aria-live="polite">Проверки ещё не запускались.</p>
        <ol id="шаги-сценариев-магазина"></ol>
      </section>
    </section>
    <section class="страница" data-page="раздел-резервные-копии" hidden>
      <h2 id="раздел-резервные-копии">Резервные копии</h2>
      <section class="card система-секция" aria-labelledby="заголовок-копий-лотов">
        <h3 id="заголовок-копий-лотов">Резервные копии проектных черновиков</h3>
        <p>Копируются проектные правила, наблюдения, каталоги, журналы и черновик FAQ. Проверка восстановления создаёт новый каталог. Рабочие данные не заменяются.</p>
        <label for="пароль-копий-лотов">Парольная фраза копии</label>
        <input id="пароль-копий-лотов" type="password" autocomplete="off" maxlength="1024" placeholder="Не менее 32 символов">
        <label for="список-копий-лотов">Резервная копия</label>
        <select id="список-копий-лотов"><option value="">Копий пока нет</option></select>
        <div class="действия-импорта">
          <button id="обновить-копии-лотов" type="button">Обновить список</button>
          <button id="создать-копию-лотов" type="button">Создать копию</button>
          <button id="проверить-копию-лотов" type="button">Проверить копию</button>
          <button id="восстановить-копию-лотов" type="button">Проверить восстановление</button>
        </div>
        <p id="статус-копий-лотов" role="status" aria-live="polite">Список ещё не загружен.</p>
      </section>
    </section>
    <section class="страница" data-page="раздел-обновления" hidden>
      <h2 id="раздел-обновления">Обновления</h2>
      <section class="card система-секция" aria-labelledby="заголовок-обновления-панели">
        <h3 id="заголовок-обновления-панели">Обновления панели</h3>
        <p>Проверка опубликованных пакетов Windows в репозитории проекта. Установка автоматически не запускается.</p>
        <button id="проверить-обновление-панели" type="button">Проверить обновления</button>
        <button id="подготовить-обновление-панели" type="button" hidden>Подготовить пакет</button>
        <button id="установить-обновление-панели" type="button" hidden>Установить и закрыть панель</button>
        <p id="статус-обновления-панели" role="status" aria-live="polite">Проверка ещё не выполнялась.</p>
      </section>

    </section>
    <section class="страница" data-page="раздел-помощник-администратора" hidden>
      <h2 id="раздел-помощник-администратора">Помощник администратора</h2>
      <section class="card система-секция" aria-labelledby="заголовок-помощника">
        <h3 id="заголовок-помощника">Диагностика и рекомендации</h3>
        <p>Локальный отчёт по состоянию служб и признакам ошибок в журналах. Действия не выполняются.</p>
        <label class="параметр-помощника"><input id="ии-помощник" type="checkbox"> Уточнить приоритет локальной моделью, если настроена</label>
        <button id="проверить-помощника" type="button">Сформировать отчёт</button>
        <p id="статус-помощника" role="status" aria-live="polite">Отчёт ещё не сформирован.</p>
        <ul id="советы-помощника"></ul>
        <form id="вопрос-помощнику">
          <label for="текст-вопроса-помощнику">Вопрос по состоянию магазина</label>
          <input id="текст-вопроса-помощнику" type="text" maxlength="500" required placeholder="Например, что с ценами и прибылью?">
          <button type="submit">Получить ответ</button>
        </form>
        <p id="статус-вопроса-помощнику" role="status" aria-live="polite">Доступны вопросы о службах, журналах, очереди, финансах, ценах и каталоге.</p>
        <ul id="ответ-помощника"></ul>
      </section>
    </section>
    <section class="страница" data-page="раздел-funpay" hidden>
    <h2 id="раздел-funpay">FunPay</h2>
    <div class="card" role="region" aria-label="Сводка FunPay">
      <div class="сводка-funpay-заголовок">
        <h3>Состояние и журнал заказов</h3>
        <span class="метка-снимка">Локальный снимок</span>
      </div>
      <p class="сводка-funpay-источник">Внешние проверки не выполняются. Значения показывают последнее сохранённое состояние.</p>
      <dl class="сводка-funpay-метрики" aria-label="Показатели FunPay">
        <div class="сводка-funpay-метрика"><dt>Состояние из снимка</dt><dd id="состояние-funpay">Состояние не подтверждено.</dd></div>
        <div class="сводка-funpay-метрика"><dt>Записи журнала заказов</dt><dd id="сводка-funpay">не подтверждено</dd></div>
      </dl>
      <p id="подробности-funpay" class="сводка-funpay-подробности"></p>
      <div class="сводка-площадки-действия">
        <p>Подробные записи находятся в общем журнале заказов; источник остаётся локальным.</p>
        <button id="показать-заказы-funpay" type="button">Показать заказы FunPay</button>
        <button id="показать-проверку-funpay" type="button">Заказы на ручной проверке</button>
        <button type="button" data-неподтверждённая-выдача="FunPay">Неподтверждённые выдачи</button>
      </div>
    </div>
    <section class="card" aria-labelledby="funpay-sales-title">
      <h3 id="funpay-sales-title">История продаж FunPay</h3>
      <p>Просмотр одной страницы по запросу. Заказы и товары не изменяются.</p>
      <div class="панель-лотов">
        <button id="funpay-sales-first" type="button">Загрузить первую страницу</button>
        <button id="funpay-sales-next" type="button" disabled>Следующая страница</button>
      </div>
      <p id="funpay-sales-status" role="status" aria-live="polite">История ещё не загружалась.</p>
      <div class="таблица-прокрутка" id="funpay-sales-table">
        <table>
          <thead><tr><th>Заказ</th><th>Статус</th><th>Дата</th><th>Сумма</th></tr></thead>
          <tbody id="funpay-sales-rows"></tbody>
        </table>
      </div>
    </section>
    <div class="card" role="region" aria-label="Кандидат привязки FunPay">
      <h3>Сверка кандидата на лот</h3>
      <p>Проверяет локальный журнал, событие Cardinal и каталог. ID из описания заказа требует ручного подтверждения. Привязка и склад не меняются.</p>
      <label for="номер-кандидата-funpay">Номер заказа FunPay</label>
      <input id="номер-кандидата-funpay" maxlength="24" autocomplete="off" placeholder="Например, DEMO1001">
      <button id="проверить-кандидата-funpay" type="button">Проверить кандидата</button>
      <p id="статус-кандидата-funpay" role="status" aria-live="polite">Проверка ещё не выполнялась.</p>
    </div>
    </section>
    <section class="страница" data-page="раздел-playerok" hidden>
    <h2 id="раздел-playerok">Playerok</h2>
    <div class="card" role="region" aria-label="Сводка Playerok">
      <div class="сводка-playerok-заголовок">
        <h3>Состояние и очередь событий</h3>
        <span class="метка-снимка">Локальный снимок</span>
      </div>
      <p class="сводка-playerok-источник">Сбор событий Playerok не запущен. Показаны только сохранённые счётчики — без содержимого событий и их идентификаторов.</p>
      <dl class="сводка-playerok-метрики" aria-label="Счётчики очереди Playerok">
        <div class="сводка-playerok-метрика"><dt>Состояние из снимка</dt><dd id="состояние-playerok">Состояние не подтверждено.</dd></div>
        <div class="сводка-playerok-метрика"><dt>Готово</dt><dd id="счётчик-playerok-готово">не подтверждено</dd></div>
        <div class="сводка-playerok-метрика"><dt>Отложено</dt><dd id="счётчик-playerok-отложено">не подтверждено</dd></div>
        <div class="сводка-playerok-метрика"><dt>Обрабатывается</dt><dd id="счётчик-playerok-обрабатывается">не подтверждено</dd></div>
        <div class="сводка-playerok-метрика"><dt>Ручная проверка</dt><dd id="счётчик-playerok-ручная-проверка">не подтверждено</dd></div>
        <div class="сводка-playerok-метрика"><dt>Завершено</dt><dd id="счётчик-playerok-завершено">не подтверждено</dd></div>
      </dl>
      <p id="сводка-playerok" class="сводка-playerok-подробности">Сводка очереди не подтверждена.</p>
      <h3>Уведомления администратору</h3>
      <p class="сводка-playerok-источник">Только локальные счётчики сохранённых уведомлений. Тексты, ID чатов и отправка из панели недоступны.</p>
      <dl class="сводка-playerok-уведомления" aria-label="Счётчики уведомлений администратору Playerok">
        <div class="сводка-playerok-метрика"><dt>Ожидают отправки</dt><dd id="счётчик-уведомлений-playerok-pending">не подтверждено</dd></div>
        <div class="сводка-playerok-метрика"><dt>Отправляются</dt><dd id="счётчик-уведомлений-playerok-sending">не подтверждено</dd></div>
        <div class="сводка-playerok-метрика"><dt>Ручная проверка</dt><dd id="счётчик-уведомлений-playerok-manual-review">не подтверждено</dd></div>
      </dl>
      <p id="подробности-playerok" class="сводка-playerok-подробности"></p>
      <div class="сводка-площадки-действия">
        <button id="показать-проверку-playerok" type="button">Заказы на ручной проверке</button>
        <button type="button" data-неподтверждённая-выдача="Playerok">Неподтверждённые выдачи</button>
      </div>
    </div>
    <section class="card" aria-labelledby="playerok-sales-title">
      <h3 id="playerok-sales-title">История продаж Playerok</h3>
      <p>Просмотр одной страницы по запросу. Заказы и товары не изменяются.</p>
      <div class="панель-лотов">
        <button id="playerok-sales-first" type="button">Загрузить первую страницу</button>
        <button id="playerok-sales-next" type="button" disabled>Следующая страница</button>
      </div>
      <p id="playerok-sales-status" role="status" aria-live="polite">История ещё не загружалась.</p>
      <div class="таблица-прокрутка" id="playerok-sales-table">
        <table>
          <thead><tr><th>Сделка</th><th>Лот</th><th>Статус</th><th>Спор</th><th>Создана</th></tr></thead>
          <tbody id="playerok-sales-rows"></tbody>
        </table>
      </div>
    </section>
    </section>
    <section class="страница" data-page="раздел-steam" hidden>
      <h2 id="раздел-steam">Обзор Steam и ASF</h2>
      <p class="подсказка-режима">Показан последний локальный снимок; Steam и ASF не запускаются. Проверки доступны только в соответствующих разделах и по явному нажатию.</p>
      <div class="steam-обзор-метрики" aria-label="Сводка Steam и ASF">
        <article class="обзор-метрика"><span>Состояние Steam и ASF</span><strong id="состояние-steam">Состояние не подтверждено.</strong><small>Из последнего локального снимка; связь отдельно не проверялась</small></article>
        <article class="обзор-метрика"><span>Доступные полные Steam-сеты</span><strong id="сводка-steam">Доступные Steam-сеты: не подтверждено.</strong><small>Счётчик снимка; сетевых запросов эта страница не выполняет</small></article>
      </div>
      <section class="card steam-обзор-разделы" aria-labelledby="заголовок-разделов-steam">
        <h3 id="заголовок-разделов-steam">Разделы Steam и ASF</h3>
        <p>Выберите существующий экран для просмотра профилей, инвентаря или диагностики. Эта панель не запускает Steam/ASF и не выполняет торговые действия.</p>
        <div class="steam-обзор-ссылки" role="group" aria-label="Разделы Steam и ASF">
          <a href="#раздел-steam-аккаунты" aria-label="Открыть профили Steam">Профили Steam</a>
          <a href="#раздел-steam-инвентарь" aria-label="Открыть инвентарь Steam">Инвентарь Steam</a>
          <a href="#раздел-steam-asf-система" aria-label="Открыть систему ASF">Система ASF</a>
          <a href="#раздел-steam-фарм" aria-label="Открыть фарм ASF">Фарм ASF</a>
          <a href="#раздел-steam-плагины-asf" aria-label="Открыть плагины ASF">Плагины ASF</a>
          <a href="#раздел-steam-команды-asf" aria-label="Открыть команды ASF">Команды ASF</a>
        </div>
      </section>
      <p id="подробности-steam" class="обзор-не-live" role="status" aria-live="polite"></p>
    </section>
    <section class="страница" data-page="раздел-steam-аккаунты" hidden>
      <h2 id="раздел-steam-аккаунты">Профили Steam</h2>
      <section class="card">
        <div class="профили-заголовок">
          <div><h3>Управление профилями</h3><p>Загрузите список и откройте карточку профиля для проверки SteamID64, фарма и инвентаря. Автоматический вход отключён.</p></div>
          <button id="загрузить-профили-steam" class="кнопка-загрузки" type="button">Загрузить профили</button>
        </div>
        <p id="связь-профилей-steam" role="status">Связь со Steam и ASF не проверена.</p>
        <div class="профили-метрики" aria-label="Сводка профилей Steam">
          <div class="профили-метрика"><span>Профили в конфигурации</span><strong id="количество-профилей-steam">—</strong><small>Без изменения файлов</small></div>
          <div class="профили-метрика"><span>Связь SteamID64 / ASF</span><strong id="состояние-привязки-профилей-steam">Не проверена</strong><small>Проверяется отдельно для выбранного профиля</small></div>
          <div class="профили-метрика"><span>Инвентарь</span><strong id="состояние-инвентаря-профилей-steam">Не загружен</strong><small>Снимок не меняет общий склад</small></div>
        </div>
        <details id="импорт-профилей-steam">
          <summary>Проверить профили перед импортом</summary>
          <p>Сравните профили по имени, SteamID64 и боту ASF. Проверка не сохраняет файл и не переключает профиль.</p>
          <p>В файле JSON нужен объект <code>accounts</code>. Для каждого имени укажите <code>steam_id</code> и <code>asf_bot</code> строками. Поле <code>display_name</code> необязательно.</p>
          <div class="профили-выбор">
            <input type="file" accept=".json,application/json" aria-label="Файл профилей Steam" hidden>
            <button type="button" data-import="file">Выбрать JSON</button>
            <button type="button" data-import="sample" hidden>Проверить пример</button>
            <button type="button" data-import="trial" hidden>Пробный импорт</button>
            <button type="button" data-import="apply" hidden>Добавить 2 профиля</button>
            <button type="button" data-import="undo" hidden>Отменить импорт</button>
            <button type="button" data-import="clear" disabled>Очистить</button>
          </div>
          <p role="status" aria-live="polite"></p>
          <div class="таблица-прокрутка таблица-склада" hidden>
            <table aria-label="Проверка профилей по порядку в файле">
              <thead><tr><th scope="col">Запись</th><th scope="col">Результат</th><th scope="col">Подробности</th></tr></thead>
              <tbody></tbody>
            </table>
          </div>
          <section id="черновики-профилей-steam" hidden aria-label="Черновики профилей Steam">
            <p>Черновики хранятся в проекте. Сохранение не создаёт аккаунты, не меняет конфигурацию Steam или ASF.</p>
            <div class="профили-выбор">
              <button type="button" data-draft="load">Загрузить черновики</button>
              <button type="button" data-draft="import" disabled>Сохранить выбранные в черновики</button>
            </div>
            <p data-draft-status role="status" aria-live="polite">Черновики ещё не загружены.</p>
            <div data-draft-list></div>
          </section>
        </details>
        <div id="пустое-состояние-профилей-steam" class="профили-пустое-состояние" role="status" aria-live="polite">
          <strong>Профили ещё не загружены</strong>
          <p>Нажмите «Загрузить профили», чтобы увидеть список и доступные для этого режима действия. Панель не выполняет вход и не меняет настройки Steam или ASF.</p>
        </div>
        <div id="список-профилей-steam" hidden>
        <div class="профили-фильтры">
          <label for="поиск-профилей-steam">Поиск профилей Steam<input id="поиск-профилей-steam" type="search" maxlength="128" placeholder="Имя, SteamID64 или профиль ASF"></label>
          <label for="фильтр-статуса-профилей-steam">Состояние связи<select id="фильтр-статуса-профилей-steam">
            <option value="all">Все профили</option><option value="unknown">Не проверено</option>
            <option value="confirmed">Подтверждена</option><option value="mismatch">Не совпадает</option>
            <option value="offline">ASF не подключён</option><option value="demo">Демо-проверка</option>
          </select></label>
          <label for="фильтр-группы-профилей-steam">Группа профилей<select id="фильтр-группы-профилей-steam"><option value="all">Все группы</option><option value="empty">Без группы</option></select></label>
          <label for="сортировка-профилей-steam">Сортировка профилей<select id="сортировка-профилей-steam"><option value="original">Порядок конфигурации</option><option value="name">По имени: А–Я</option><option value="name-desc">По имени: Я–А</option><option value="group">По группе</option></select></label>
        </div>
        <div class="профили-выбор">
          <p id="статус-выбора-профилей-steam" role="status" aria-live="polite">Выбрано профилей: 0; максимум — 16.</p>
          <button id="снять-выбор-профилей-steam" type="button" disabled>Снять выбор</button>
          <button id="команды-выбранных-профилей-steam" type="button" disabled>Команды для выбранных</button>
        </div>
        <p id="статус-профилей-steam" role="status" aria-live="polite">Список не загружен.</p>
        <p id="подсказка-прокрутки-профилей-steam" class="подсказка-прокрутки-профилей-steam">Чтобы просмотреть скрытые столбцы, переведите фокус на таблицу клавишей Tab и используйте стрелки ← и →.</p>
        <div class="таблица-прокрутка профили-таблица" role="region" aria-label="Таблица профилей Steam" aria-describedby="подсказка-прокрутки-профилей-steam" tabindex="0">
          <table>
            <thead><tr><th>Профиль и ASF</th><th>SteamID64 из конфигурации</th><th>Подключение</th><th>Фарм и уровень</th><th>Группа и роль</th><th>Инвентарь</th><th>Синхронизация и ошибки</th><th>Связь SteamID64 / ASF</th></tr></thead>
            <tbody id="строки-профилей-steam"></tbody>
          </table>
        </div>
        <p id="пояснение-профилей-steam" class="пояснение-неполных-данных">Статусы показывают только подтверждённые проверки. «Не получено» и прочерк не означают нулевой остаток; группа и роль являются локальными метками Steam Cart Manager и не влияют на ASF или торговый выбор профиля. Статус фарма и инвентарь запрашиваются отдельно и только по нажатию.</p>
        </div>
        <form id="форма-меток-профиля-steam" class="профили-метки" hidden>
          <label for="профиль-меток-steam">Профиль<select id="профиль-меток-steam" disabled required></select></label>
          <label for="группа-профиля-steam">Группа магазина<input id="группа-профиля-steam" type="text" maxlength="64" autocomplete="off" disabled></label>
          <label for="роль-профиля-steam">Роль профиля<input id="роль-профиля-steam" type="text" maxlength="48" autocomplete="off" disabled></label>
          <div id="подтверждение-старых-меток-steam" class="метки-неподтверждены" hidden>
            <p id="текст-старых-меток-steam" class="предупреждение">Найдены старые метки без подтверждённой привязки.</p>
            <button type="button" id="подготовить-старые-метки-steam" disabled>Перенести старые метки в поля для проверки</button>
          </div>
          <button id="сохранить-метки-профиля-steam" type="submit" disabled>Сохранить группу и роль</button>
          <datalist id="варианты-групп-демо"><option value="Основные"></option><option value="Фарм"></option><option value="Хранилища"></option><option value="Торговые аккаунты"></option></datalist>
          <div id="действия-пробных-меток" hidden>
            <span>Только в демо. Выберите группу или введите свою.</span>
            <button type="button" id="очистить-пробные-метки">Очистить поля</button>
            <button type="button" id="вернуть-пробные-метки">Вернуть исходные</button>
          </div>
          <p id="статус-меток-профиля-steam" role="status" aria-live="polite">Метки группы и роли пока не назначены. Сохранение доступно только в локальном режиме.</p>
        </form>
      </section>
    </section>
    <dialog class="профиль-подробно" id="карточка-профиля-steam" aria-labelledby="имя-карточки-steam">
      <div class="профиль-шапка">
        <span class="инициал-профиля" aria-hidden="true"></span>
        <div><small>Профиль Steam</small><h3 id="имя-карточки-steam"></h3></div>
        <button type="button" id="закрыть-карточку-steam" autofocus>Закрыть</button>
      </div>
      <div class="профиль-сведения">
        <dl>
          <div><dt>Профиль ASF</dt><dd id="бот-карточки-steam"></dd></div>
          <div><dt>Подключение IPC</dt><dd id="ipc-карточки-steam"></dd></div>
          <div><dt>Группа</dt><dd id="группа-карточки-steam"></dd></div>
          <div><dt>Роль</dt><dd id="роль-карточки-steam"></dd></div>
        </dl>
        <details class="профили-идентификатор"><summary>SteamID64 из конфигурации</summary><code></code></details>
        <p class="профиль-примечание" id="режим-карточки-steam"></p>
        <div class="резервы-шапка">
          <strong id="заголовок-резервов-steam">Резервы ядра</strong>
          <small class="профиль-примечание" id="снимок-резервов-steam"></small>
        </div>
        <dl class="резервы-профиля" id="резервы-профиля-steam" aria-labelledby="заголовок-резервов-steam">
          <div><dt>Активные резервы</dt><dd data-hold="резервов"></dd></div>
          <div><dt>Карт в резерве</dt><dd data-hold="карточек"></dd></div>
          <div><dt>Карт на проверке</dt><dd data-hold="на_проверке"></dd></div>
          <div><dt>Выдачи без подтверждения</dt><dd data-hold="неизвестных_выдач"></dd></div>
        </dl>
        <button type="button" id="выдачи-в-карточке-steam" hidden>Выдачи на проверке</button>
        <div class="профиль-проверка" data-check="identity">
          <strong>Связь SteamID64 с ASF</strong><p role="status"></p><time></time>
          <button type="button">Проверить привязку</button>
        </div>
        <div class="профиль-проверка" data-check="farm">
          <strong>Фарм и текущие игры</strong><p role="status"></p><time></time>
          <button type="button">Проверить фарм</button>
        </div>
        <div class="профиль-проверка" data-check="inventory">
          <strong>Инвентарь Steam</strong><p role="status"></p><time></time>
          <button type="button">Получить снимок</button>
        </div>
        <p class="профиль-примечание">Резервы ядра и расчёт наборов не подтверждают возможность передачи в Steam.</p>
        <button type="button" id="перейти-в-инвентарь-steam">Открыть инвентарь</button>
        <button type="button" id="история-в-карточке-steam">История операций</button>
      </div>
    </dialog>
    <section class="страница" data-page="раздел-steam-инвентарь" hidden>
      <h2 id="раздел-steam-инвентарь">Инвентарь Steam</h2>
      <p id="режим-инвентаря-steam" class="подсказка-режима">Снимок не изменяет общий склад. Данные ASF запрашиваются только по кнопке.</p>
      <div class="профили-панели">
        <section class="card">
          <div class="обзор-заголовок"><h3>Профиль для просмотра</h3><span>Только чтение</span></div>
          <p class="пояснение-инвентаря">Выберите профиль. Обычный ответ ASF сам по себе не подтверждает личность аккаунта.</p>
          <div id="выбор-и-диагностика-steam">
            <div class="инвентарь-загрузка-профилей">
              <button id="загрузить-профили-инвентаря-steam" class="кнопка-загрузки" type="button">Загрузить локальные профили</button>
              <p id="статус-загрузки-профилей-инвентаря" role="status" aria-live="polite">Список профилей ещё не загружен.</p>
            </div>
            <div class="профили-действия">
              <label for="выбор-профиля-инвентаря-steam">Профиль Steam/ASF<select id="выбор-профиля-инвентаря-steam" disabled><option value="">Сначала загрузите профили</option></select></label>
              <div class="профили-кнопки">
                <button id="проверить-статус-asf" type="button" disabled>Проверить статус ASF</button>
                <button id="проверить-привязку-steamid-asf" type="button" disabled>Проверить SteamID64</button>
                <button id="проверить-фарм-asf" type="button" disabled>Проверить состояние фарма</button>
              <button id="проверить-экземпляр-asf" type="button" disabled>Проверить IPC и версию ASF</button>
                <button id="снять-снимок-инвентаря-steam" type="button" disabled>Снимок инвентаря (только чтение)</button>
              </div>
            </div>
            <details class="диагностика-инвентаря">
              <summary>Результаты проверок профиля</summary>
            <div class="профили-диагностика" aria-label="Результаты диагностики профиля">
              <p id="статус-asf" role="status" aria-live="polite">Статус ASF ещё не запрашивался.</p>
              <p id="статус-привязки-steam-asf" role="status" aria-live="polite">Привязка SteamID64 ещё не проверялась.</p>
              <p id="состояние-фарма-asf" role="status" aria-live="polite">Состояние фарма ещё не запрашивалось.</p>
              <p id="состояние-экземпляра-asf" role="status" aria-live="polite">Экземпляр ASF ещё не проверялся.</p>
              <p id="статус-инвентаря-steam" role="status" aria-live="polite">ASF Inventory ещё не запрашивался.</p>
            </div>
            </details>
          </div>
        </section>
        <section class="card" id="сверка-резервов-steam" aria-labelledby="заголовок-сверки-steam">
          <div class="обзор-заголовок">
            <h3 id="заголовок-сверки-steam">Сверка резервов</h3>
            <span id="статус-сверки-steam" role="status">Не выполнялась</span>
          </div>
          <p id="профиль-сверки-steam">Для сверки загрузите профили.</p>
          <div class="итоги-сверки">
            <div class="профили-метрика"><span>Карт в снимке</span><strong data-count="total">—</strong></div>
            <div class="профили-метрика"><span>Не найдено в снимке</span><strong data-count="missing">—</strong></div>
          </div>
          <table aria-label="Карточки по состоянию резерва">
            <thead><tr><th scope="col">В ядре</th><th scope="col">Всего</th><th scope="col">Найдено</th><th scope="col">Нет в снимке</th></tr></thead>
            <tbody>
              <tr><th scope="row">В резерве</th><td data-count="reserved">—</td><td data-count="foundReserved">—</td><td data-count="missingReserved">—</td></tr>
              <tr><th scope="row">На проверке</th><td data-count="review">—</td><td data-count="foundReview">—</td><td data-count="missingReview">—</td></tr>
            </tbody>
          </table>
          <p id="описание-сверки-steam">Проверим владельца и сопоставим новый снимок обычных карточек с резервами ядра. Передача предметов не выполняется.</p>
          <div class="действие-сверки">
            <button type="button" id="сверить-резервы-steam" disabled>Сверить резервы</button>
            <time></time>
          </div>
        </section>
        <section class="card профили-инвентарь" id="таблица-снимка-steam">
          <h3>Снимок карточек</h3>
          <p class="пояснение-инвентаря">Нажмите «Снимок инвентаря» для обновления. Метка обмена из описания ASF не учитывает резервы и ограничения аккаунта. Для сверки используется отдельный снимок.</p>
          <div class="метки-обмена" id="метки-обмена-steam" role="group" aria-label="Обычные карты во всём снимке">
            <div class="профили-метрика"><span>Всего карт</span><strong>—</strong></div>
            <div class="профили-метрика"><span>Обмениваемые</span><strong>—</strong></div>
            <div class="профили-метрика"><span>Необмениваемые</span><strong>—</strong></div>
            <div class="профили-метрика"><span>Нет данных</span><strong>—</strong></div>
          </div>
          <p id="статус-наборов-asf" role="status" aria-live="polite">Наборы по правилам ещё не рассчитаны.</p>
          <ul id="строки-наборов-asf"></ul>
          <div class="фильтр-снимка">
            <label>Игра<select id="игра-снимка-steam" disabled><option value="">Все игры</option></select></label>
            <label>Обмен<select id="обмен-снимка-steam" disabled>
              <option value="">Все карты</option><option value="yes">Обмениваемые</option>
              <option value="no">Необмениваемые</option><option value="unknown">Нет данных</option>
            </select></label>
            <span id="итог-фильтра-снимка-steam" role="status"></span>
          </div>
          <div class="таблица-прокрутка">
            <table><thead><tr><th>Игра</th><th>Карточка</th><th>Карт</th><th>Обмен</th></tr></thead><tbody id="строки-инвентаря-steam"></tbody></table>
          </div>
        </section>
        <section class="card профили-инвентарь" id="перемещение-steam" aria-labelledby="заголовок-перемещения-steam">
          <div class="обзор-заголовок">
            <h3 id="заголовок-перемещения-steam">Перемещение между аккаунтами</h3>
            <span>Без отправки</span>
          </div>
          <p class="пояснение-инвентаря">Проверим оба аккаунта, снимок карт, склад и журналы заказов. У каждой карты в результатах одна основная причина исключения.</p>
          <div class="маршрут-перемещения">
            <label>Отправитель<select id="отправитель-перемещения-steam" disabled><option value="">Загрузите профили</option></select></label>
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M3 12h17m-7-7 7 7-7 7"/></svg>
            <label>Получатель<select id="получатель-перемещения-steam" disabled><option value="">Выберите профиль</option></select></label>
            <button type="button" disabled>Проверить перемещение</button>
          </div>
          <div class="метки-обмена">
            <div class="профили-метрика"><span>Карт в снимке</span><strong data-move="всего">—</strong></div>
            <div class="профили-метрика"><span>Подходят по данным склада</span><strong data-move="кандидаты">—</strong></div>
            <div class="профили-метрика"><span>В резерве</span><strong data-move="резерв">—</strong></div>
            <div class="профили-метрика"><span>На ручной проверке</span><strong data-move="проверка">—</strong></div>
            <div class="профили-метрика"><span>Обмен ограничен</span><strong data-move="ограничение">—</strong></div>
            <div class="профили-метрика"><span>Нет метки обмена</span><strong data-move="нет_метки">—</strong></div>
            <div class="профили-метрика"><span>Без товара или учёта</span><strong data-move="не_учтены">—</strong></div>
            <div class="профили-метрика"><span>Списаны или заняты по журналам</span><strong data-move="исключены">—</strong></div>
          </div>
          <div class="действие-сверки"><span role="status" aria-live="polite">Загрузите профили для проверки.</span><time></time></div>
        </section>
        <section class="card профили-инвентарь" id="история-профиля-steam" aria-labelledby="заголовок-истории-steam">
          <div class="обзор-заголовок">
            <h3 id="заголовок-истории-steam" tabindex="-1">История операций профиля</h3>
            <div id="вид-истории-steam" role="group" aria-label="Вид локального журнала">
              <button type="button" data-view="events" aria-pressed="true" disabled>События</button>
              <button type="button" data-view="attempts" aria-pressed="false" disabled>Попытки выдачи</button>
              <button type="button" data-view="funpay" aria-pressed="false" disabled>Журнал FunPay</button>
            </div>
          </div>
          <p class="пояснение-инвентаря" data-view="events">События торгового ядра. Фильтр ищет по всей локальной истории профиля. В колонке «Сейчас» показано состояние резерва на момент загрузки. Старые обмены ищите в «Журнале FunPay».</p>
          <p class="пояснение-инвентаря" data-view="attempts" hidden>Каждая строка — одна попытка выдачи в торговом ядре. «Есть привязка» означает, что в журнале сохранён номер обмена Steam. Получение товара нужно проверить отдельно. Старые обмены ищите в «Журнале FunPay».</p>
          <p class="пояснение-инвентаря" data-view="funpay" hidden>Показаны прошлые проверки из файла FunPay. Принятие предложения не гарантирует выдачу нужному получателю. Steam сейчас не опрашивается.</p>
          <div id="источник-журнала-steam" hidden></div>
          <div class="фильтр-снимка">
            <button type="button" id="загрузить-историю-steam" disabled>Загрузить операции</button>
            <label>Фильтр<select disabled>
              <option value="all">Все состояния</option>
              <option value="review">Требуют проверки</option>
            </select></label>
            <span id="профиль-истории-steam"></span>
            <div id="страницы-истории-steam" role="group" aria-label="Страницы истории" hidden>
              <button type="button" id="история-новее-steam" disabled>Новее</button>
              <span></span>
              <button type="button" id="история-старее-steam" disabled>Старее</button>
            </div>
          </div>
          <p role="status" aria-live="polite">Загрузите профили и выберите аккаунт.</p>
          <div class="таблица-прокрутка таблица-склада" hidden>
            <table><thead><tr><th>Время (UTC)</th><th>Событие</th><th>Карт</th><th>Сейчас</th></tr></thead><tbody></tbody></table>
          </div>
        </section>
        <section class="card профили-инвентарь">
          <div class="обзор-заголовок"><h3>Карта товаров Steam</h3><span>Только чтение</span></div>
          <p>Проверяет явные привязки единиц из локального кэша к каталогу. Свежесть и возможность передачи не подтверждаются.</p>
          <button id="проверить-карту-товаров-steam" type="button">Проверить локальную карту</button>
          <p id="статус-карты-товаров-steam" role="status" aria-live="polite">Карта ещё не проверялась.</p>
        </section>
        <section class="card профили-инвентарь">
          <div class="обзор-заголовок"><h3>Полные наборы Steam</h3><span>Только чтение</span></div>
          <p>Оценка по классам карточек в локальном кэше и правилам товара. Свежесть, сессия и резерв отдельно не проверяются.</p>
          <button id="проверить-наборы-steam" type="button">Рассчитать наборы</button>
          <p id="статус-наборов-steam" role="status" aria-live="polite">Наборы ещё не рассчитаны.</p>
          <ul id="товары-наборов-steam"></ul>
          <p id="сверка-наборов-steam" role="status" aria-live="polite">Сверка с ядром ещё не выполнена.</p>
          <p>Сверка сравнивает кэш с ядром. Старые журналы и актуальность Steam отдельно не проверяются.</p>
        </section>
        <section class="card профили-инвентарь" id="локальный-маршрут-steam" hidden>
          <div class="обзор-заголовок"><h3>Рекомендация профиля</h3><span>Только чтение</span></div>
          <p>По явному запросу проверяются привязки ASF, свежие инвентари, старые резервы и общий склад. Резерв и обмен не создаются.</p>
          <div class="профили-действия">
            <label for="товар-маршрута-steam">Товар<select id="товар-маршрута-steam" disabled><option value="">Сначала загрузите товары</option></select></label>
            <label for="количество-маршрута-steam">Наборы<select id="количество-маршрута-steam"><option value="1">1 набор</option><option value="2">2 набора</option><option value="3">3 набора</option><option value="4">4 набора</option><option value="5">5 наборов</option></select></label>
          </div>
          <div class="профили-кнопки">
            <button id="загрузить-товары-маршрута-steam" type="button">Загрузить товары с правилами</button>
            <button id="запросить-маршрут-steam" type="button" disabled>Проверить и рекомендовать профиль</button>
          </div>
          <p id="статус-локального-маршрута-steam" role="status" aria-live="polite">ASF ещё не запрашивался.</p>
        </section>
        <section class="card профили-инвентарь" id="демо-сценарий-склада-steam" hidden>
          <div class="обзор-заголовок"><h3>Проверка склада Steam</h3><span>Изолированное демо</span></div>
          <p>Проверяет резерв, повтор события, отмену и восстановление на временном складе в памяти.</p>
          <button id="запустить-сценарий-склада-steam" type="button">Запустить сценарий</button>
          <p id="статус-сценария-склада-steam" role="status" aria-live="polite">Сценарий ещё не запускался.</p>
          <ol id="шаги-сценария-склада-steam"></ol>
          <h4>Предпросмотр выбора профиля</h4>
          <p>Синтетический заказ сравнивает два профиля и выбирает тот, где есть все пять единиц товара. Резерв не создаётся.</p>
          <button id="предпросмотреть-маршрут-steam" type="button">Предпросмотреть профиль</button>
          <p id="статус-маршрута-steam" role="status" aria-live="polite">Предпросмотр ещё не запускался.</p>
        </section>
      </div>
    </section>
    <section class="страница" data-page="раздел-steam-asf-система" hidden>
      <h2 id="раздел-steam-asf-система">Система ASF</h2>
      <p class="подсказка-режима">Локальная диагностика и действия по явному запросу. Автозапуск выключен; проверки состояния не запускают ASF.</p>
      <div class="сетка-системы-asf">
        <section class="card профили-dotnet">
            <h4>Настройки удалённых ASF</h4>
            <p>Укажите адрес HTTPS и имя переменной окружения с паролем. Значение пароля панель не запрашивает. Сохранение не подключается к ASF.</p>
            <button id="загрузить-настройки-удалённых-asf" type="button">Загрузить настройки</button>
            <fieldset id="поля-удалённых-asf" hidden disabled>
              <legend>Экземпляры</legend>
              <div id="редактор-удалённых-asf"></div>
              <button id="добавить-удалённый-asf" type="button">Добавить экземпляр</button>
              <button id="сохранить-удалённые-asf" type="button" disabled>Сохранить настройки</button>
            </fieldset>
            <p id="статус-настроек-удалённых-asf" role="status" aria-live="polite">Настройки ещё не загружены.</p>
        </section>
        <section class="card профили-dotnet">
            <h4>Удалённые экземпляры ASF</h4>
            <p>Список содержит только явно настроенные экземпляры. Загрузка списка не подключается к ASF. Проверка выполняет только чтение после нажатия.</p>
            <button id="загрузить-удалённые-asf" type="button">Загрузить список</button>
            <label for="удалённый-экземпляр-asf">Экземпляр</label>
            <select id="удалённый-экземпляр-asf" disabled><option value="">Сначала загрузите список</option></select>
            <p id="боты-удалённого-asf"></p>
            <button id="проверить-удалённый-asf" type="button" disabled>Проверить доступность</button>
            <p id="состояние-удалённого-asf" role="status" aria-live="polite">Список ещё не загружен.</p>
        </section>
        <section class="card профили-dotnet">
            <h4>Установки ASF на этом ПК</h4>
            <label for="каталог-установки-asf">Локальный каталог ASF (необязательно)</label>
            <input id="каталог-установки-asf" type="text" maxlength="512">
            <button id="проверить-установки-asf" type="button">Проверить установки и процессы</button>
            <p id="сводка-установок-asf" role="status" aria-live="polite">Проверка ещё не выполнялась.</p>
            <ul id="список-установок-asf" hidden></ul>
            <label for="версия-для-обновления-asf">Установка для предпросмотра обновления</label>
            <select id="версия-для-обновления-asf" disabled><option value="">Сначала проверьте установки</option></select>
            <button id="предпросмотр-обновления-asf" type="button" disabled>Сравнить со стабильным релизом</button>
            <p id="сводка-обновления-asf" role="status" aria-live="polite"></p>
            <details>
              <summary>План ручного обновления и отката ASF</summary>
              <ol>
                <li>Запишите версии ASF и плагинов. Проверьте их совместимость с целевой сборкой.</li>
                <li>После завершения операций остановите выбранный экземпляр и сохраните полную копию его программы и профиля в защищённом каталоге.</li>
                <li>Сверьте SHA-256 пакета. Проверьте целевую сборку в отдельном профиле без рабочих аккаунтов.</li>
                <li>При ошибке остановите новый экземпляр и восстановите программу и профиль из одной совместной резервной копии.</li>
              </ol>
            </details>
        </section>
        <section class="card профили-dotnet" id="панель-процесса-asf" hidden>
            <h4>Управление процессом ASF</h4>
            <label for="экземпляр-процесса-asf">Экземпляр</label>
            <select id="экземпляр-процесса-asf">
              <option value="default">Выберите зарегистрированный экземпляр</option>
            </select>
            <label for="действие-процесса-asf">Действие</label>
            <select id="действие-процесса-asf">
              <option value="start">Запустить</option>
              <option value="stop">Остановить</option>
              <option value="restart">Перезапустить</option>
            </select>
            <button id="подготовить-операцию-asf" type="button">Предпросмотр действия</button>
            <button id="подтвердить-операцию-asf" type="button" disabled>Подтвердить действие</button>
            <p id="итог-операции-asf" role="status" aria-live="polite">Для выбранного действия нужен предпросмотр.</p>
        </section>
        <section class="card профили-dotnet">
            <h4>Среда .NET для ASF</h4>
            <p id="справка-dotnet-asf">Для ASF V7 общий пакет Generic требует установленный .NET 11.0. Официальный Windows-пакет включает runtime; эта проверка не блокирует его запуск и не запускает ASF.</p>
            <button id="проверить-dotnet-asf" type="button">Проверить .NET 11.0</button>
            <p id="состояние-dotnet-asf" role="status" aria-live="polite">Среда .NET ещё не проверялась.</p>
        </section>
        <section class="card профили-dotnet">
            <h4>Последний журнал ASF</h4>
            <p>После нажатия проверяются журнал BotForge и журналы log.txt обнаруженных локальных установок. Содержимое строк и пути не показываются; ASF не запускается, давность файла не подтверждает, что ASF работает сейчас.</p>
            <button id="проверить-журнал-asf" type="button">Проверить последний журнал ASF</button>
            <p id="сводка-журнала-asf" role="status" aria-live="polite">Журнал ASF ещё не проверялся.</p>
        </section>
      </div>
    </section>
    <section class="страница" data-page="раздел-steam-фарм" hidden>
      <h2 id="раздел-steam-фарм">Фарм ASF</h2>
      <section class="card" id="профиль-фарма-asf">
        <div class="обзор-заголовок"><h3>Состояние фарма по профилю</h3><span>Только чтение</span></div>
        <p>Проверьте состояние фарма, число игр в обработке и размер очереди. Запрос отправляется после нажатия кнопки.</p>
      </section>
    </section>
    <section class="страница" data-page="раздел-steam-плагины-asf" hidden>
      <h2 id="раздел-steam-плагины-asf">Плагины ASF</h2>
      <p class="подсказка-режима">Показывается список, который уже загружен выбранным экземпляром ASF. Просмотр не устанавливает, не обновляет и не запускает плагины.</p>
      <div class="card">
        <div class="профили-действия">
          <label for="выбор-профиля-плагинов-asf">Профиль Steam / ASF<select id="выбор-профиля-плагинов-asf" disabled><option value="">Сначала загрузите профили</option></select></label>
          <div class="плагины-asf-кнопки">
            <button id="загрузить-профили-asf" type="button">Загрузить профили ASF</button>
            <button id="загрузить-плагины-asf" type="button" disabled>Загрузить список плагинов</button>
            <button id="проверить-совместимость-asf" type="button" disabled>Сверить проверенные версии</button>
          </div>
        </div>
        <p id="статус-плагинов-asf" role="status" aria-live="polite">Список ASF-плагинов ещё не запрашивался.</p>
        <div id="результат-совместимости-asf" hidden>
          <p id="статус-совместимости-asf" role="status" aria-live="polite"></p>
          <div class="сетка-кандидатов-asf" id="строки-совместимости-asf"></div>
          <div class="card" id="форма-плана-плагина-asf" hidden>
            <h4>План обновления и отката</h4>
            <p>План строится по снимку версий и локальным протоколам. Установка недоступна.</p>
            <label for="плагин-плана-asf">Плагин</label>
            <select id="плагин-плана-asf"></select>
            <label for="версия-плана-asf">Версия кандидата</label>
            <input id="версия-плана-asf" list="кандидаты-плана-asf" maxlength="32" placeholder="Например, 3.0.0.6">
            <datalist id="кандидаты-плана-asf"></datalist>
            <button id="релиз-плагина-asf" type="button" disabled>Проверить официальный релиз</button>
            <p id="статус-релиза-плагина-asf" role="status" aria-live="polite"></p>
            <button id="проверить-план-плагина-asf" type="button" disabled>Проверить план обновления</button>
            <pre id="результат-плана-плагина-asf" role="status" aria-live="polite"></pre>
            <label for="архив-плагина-asf">Локальный ZIP кандидата</label>
            <input id="архив-плагина-asf" type="file" accept=".zip,application/zip">
            <p>Проверка сравнивает архив с зафиксированным SHA-256 и проверяет его структуру. Файлы не извлекаются.</p>
            <button id="проверить-архив-плагина-asf" type="button" disabled>Проверить архив без установки</button>
            <pre id="результат-архива-плагина-asf" role="status" aria-live="polite"></pre>
            <h4>Сверка резервной DLL</h4>
            <p>Выберите две локальные DLL одного плагина. Сверка выполняется в окне панели, файлы не отправляются и не изменяются. Она не подтверждает полноту резервной копии.</p>
            <label for="текущая-dll-asf">Текущая DLL плагина</label>
            <input id="текущая-dll-asf" type="file" accept=".dll">
            <label for="резервная-dll-asf">Резервная DLL плагина</label>
            <input id="резервная-dll-asf" type="file" accept=".dll">
            <button id="сверить-dll-asf" type="button" disabled>Сверить SHA-256 копии</button>
            <pre id="результат-сверки-dll-asf" role="status" aria-live="polite"></pre>
          </div>

        </div>
        <div class="таблица-прокрутка">
          <table><thead><tr><th>Название</th><th>Версия</th></tr></thead><tbody id="строки-плагинов-asf"></tbody></table>
        </div>
        <p class="плагины-asf-примечание">ASF проверяется только после нажатия кнопки. Список содержит название и версию. Сверка показывает результаты прежних проверок загрузки. Пути установки, настройки и данные IPC не передаются.</p>
      </div>
      <section class="card" id="сравнение-плагинов-asf" aria-labelledby="заголовок-сравнения-плагинов-asf">
        <h3 id="заголовок-сравнения-плагинов-asf">Проверенные кандидаты: справка, не список установки</h3>
        <p>Карточки основаны на проверках проекта и документации авторов. Они не читают выбранный ASF-профиль, не устанавливают плагины и не выполняют команды.</p>
        <div class="сетка-кандидатов-asf">
          <article class="карточка-кандидата-asf" id="кандидат-freepackages">
            <h4>FreePackages 1.7.2.4</h4>
            <p class="статус-кандидата-asf"><strong>Загрузка:</strong> успешно в ASF 7.0.0.12 generic под .NET 11.0.0; функции и работу с аккаунтом не проверяли.</p>
            <details class="подробности-кандидата-asf">
              <summary>Поведение и ограничения</summary>
              <div>
                <p><strong>Поведение:</strong> обнаруживает бесплатные пакеты по изменениям PICS и ASFinfo. При включённом для бота <code>EnableFreePackages</code> способен автоматически активировать пакеты.</p>
                <p><strong>Безопасная интеграция:</strong> в центре команд ASF подключена только <code>freepackages</code> для явной read-only проверки версии. <code>queuestatus</code> пока не подключён: upstream возвращает состояние очереди только для вошедшего ASF-бота; без аккаунтов это поведение нельзя подтвердить изолированно.</p>
                <p><strong>Источники:</strong> GitHub, README и релиз FreePackages 1.7.2.4.</p>
              </div>
            </details>
          </article>
          <article class="карточка-кандидата-asf" id="кандидат-asffreegames">
            <h4>ASFFreeGames 1.9.0.0</h4>
            <p class="статус-кандидата-asf"><strong>Совместимость:</strong> нет — ASF V7 (изолированные проверки 7.0.0.12 и 7.0.1.0).</p>
            <details class="подробности-кандидата-asf">
              <summary>Поведение, решение и источники</summary>
              <div>
                <p><strong>Проверка загрузки:</strong> найден отсутствующий интерфейс <code>IBotCommand2</code>.</p>
                <p><strong>Поведение:</strong> проверяет Reddit и рассылает команды <code>addlicense</code> вошедшим в ASF ботам. Команда сбора также запускает это поведение вручную.</p>
                <p><strong>Решение проекта:</strong> не включать в рабочую связку ASF V7 и не использовать как замену FreePackages. Новые безопасные проверки выполнять только в изоляции.</p>
                <p><strong>Источники:</strong> GitHub, README и релиз ASFFreeGames 1.9.0.0.</p>
              </div>
            </details>
          </article>
          <article class="карточка-кандидата-asf" id="кандидат-asfenhance">
            <h4>ASFEnhance 3.0.0.6 — проверенный кандидат</h4>
            <p class="статус-кандидата-asf"><strong>Загрузка:</strong> успешно для ASF 7.0.1.0 под .NET 11.0.0; только lite-версия без IPC.</p>
            <p class="статус-кандидата-asf"><strong>ASFEnhance 3.0.0.7:</strong> предварительный выпуск от 18 декабря 2026 года. Автор не указал совместимую версию ASF. Релиз не проверялся в изоляции и не устанавливался. <a href="https://github.com/chr233/ASFEnhance/releases/tag/3.0.0.7" target="_blank" rel="noopener noreferrer">Описание выпуска</a>.</p>
            <details class="подробности-кандидата-asf">
              <summary>Диагностика, лицензия и источники</summary>
              <div>
                <p><strong>Подробности загрузки:</strong> плагин прошёл <code>InitPlugins()</code> в пустом ASF 7.0.1.0 под .NET 11.0.0. Релиз автора указывает ASF 7.0.0.11. Команды и работа с аккаунтами не запускались.</p>
                <p><strong>Диагностика:</strong> старый журнал BotForge от 04.12.2026 сообщает о сбое загрузки ASFEnhance 2.3.15.2. Журнал не подтверждает текущее состояние ASF. Новый кандидат не проверен с полным набором плагинов и не доказан как замена всех прежних функций.</p>
                <p><strong>Лицензия:</strong> GNU AGPL-3.0. В релизе есть отдельный архив с IPC; он не проверялся и добавляет интерфейс взаимодействия.</p>
                <p><strong>Рекомендация:</strong> сначала проверять полный набор плагинов в отдельной копии. Панель не заменяет файлы ASF автоматически. <a href="https://github.com/chr233/ASFEnhance/releases/tag/3.0.0.6" target="_blank" rel="noopener noreferrer">Официальный релиз и архивы</a> · <a href="https://github.com/chr233/ASFEnhance" target="_blank" rel="noopener noreferrer">исходный проект и лицензия</a>.</p>
              </div>
            </details>
          </article>
        </div>
        <p class="плагины-asf-примечание">Карточки не подтверждают наличие этих версий в выбранной ASF. Фактический список установки остаётся отдельной проверкой по кнопке выше.</p>
      </section>
    </section>
    <section class="страница" data-page="раздел-steam-команды-asf" hidden>
      <h2 id="раздел-steam-команды-asf">Команды ASF</h2>
      <div class="card">
        <p>Поддерживаемые проверки только для чтения. ASF запрашивается после явного выполнения.</p>
        <button id="команды-asf-загрузить" type="button">Загрузить команды и профили</button>
        <label for="команды-asf-поиск">Поиск команды</label>
        <input id="команды-asf-поиск" type="search" placeholder="Название или описание">
        <label for="команды-asf-команда">Команда</label>
        <select id="команды-asf-команда"></select>
        <p id="команды-asf-описание"></p>
        <label for="команды-asf-профиль">Профиль или группа</label>
        <select id="команды-asf-профиль"></select>
        <button id="команды-asf-предпросмотр" type="button" disabled>Предпросмотр</button>
        <p id="команды-asf-план" role="status" aria-live="polite">Выберите команду и профиль.</p>
        <button id="команды-asf-выполнить" type="button" disabled>Выполнить проверку</button>
        <h3>Результат</h3><div id="команды-asf-результат"></div>
        <h3>История проверок</h3><div id="команды-asf-история"></div>
      </div>
      <div class="card">
        <h3>Предпросмотр управления фармом</h3>
        <p>Используется профиль или группа, выбранные выше. Изменение состояния ASF отключено.</p>
        <label for="фарм-asf-действие">Действие</label>
        <select id="фарм-asf-действие">
          <option value="pause">Пауза фарма</option>
          <option value="pause_timed">Пауза на время</option>
          <option value="resume">Возобновление фарма</option>
        </select>
        <label for="фарм-asf-секунды" hidden>Длительность, секунд
          <input id="фарм-asf-секунды" type="number" min="1" max="86400" value="60" disabled>
        </label>
        <button id="фарм-asf-предпросмотр" type="button" disabled>Проверить план фарма</button>
        <p id="фарм-asf-план" role="status" aria-live="polite">Исполнение отключено.</p>
      </div>
    </section>
    <section class="страница" data-page="раздел-заказы" hidden>
    <h2 id="раздел-заказы">Заказы магазина</h2>
    <section class="card" aria-labelledby="цифровая-проверка-заголовок">
      <h3 id="цифровая-проверка-заголовок">Проверка цифрового заказа</h3>
      <p>Проверка читает доступные сведения об оплате, лоте и количестве. Резерв и выдача не запускаются.</p>
      <form id="цифровая-проверка-заказа" class="форма-правки-товара">
        <label>Площадка <select id="цифровой-заказ-площадка"><option>FunPay</option><option>Playerok</option></select></label>
        <label>Номер заказа <input id="цифровой-заказ-id" maxlength="128" required placeholder="Точный номер заказа"></label>
        <button type="submit">Проверить цифровой заказ</button>
        <button id="сверить-заказ-funpay" type="button" disabled>Сверить с FunPay</button>
        <button id="сверить-сделку-playerok" type="button" disabled>Сверить с Playerok</button>
      </form>
      <p id="цифровой-заказ-статус" role="status" aria-live="polite">Проверка ещё не выполнялась.</p>
      <details class="обзор-примечания">
        <summary>Отметка ручной сверки</summary>
        <p>Для выбранного выше заказа можно сохранить сведения, проверенные оператором. Отметка не подтверждает оплату для ядра и не разрешает выдачу.</p>
        <button id="загрузить-ручную-сверку" type="button">Загрузить отметку</button>
        <form id="ручная-сверка" class="форма-правки-товара">
          <label>Точный ID лота <input id="лот-ручной-сверки" maxlength="128" required disabled></label>
          <label>Число продаж <input id="продажи-ручной-сверки" type="number" min="1" max="10000" step="1" required disabled></label>
          <label class="параметр-помощника"><input id="подтверждение-ручной-сверки" type="checkbox" disabled> Я сверил заказ, лот и число продаж на площадке</label>
          <button id="сохранить-ручную-сверку" type="submit" disabled>Сохранить отметку</button>
        </form>
        <button id="сверить-площадку-отметки" type="button" disabled>Сверить оплату с площадкой</button>
        <p id="статус-площадки-отметки" role="status" aria-live="polite"></p>
        <button id="проверить-остаток-отметки" type="button" disabled>Сравнить с остатком склада</button>
        <p>Проверка показывает доступные единицы на момент запроса. Резерв и выдача не запускаются.</p>
        <p id="статус-ручной-сверки" role="status" aria-live="polite">Сначала выберите заказ выше.</p>
      </details>
    </section>
    <div class="card">
      <p id="сводка-источников-заказов">Только чтение: список показывает доступные сведения о заказах и не изменяет их состояние.</p>
      <details id="подробности-источников-заказов" class="обзор-примечания">
        <summary>Как формируется список</summary>
        <div class="обзор-примечания-содержимое">
          <p>Общий список объединяет точные ID SQLite и локальных журналов FunPay/Playerok.</p>
          <p>Покупатель, чат, резерв и ссылка на сделку в этой сводной таблице не отображаются.</p>
          <p>Отметка оператора показывает только сохранённый ожидаемый Steam-профиль. Она не проверяет текущую ссылку обмена или Steam Trade Offer.</p>
        </div>
      </details>
      <div id="панель-фильтров-заказов" class="панель-фильтров-заказов" role="group" aria-label="Фильтры заказов">
        <div class="поле-фильтра-заказов">
          <label for="фильтр-площадки-заказов">Площадка</label>
          <input id="фильтр-площадки-заказов" type="text" maxlength="256" placeholder="Все площадки">
        </div>
        <div class="поле-фильтра-заказов">
          <label for="фильтр-состояния-заказов">Состояние</label>
          <select id="фильтр-состояния-заказов">
            <option value="">Все состояния</option>
            <option value="new">Новый</option>
            <option value="awaiting_payment">Ожидает оплаты</option>
            <option value="paid">Оплачен</option>
            <option value="processing">В обработке</option>
            <option value="reserved">Зарезервирован</option>
            <option value="sending">Выдаётся</option>
            <option value="delivered">Выдан</option>
            <option value="completed">Завершён</option>
            <option value="cancelled">Отменён</option>
            <option value="refunded">Возврат</option>
            <option value="manual_review">Ручная проверка</option>
            <option value="delivery_uncertain">Результат выдачи не подтверждён</option>
          </select>
        </div>
        <div class="поле-фильтра-заказов поле-поиска-заказов">
          <label for="поиск-заказов">Поиск по площадке, ID заказа, товара и состояниям</label>
          <div class="поиск-заказов-строка">
            <input id="поиск-заказов" type="search" maxlength="256" placeholder="Введите часть ID или площадки">
            <button id="показать-заказы" type="button">Загрузить заказы</button>
            <button id="найти-заказ-по-номеру" type="button">Найти по точному ID</button>
          </div>
        </div>
      </div>
      <p id="статус-заказов" role="status" aria-live="polite">Список не загружен.</p>
      <div class="таблица-прокрутка таблица-заказов">
        <table aria-label="Список заказов">
          <thead><tr><th scope="col">Заказ</th><th scope="col">Товар</th><th scope="col">Состояние</th><th scope="col">Проверка</th></tr></thead>
          <tbody id="строки-заказов"></tbody>
        </table>
      </div>
      <div aria-label="Страницы заказов">
        <button id="предыдущая-страница-заказов" type="button" disabled>Назад</button>
        <span id="страница-заказов" aria-live="polite">Страница 1 из 1</span>
        <button id="следующая-страница-заказов" type="button" disabled>Вперёд</button>
      </div>
    </div>
    </section>
    <section class="страница" data-page="раздел-каталог" hidden>
    <h2 id="раздел-каталог">Каталог товаров</h2>
    <section class="card" aria-label="Товары локального каталога">
      <div id="фильтры-каталога" class="каталог-счётчики" role="group" aria-label="Статус товара в каталоге"></div>
      <div class="каталог-поиск">
        <label for="поиск-каталога">Поиск по всему каталогу
          <input id="поиск-каталога" type="search" maxlength="256" placeholder="ID, категория или название товара">
        </label>
        <button id="показать-каталог" type="button">Загрузить каталог</button>
      </div>
      <p id="статус-каталога" role="status" aria-live="polite">Каталог не загружен.</p>
      <div class="таблица-прокрутка каталог-таблица">
        <table aria-label="Локальные товары">
          <thead><tr><th>ID товара</th><th>Категория</th><th>Название</th><th>Цена продажи</th><th>Кол-во в каталоге</th><th>Способ выдачи</th><th>Статус</th></tr></thead>
          <tbody id="строки-каталога"></tbody>
        </table>
      </div>
      <div class="каталог-страницы" aria-label="Страницы каталога">
        <button id="предыдущая-страница-каталога" type="button" disabled>Назад</button>
        <span id="страница-каталога" aria-live="polite">Страница 1 из 1</span>
        <button id="следующая-страница-каталога" type="button" disabled>Вперёд</button>
      </div>
      <p class="обзор-не-live">Статус задан в локальном каталоге. Публикация на площадках и наличие на складе проверяются отдельно.</p>
    </section>
    <section class="card" aria-labelledby="активность-товара-заголовок">
      <h3 id="активность-товара-заголовок">Активность товара</h3>
      <p>Проверьте локальную отметку товара. Изменение не публикует лоты, не меняет цены и не запускает выдачу. Для сохранения торговый сервис должен быть остановлен.</p>
      <form id="форма-активности-товара" class="форма-правки-товара">
        <label>ID товара <input id="активность-товар" list="активность-товары" maxlength="128" required placeholder="Выберите или введите ID"></label>
        <datalist id="активность-товары"></datalist>
        <button type="submit" id="активность-загрузить">Проверить товар</button>
        <label>Локальный статус
          <select id="активность-статус" disabled>
            <option value="">Выберите статус</option><option value="active">Активен</option><option value="inactive">Неактивен</option>
          </select>
        </label>
        <label><span><input id="активность-подтверждение" type="checkbox" disabled> Подтверждаю изменение локальной отметки</span></label>
        <button type="button" id="активность-сохранить" disabled>Сохранить отметку</button>
      </form>
      <p id="активность-результат" role="status" aria-live="polite">Загрузите товар для проверки.</p>
    </section>
    <section class="card" aria-labelledby="заголовок-подбора">
      <h3 id="заголовок-подбора">Подбор товара локальной моделью</h3>
      <p>Модель подбирает товар по названию, категории и способу выдачи. Неактивные товары исключены. Для подбора нужна настроенная локальная модель и каталог до 64 товаров.</p>
      <form id="форма-подбора" class="faq-preview-form">
        <label for="запрос-подбора">Что ищет покупатель</label>
        <textarea id="запрос-подбора" maxlength="1000" required></textarea>
        <button type="submit">Подобрать товар</button>
      </form>
      <p id="статус-подбора" role="status" aria-live="polite">Подбор ещё не выполнялся.</p>
    </section>
    </section>
    <section class="страница" data-page="раздел-лоты" hidden>
    <h2 id="раздел-лоты">Лоты</h2>
    <section class="card" aria-labelledby="заголовок-черновиков-лотов">
      <h3 id="заголовок-черновиков-лотов">Массовый предпросмотр лотов</h3>
      <p>План по локальному каталогу и свободным единицам ядра. Категории площадок задаёт оператор. Публикация и изменение лотов отключены.</p>
      <details id="панель-правил-лотов" hidden>
        <summary>Сопоставления категорий и шаблоны</summary>
        <p>Правило связывает категорию каталога с категорией площадки и содержит шаблоны на русском и английском.</p>
        <div class="faq-preview-form">
          <label for="список-правил-лотов">Сохранённое правило</label>
          <select id="список-правил-лотов"><option value="">Новое правило</option></select>
          <button type="button" id="загрузить-правила-лотов">Обновить список правил</button>
          <label for="категория-источника-правила">Категория каталога</label>
          <input id="категория-источника-правила" maxlength="256">
          <label for="площадка-правила">Площадка</label>
          <select id="площадка-правила"><option>FunPay</option><option>Playerok</option></select>
          <label for="категория-площадки-правила">Категория площадки</label>
          <input id="категория-площадки-правила" maxlength="256">
          <label for="заголовок-ru-правила">Название на русском</label><input id="заголовок-ru-правила" value="{name}" maxlength="2000">
          <label for="описание-ru-правила">Описание на русском</label><textarea id="описание-ru-правила" maxlength="2000">Категория: {category} · Способ выдачи: {delivery}</textarea>
          <label for="заголовок-en-правила">Название на английском</label><input id="заголовок-en-правила" value="{name}" maxlength="2000">
          <label for="описание-en-правила">Описание на английском</label><textarea id="описание-en-правила" maxlength="2000">Category: {category} · Delivery: {delivery}</textarea>
          <button type="button" id="сохранить-правило-лотов">Сохранить правило</button>
          <button type="button" id="удалить-правило-лотов" disabled>Удалить выбранное правило</button>
          <p id="статус-правил-лотов" role="status" aria-live="polite"></p>
        </div>
      </details>
      <form id="форма-черновиков-лотов" class="faq-preview-form">
        <label for="товары-черновиков">ID товаров через запятую</label>
        <input id="товары-черновиков" maxlength="4000" required placeholder="Например: demo-1, demo-2">
        <label for="площадки-черновиков">Площадки</label>
        <select id="площадки-черновиков"><option value="FunPay">FunPay</option><option value="Playerok">Playerok</option><option value="both">FunPay и Playerok</option></select>
        <div class="ручные-поля-лотов" id="ручные-категории-лотов">
        <label for="исходная-категория-черновика">Категория товаров в локальном каталоге</label><input id="исходная-категория-черновика" maxlength="256" required>
        <label for="категория-фп-черновика">Категория FunPay (ID для сверки)</label><input id="категория-фп-черновика" maxlength="256" required>
        <label for="категория-по-черновика">Категория Playerok (ID для сверки API)</label><input id="категория-по-черновика" maxlength="256" disabled>
        </div>
        <label for="единиц-черновика">Единиц склада на лот</label><input id="единиц-черновика" type="number" min="1" max="100000" value="1" required>
        <label for="лотов-черновика">Количество продаж на лоте</label><input id="лотов-черновика" type="number" min="1" max="100000" value="1" required>
        <label for="язык-черновика">Основной язык предпросмотра</label><select id="язык-черновика"><option value="ru">Русский</option><option value="en">Английский</option></select>
        <details>
          <summary>Отдельные цены площадок</summary>
          <p>Для одного товара можно задать цены черновиков в валюте каталога. Пустое поле использует цену каталога. Реальные цены не меняются.</p>
          <label for="цена-funpay-черновика">Цена FunPay</label><input id="цена-funpay-черновика" inputmode="decimal" maxlength="24">
          <label for="цена-playerok-черновика">Цена Playerok</label><input id="цена-playerok-черновика" inputmode="decimal" maxlength="24">
        </details>
        <div class="ручные-поля-лотов" id="ручные-шаблоны-лотов">
        <label id="метка-названия-черновика" for="название-черновика">Название на русском</label><input id="название-черновика" value="{name}" maxlength="256" required>
        <label id="метка-описания-черновика" for="описание-черновика">Описание на русском</label><textarea id="описание-черновика" maxlength="2000" required>Категория: {category}
Способ выдачи: {delivery}</textarea>
        <label id="метка-названия-другого-черновика" for="название-другого-черновика">Название на английском</label><input id="название-другого-черновика" value="{name}" maxlength="256" required>
        <label id="метка-описания-другого-черновика" for="описание-другого-черновика">Описание на английском</label><textarea id="описание-другого-черновика" maxlength="2000" required>Category: {category}
Delivery: {delivery}</textarea>
        <p>Поля шаблона · {name}, {category}, {delivery}, {price}, {currency}, {units}. Цена берётся из каталога или из полей цен черновика.</p>
        </div>
        <button type="submit">Проверить пакет</button>
        <button type="button" id="подготовить-по-правилам" hidden>Подготовить пакет по правилам категорий</button>
        <button type="button" id="ручной-режим-лотов" hidden>Вернуться к ручному вводу</button>
        <button type="button" id="сверить-лоты-playerok">Сверить привязки Playerok через API</button>
        <button type="button" id="сверить-лоты-funpay">Сверить привязки FunPay через сайт</button>
        <p>Запрос к площадке выполняется только по отдельному нажатию. До 12 привязанных лотов, только чтение.</p>
        <label id="метка-сохранения-наблюдений" hidden><input id="сохранить-наблюдения" type="checkbox"> Сохранить результат следующей сверки в папке проекта</label>
      </form>
      <p id="статус-черновиков" role="status" aria-live="polite">Пакет ещё не проверялся.</p>
      <ul id="результат-черновиков"></ul>
      <div id="действия-журнала-лотов" hidden>
        <button type="button" id="сохранить-черновик-лотов" disabled>Сохранить проверенный пакет</button>
        <button type="button" id="показать-журнал-лотов">История пакетов</button>
        <p id="статус-журнала-лотов" role="status" aria-live="polite"></p>
        <div id="журнал-черновиков"></div>
      </div>
    </section>
    <div class="card">
      <p>Локальные привязки товаров. Состояние лотов и связь с заказами на площадках здесь не проверяются.</p>
      <form class="панель-лотов" id="форма-фильтров-лотов" aria-label="Управление списком лотов">
        <div class="поле-фильтра-заказов">
          <label for="площадка-лота">Площадка лота</label>
          <select id="площадка-лота"><option value="">Все площадки</option><option>FunPay</option><option>Playerok</option></select>
        </div>
        <div class="поле-фильтра-заказов">
          <label for="поиск-лотов">Поиск по лотам</label>
          <input id="поиск-лотов" type="search" maxlength="256" placeholder="ID лота или товар">
        </div>
        <button id="загрузить-лоты" type="submit">Загрузить привязки</button>
      </form>
      <p id="статус-лотов" role="status" aria-live="polite">Привязки не загружены.</p>
      <div class="таблица-прокрутка">
        <table>
          <thead><tr><th>Площадка</th><th>Лот или карточка</th><th>Товар</th><th>Количество на продажу</th></tr></thead>
          <tbody id="строки-лотов"></tbody>
        </table>
      </div>
      <div class="панель-лотов" aria-label="Страницы лотов">
        <button id="лоты-назад" type="button" disabled>Назад</button>
        <span id="страница-лотов" aria-live="polite">Страница 1</span>
        <button id="лоты-вперёд" type="button" disabled>Вперёд</button>
      </div>
    </div>
    <section class="card" aria-labelledby="редактор-привязок-заголовок">
      <h3 id="редактор-привязок-заголовок">Цифровые привязки каталога</h3>
      <p>Редактирование меняет только локальную связь товара с лотом. Лоты, цены и остатки на площадках не изменяются. Для сохранения торговый сервис должен быть остановлен.</p>
      <form id="редактор-привязок" class="форма-правки-товара">
        <label>Товар каталога
          <input id="редактор-товар" list="редактор-товары" maxlength="128" required placeholder="Найдите или введите ID товара">
          <datalist id="редактор-товары"></datalist>
        </label>
        <label>Площадка
          <select id="редактор-площадка"><option>FunPay</option><option>Playerok</option></select>
        </label>
        <button type="submit" id="редактор-загрузить">Загрузить привязку</button>
        <label>ID лота для привязки <input id="редактор-лот" maxlength="128" disabled></label>
        <label>Единиц на продажу <input id="редактор-единиц" type="number" min="1" max="100000" disabled></label>
        <label><span><input id="редактор-подтверждение" type="checkbox" disabled> Подтверждаю изменение локальной привязки</span></label>
        <button type="button" id="редактор-сохранить" disabled>Сохранить привязку</button>
        <button type="button" id="редактор-удалить" disabled>Удалить привязку</button>
      </form>
      <p id="редактор-статус" role="status" aria-live="polite">Выберите товар и площадку.</p>
    </section>
    <section class="card" aria-labelledby="цифровая-привязка-заголовок">
      <h3 id="цифровая-привязка-заголовок">Проверка количества цифрового товара</h3>
      <p>Пробный расчёт по локальной привязке. Оплата и заказ имитируются. Склад, площадка и выдача не изменяются.</p>
      <form id="форма-цифровой-привязки">
        <div><label for="цифровая-площадка">Площадка</label>
          <select id="цифровая-площадка"><option>FunPay</option><option>Playerok</option></select></div>
        <div><label for="цифровой-лот">ID лота</label>
          <input id="цифровой-лот" maxlength="128" required placeholder="ID лота"></div>
        <div><label for="цифровые-продажи">Число продаж</label>
          <input id="цифровые-продажи" type="number" min="1" max="10000" value="1" required></div>
        <button type="submit" id="проверить-цифровую-привязку">Рассчитать</button>
      </form>
      <p id="статус-цифровой-привязки" role="status" aria-live="polite">Расчёт ещё не выполнялся.</p>
    </section>
    </section>
    <section class="страница" data-page="раздел-сообщения" hidden>
      <h2 id="раздел-сообщения">Сообщения покупателей</h2>
      <section class="card" aria-labelledby="funpay-inbox-title" id="funpay-inbox" data-available="false">
        <h3 id="funpay-inbox-title">Переписка FunPay</h3>
        <p>Укажите числовой ID чата FunPay. Чтение выполняется по запросу и не вызывает отправку сообщений или отметку прочитанным.</p>
        <div id="funpay-index" data-available="false" hidden>
          <div class="сводка-playerok-заголовок">
            <h4>Чаты из локальных заказов</h4>
            <button type="button" id="funpay-index-load">Загрузить список чатов</button>
          </div>
          <p>Список строится по журналу заказов. Выбор заполняет ID, переписка загружается отдельно.</p>
          <p id="funpay-index-status" role="status" aria-live="polite">Список ещё не загружен.</p>
          <div id="funpay-index-list" class="playerok-inbox-list"></div>
        </div>
        <form id="funpay-inbox-form" class="faq-preview-form">
          <label for="funpay-chat-id">ID чата FunPay</label>
          <input id="funpay-chat-id" inputmode="numeric" pattern="[1-9][0-9]{0,14}" maxlength="15" required placeholder="Числовой ID чата">
          <button type="submit" id="funpay-inbox-load" disabled>Загрузить переписку</button>
        </form>
        <p id="funpay-demo-hint" hidden>Демонстрационный чат имеет ID 123456789.</p>
        <p id="funpay-inbox-status" role="status" aria-live="polite">Переписка ещё не загружалась.</p>
        <div id="funpay-inbox-messages" class="playerok-inbox-messages" role="log" aria-live="polite"></div>
      </section>
      <section class="card" aria-labelledby="playerok-inbox-title">
        <div class="сводка-playerok-заголовок">
          <h3 id="playerok-inbox-title">Входящие чаты Playerok</h3>
          <button id="обновить-чаты-playerok" type="button">Обновить список</button>
        </div>
        <p>Запросы выполняются только после явных действий. Панель не вызывает методы отправки сообщений или явной отметки чата прочитанным. Побочные эффекты запросов чтения на стороне площадки отдельно не подтверждались.</p>
        <div class="playerok-inbox-grid">
          <section class="playerok-inbox-pane" aria-labelledby="playerok-inbox-chats-title">
            <h4 id="playerok-inbox-chats-title">Чаты</h4>
            <div id="список-чатов-playerok" class="playerok-inbox-list" aria-label="Чаты Playerok"></div>
          </section>
          <section class="playerok-inbox-pane" aria-labelledby="playerok-inbox-messages-title">
            <h4 id="playerok-inbox-messages-title">Сообщения</h4>
            <div id="сообщения-чата-playerok" class="playerok-inbox-messages" role="log" aria-live="polite">Выберите чат после обновления списка.</div>
          </section>
        </div>
        <p id="статус-чатов-playerok" role="status" aria-live="polite">Список чатов ещё не загружался.</p>
      </section>
      <div class="faq-редактор-сетка">
      <section class="card" aria-labelledby="faq-preview-title">
        <h3 id="faq-preview-title">Черновик ответа покупателю</h3>
        <p>Введите вопрос вручную или перенесите текст из чата Playerok или FunPay. Выберите товар и источник ответа. Черновик не отправляется и требует проверки оператором.</p>
        <p>Если список товаров ещё не загружен, откройте <a href="#раздел-каталог">каталог</a> и нажмите «Загрузить каталог».</p>
        <form id="faq-preview-form" class="faq-preview-form">
          <label for="faq-preview-source">Источник ответа</label>
          <select id="faq-preview-source"><option value="catalog">Поля каталога</option><option value="approved">Утверждённая база FAQ</option><option value="local_ai">Локальная модель и утверждённая база FAQ</option></select>
          <label for="faq-preview-language">Язык ответа</label>
          <select id="faq-preview-language"><option value="ru">Русский</option><option value="en">Английский</option></select>
          <label for="faq-preview-product">Товар для черновика ответа</label>
          <select id="faq-preview-product" required disabled>
            <option value="">Сначала загрузите каталог</option>
          </select>
          <label for="faq-preview-question">Вопрос покупателя</label>
          <textarea id="faq-preview-question" rows="3" maxlength="1000" required placeholder="Например: Сколько стоит?"></textarea>
          <button id="faq-preview-submit" type="submit" disabled>Составить черновик</button>
        </form>
        <p id="faq-preview-status" role="status" aria-live="polite">Черновик ещё не создавался.</p>
        <p id="faq-preview-answer" class="faq-preview-answer"></p>
      </section>
      <section class="card" aria-labelledby="faq-staging-title">
        <h3 id="faq-staging-title">Подготовка базы ответов</h3>
        <p>Записи сохраняются в отдельный черновик проекта. Рабочая база не изменяется. Экспорт можно проверить и перенести вручную.</p>
        <button id="faq-stage-load" type="button">Загрузить черновик</button>
        <p id="faq-stage-comparison" role="status" aria-live="polite"></p>
        <pre id="faq-stage-conflict-details" hidden></pre>
        <fieldset id="faq-stage-fields" disabled class="faq-preview-form">
          <label for="faq-stage-list">Запись</label>
          <select id="faq-stage-list"><option value="">Новая запись</option></select>
          <label for="faq-stage-id">ID записи</label>
          <input id="faq-stage-id" maxlength="128">
          <label for="faq-stage-product">ID товара из каталога</label>
          <input id="faq-stage-product" maxlength="256">
          <label for="faq-stage-ru-q">Варианты вопроса на русском, по одному в строке</label>
          <textarea id="faq-stage-ru-q" maxlength="32000"></textarea>
          <label for="faq-stage-ru-a">Ответ на русском</label>
          <textarea id="faq-stage-ru-a" maxlength="1000"></textarea>
          <label for="faq-stage-en-q">Варианты вопроса на английском, по одному в строке</label>
          <textarea id="faq-stage-en-q" maxlength="32000"></textarea>
          <label for="faq-stage-en-a">Ответ на английском</label>
          <textarea id="faq-stage-en-a" maxlength="1000"></textarea>
          <label class="параметр-помощника"><input id="faq-stage-approved" type="checkbox"> Я проверил текст и разрешаю включить его в экспорт</label>
          <button id="faq-stage-save" type="button">Сохранить запись в черновик</button>
          <button id="faq-stage-delete" type="button">Удалить выбранную запись</button>
          <button id="faq-stage-rebase" type="button">Объединить независимые изменения</button>
          <button id="faq-stage-export" type="button">Показать JSON для экспорта</button>
          <label for="faq-stage-json">Проверенный JSON</label>
          <textarea id="faq-stage-json" readonly></textarea>
        </fieldset>
        <p id="faq-stage-status" role="status" aria-live="polite">Черновик ещё не загружен.</p>
      </section>
      </div>
    </section>
    <section class="страница" data-page="раздел-склад" hidden>
    <h2 id="раздел-склад">Остатки склада торгового ядра</h2>
    <div class="card">
      <p>Агрегаты по товарам из SQLite торгового ядра: доступно, зарезервировано, использовано и ручная проверка. Идентификаторы отдельных единиц не показываются; данные читаются без записи.</p>
      <button id="показать-остатки-склада" type="button">Загрузить остатки</button>
      <p id="статус-остатков-склада" role="status" aria-live="polite">Остатки не загружены.</p>
      <label for="поиск-остатков-склада">Поиск по ID товара в загруженном списке</label>
      <input id="поиск-остатков-склада" type="search" maxlength="256" placeholder="Например, DEMO-CARD-001">
      <div class="таблица-прокрутка таблица-склада таблица-остатков-склада">
        <table aria-label="Остатки склада по товарам">
          <thead><tr><th scope="col">ID товара</th><th scope="col">Доступно</th><th scope="col">Зарезервировано</th><th scope="col">Использовано</th><th scope="col">Ручная проверка</th></tr></thead>
          <tbody id="строки-остатков-склада"></tbody>
        </table>
      </div>
      <div aria-label="Страницы склада">
        <button id="предыдущая-страница-склада" type="button" disabled>Назад</button>
        <span id="страница-склада" aria-live="polite">Страница 1 из 1</span>
        <button id="следующая-страница-склада" type="button" disabled>Вперёд</button>
      </div>
      <h3>История складских операций</h3>
      <p>Последние события из журнала торгового ядра. Содержимое аудита и ID отдельных единиц не показываются.</p>
      <button id="загрузить-историю-склада" type="button">Загрузить историю</button>
      <p id="статус-истории-склада" role="status" aria-live="polite">История не загружена.</p>
      <div class="таблица-прокрутка таблица-склада таблица-истории-склада" hidden>
        <table aria-label="История складских операций">
          <thead><tr><th scope="col">Время (UTC)</th><th scope="col">Операция</th><th scope="col">ID товара</th><th scope="col">Количество</th></tr></thead>
          <tbody id="строки-истории-склада"></tbody>
        </table>
      </div>
    </div>
    </section>
    <section class="страница" data-page="раздел-рынок" hidden>
    <h2 id="раздел-рынок">Рыночные снимки</h2>
    <div class="card">
      <p>Только сохранённые локальные снимки: они могут устареть. Текущий сетевой скан не выполняется; цены и лоты не изменяются.</p>
      <button id="показать-рынок" type="button">Загрузить снимки рынка</button>
      <p id="статус-рынка" role="status" aria-live="polite">Рыночные данные не загружены.</p>
      <div class="таблица-прокрутка">
        <table>
          <thead><tr><th>Товар</th><th>Цена продажи</th><th>Минимум рынка</th><th>Предложений</th><th>Доступно</th><th>Позиция</th><th>Тенденция</th><th>Снимок UTC</th></tr></thead>
          <tbody id="строки-рынка"></tbody>
        </table>
      </div>
    </div>
    </section>
    <section class="страница" data-page="раздел-цены" hidden>
    <h2 id="раздел-цены">Сценарный расчёт цены без изменений</h2>
    <div class="card">
      <p>Сценарные параметры действуют только для этого запроса и не сохраняются. Комиссия поставщика — сумма на единицу; маржа и комиссия продажи — доли от цены. В конкурентном режиме используются только сохранённые снимки, которые могут устареть. Расчёт ничего не публикует.</p>
      <label for="режим-цены">Режим расчёта</label>
      <select id="режим-цены"><option value="safe">Безопасный</option><option value="competitive">Конкурентный по сохранённому рынку</option></select>
      <label for="целевая-маржа">Целевая маржа (доля от 0 до 1)</label>
      <input id="целевая-маржа" type="number" min="0" max="0.999999999" step="any" required>
      <label for="комиссия-продажи">Комиссия продажи (доля от 0 до 1)</label>
      <input id="комиссия-продажи" type="number" min="0" max="0.999999999" step="any" required>
      <label for="комиссия-поставщика">Дополнительная комиссия поставщика (сумма на товар в валюте каталога)</label>
      <input id="комиссия-поставщика" type="number" min="0" step="any" required>
      <label for="предел-изменения">Максимальное изменение цены (проценты, от 0 до 100)</label>
      <input id="предел-изменения" type="number" min="0" max="100" step="any" required>
      <button id="рассчитать-цену" type="button">Рассчитать сценарий</button>
      <p id="статус-цен" role="status" aria-live="polite">Ценовой сценарий не рассчитан.</p>
      <div class="таблица-прокрутка">
        <table>
          <thead><tr><th>Товар</th><th>Цена сейчас</th><th>Себестоимость сценария</th><th>Минимум с маржой</th><th>Минимум рынка</th><th>Снимок рынка UTC</th><th>Цена в сценарии</th><th>Прибыль по сценарию</th><th>Изменение</th><th>Статус</th></tr></thead>
          <tbody id="строки-цен"></tbody>
        </table>
      </div>
    </div>
    </section>
    <section class="страница" data-page="раздел-аналитика" hidden>
    <h2 id="раздел-аналитика">Аналитика магазина</h2>
      <p>Переходы к проверенным источникам финансовых, заказных, складских и рыночных данных.</p>
      <div class="аналитика-источники" aria-label="Разделы аналитики">
        <article class="card карточка-источника-аналитики">
          <h3>Финансы и прибыль</h3>
          <p>Подтверждённая выручка, себестоимость и прибыль с разбивкой по товарам, площадкам и поставщикам.</p>
          <a class="кнопка-перехода" href="#раздел-финансы" data-dashboard-page="раздел-финансы">Открыть финансовый отчёт</a>
        </article>
        <article class="card карточка-источника-аналитики">
          <h3>Заказы</h3>
          <p>Список заказов, фильтры по состоянию и доступная история операций.</p>
          <a class="кнопка-перехода" href="#раздел-заказы" data-dashboard-page="раздел-заказы">Открыть список заказов</a>
        </article>
        <article class="card карточка-источника-аналитики">
          <h3>Склад</h3>
          <p>Доступные, зарезервированные и использованные товары, а также история складских операций.</p>
          <a class="кнопка-перехода" href="#раздел-склад" data-dashboard-page="раздел-склад">Открыть склад</a>
        </article>
        <article class="card карточка-источника-аналитики">
          <h3>Рыночные снимки</h3>
          <p>Только сохранённые снимки конкурентов. Сетевой поиск и изменение цен не запускаются.</p>
          <a class="кнопка-перехода" href="#раздел-рынок" data-dashboard-page="раздел-рынок">Открыть снимки рынка</a>
        </article>
        <article class="card карточка-источника-аналитики">
          <h3>Поставщики</h3>
          <p>Сравнение подтверждённой цены и наличия в пробном режиме; закупки и импорт выключены.</p>
          <a class="кнопка-перехода" href="#раздел-поставщики" data-dashboard-page="раздел-поставщики">Открыть сравнение поставщиков</a>
        </article>
      </div>
      <p class="аналитика-пояснение">Новые расчёты здесь не выполняются: периоды, валюты и источники остаются на специализированных страницах.</p>
    </section>
    <section class="страница" data-page="раздел-финансы" hidden>
    <h2 id="раздел-финансы">Финансы</h2>
    <div class="card">
      <p>Только подтверждённые записи с полными суммами и одним явно указанным трёхбуквенным кодом валюты. Значения не конвертируются.</p>
      <label for="период-финансов">Период отчёта</label>
      <select id="период-финансов">
        <option value="all">Всё время</option>
        <option value="7d">Последние 7 дней</option>
        <option value="30d">Последние 30 дней</option>
        <option value="90d">Последние 90 дней</option>
      </select>
      <button id="загрузить-финансы" type="button">Загрузить отчёт</button>
      <button id="экспорт-финансов" type="button" disabled>Экспорт отчёта JSON</button>
      <div id="блок-экспорта-финансов" hidden>
        <p>Экспорт содержит показанные агрегаты. При ограничении групп первые 100 строк включены в отчёт.</p>
        <label for="json-экспорта-финансов">Данные отчёта для копирования</label>
        <textarea id="json-экспорта-финансов" rows="8" readonly></textarea>
        <button id="скачать-финансы" type="button">Скачать JSON</button>
      </div>
      <p id="статус-финансов" role="status" aria-live="polite">Финансовый отчёт не загружен.</p>
      <h3>Динамика продаж</h3>
      <p>Выручка, прибыль после комиссий и число заказов по дням UTC. Показаны дни с подтверждёнными записями.</p>
      <div id="финансы-динамика" class="обзор-не-live"><p>За период «Всё время» показаны сводные итоги. Чтобы увидеть динамику по дням, выберите 7, 30 или 90 дней и загрузите отчёт.</p></div>
      <h3>Общие расходы магазина</h3>
      <p>Расходы, которые ещё не включены в записи заказов, вычитаются из чистой прибыли магазина один раз.</p>
      <p id="статус-расходов-магазина" role="status" aria-live="polite">Журнал расходов не загружен.</p>
      <div id="блок-оборачиваемости">
      <h3>Оборачиваемость склада</h3>
      <p>Расчёт за полные сутки UTC по себестоимости продаж и среднему дневному остатку по себестоимости.</p>
      <label for="период-оборачиваемости">Период оборачиваемости</label>
      <select id="период-оборачиваемости">
        <option value="7d">7 полных дней</option><option value="30d">30 полных дней</option>
        <option value="90d">90 полных дней</option>
      </select>
      <button id="загрузить-оборачиваемость" type="button">Рассчитать оборачиваемость</button>
      <p id="статус-оборачиваемости" role="status" aria-live="polite">Расчёт не загружен.</p>
      <div class="таблица-прокрутка"><table><thead><tr><th>Показатель</th><th>Значение</th></tr></thead>
        <tbody id="строки-оборачиваемости"></tbody></table></div>
      </div>
      <p>Прибыль после комиссий учитывает себестоимость и комиссии. Чистая прибыль дополнительно вычитает явно записанные возвраты и прочие расходы. При неполных данных она не показывается.</p>
      <h3>Прибыль после комиссий по площадкам</h3>
      <p id="статус-диаграммы" role="status" aria-live="polite">Диаграмма появится после загрузки отчёта.</p>
      <div id="финансовая-диаграмма" class="финансовая-диаграмма"></div>
      <div class="таблица-прокрутка">
        <table>
          <thead><tr><th>Показатель</th><th>Значение</th></tr></thead>
          <tbody id="строки-финансов"></tbody>
        </table>
      </div>
      <h3>По товарам</h3>
      <label for="поиск-финансов-товары">Поиск по названию товара (не более 100 групп)</label>
      <input id="поиск-финансов-товары" type="search" maxlength="256" placeholder="Введите название товара">
      <button id="предыдущая-страница-финансов-товары" type="button" disabled>Назад</button>
      <span id="страница-финансов-товары">Страница 1 из 1</span>
      <button id="следующая-страница-финансов-товары" type="button" disabled>Вперёд</button>
      <p id="статус-финансов-товары" role="status" aria-live="polite"></p>
      <div class="таблица-прокрутка"><table><thead><tr><th>Товар</th><th>Заказов</th><th>Выручка</th><th>После комиссий</th><th>Чистая прибыль</th></tr></thead><tbody id="финансы-товары"></tbody></table></div>
      <h3>По категориям</h3>
      <label for="поиск-финансов-категории">Поиск по названию категории (не более 100 групп)</label>
      <input id="поиск-финансов-категории" type="search" maxlength="256" placeholder="Введите категорию">
      <button id="предыдущая-страница-финансов-категории" type="button" disabled>Назад</button>
      <span id="страница-финансов-категории">Страница 1 из 1</span>
      <button id="следующая-страница-финансов-категории" type="button" disabled>Вперёд</button>
      <p id="статус-финансов-категории" role="status" aria-live="polite"></p>
      <div class="таблица-прокрутка"><table><thead><tr><th>Категория</th><th>Заказов</th><th>Выручка</th><th>После комиссий</th><th>Чистая прибыль</th></tr></thead><tbody id="финансы-категории"></tbody></table></div>
      <h3>По площадкам</h3>
      <label for="поиск-финансов-площадки">Поиск по названию площадки (не более 100 групп)</label>
      <input id="поиск-финансов-площадки" type="search" maxlength="256" placeholder="Введите площадку">
      <button id="предыдущая-страница-финансов-площадки" type="button" disabled>Назад</button>
      <span id="страница-финансов-площадки">Страница 1 из 1</span>
      <button id="следующая-страница-финансов-площадки" type="button" disabled>Вперёд</button>
      <p id="статус-финансов-площадки" role="status" aria-live="polite"></p>
      <div class="таблица-прокрутка"><table><thead><tr><th>Площадка</th><th>Заказов</th><th>Выручка</th><th>После комиссий</th><th>Чистая прибыль</th></tr></thead><tbody id="финансы-площадки"></tbody></table></div>
      <h3>По поставщикам</h3>
      <label for="поиск-финансов-поставщики">Поиск по названию поставщика (не более 100 групп)</label>
      <input id="поиск-финансов-поставщики" type="search" maxlength="256" placeholder="Введите поставщика">
      <button id="предыдущая-страница-финансов-поставщики" type="button" disabled>Назад</button>
      <span id="страница-финансов-поставщики">Страница 1 из 1</span>
      <button id="следующая-страница-финансов-поставщики" type="button" disabled>Вперёд</button>
      <p id="статус-финансов-поставщики" role="status" aria-live="polite"></p>
      <div class="таблица-прокрутка"><table><thead><tr><th>Поставщик</th><th>Заказов</th><th>Выручка</th><th>После комиссий</th><th>Чистая прибыль</th></tr></thead><tbody id="финансы-поставщики"></tbody></table></div>
    </div>
    </section>
    <section class="страница" data-page="раздел-модули" hidden>
    <h2 id="раздел-модули">Модули</h2>
    <div class="сетка-модулей">
    <section class="card">
      <h3>Установленные модули</h3>
      <div class="состояние-модулей" role="status" aria-live="polite">
        <span aria-hidden="true">М</span>
        <div>
          <p id="статус-установленных-модулей">Список не загружен.</p>
          <p id="описание-установленных-модулей">Загрузка состояния модулей.</p>
        </div>
      </div>
      <ul id="установленные-модули"></ul>
    </section>
    <section class="card">
      <h3>Подготовленные расширения</h3>
      <p>Проектное хранилище для подготовки. Переключение сохраняет состояние пакета. Код расширений не запускается.</p>
      <p id="пояснение-действий-модулей-демо" role="note" hidden>В демонстрационном режиме доступен только просмотр. Подготовка расширений, журнал и фоновые подписки отключены.</p>
      <button id="загрузить-подготовленные-модули" type="button">Загрузить подготовленные расширения</button>
      <details id="список-доверенных-издателей">
        <summary>Доверенные издатели</summary>
        <p>Закрепляйте ключ только после независимой проверки его источника. Подпись пакета сама по себе не подтверждает издателя. Отозванный ключ повторно включить нельзя.</p>
        <label for="название-доверенного-издателя">Название издателя</label>
        <input id="название-доверенного-издателя" type="text" maxlength="120" autocomplete="off">
        <label for="источник-проверки-издателя">Как проверен источник ключа</label>
        <input id="источник-проверки-издателя" type="text" maxlength="1000" autocomplete="off">
        <label for="ключ-доверенного-издателя">Открытый ключ Ed25519 (64 символа hex)</label>
        <input id="ключ-доверенного-издателя" type="text" maxlength="64" autocomplete="off" spellcheck="false">
        <label class="плагин-обновление"><input id="подтвердить-доверие-издателю" type="checkbox"> Я независимо проверил источник и отпечаток ключа</label>
        <button id="закрепить-ключ-издателя" type="button">Закрепить ключ</button>
        <button id="журнал-доверия-издателей" type="button">Показать журнал доверия</button>
        <p id="статус-доверенных-издателей" role="status" aria-live="polite">Список ещё не загружен.</p>
        <ul id="список-издателей"></ul>
        <pre id="аудит-доверенных-издателей" hidden></pre>
      </details>
      <details id="импорт-подписанного-модуля">
        <summary>Добавить подписанный пакет</summary>
        <p>Пакет сохранится только в проектном хранилище. Он не распаковывается и не запускается. Перед импортом независимо проверьте издателя и его открытый ключ.</p>
        <label for="манифест-подписанного-модуля">Манифест JSON (до 64 КиБ)</label>
        <input id="манифест-подписанного-модуля" type="file" accept="application/json,.json">
        <label for="файл-пакета-модуля">Пакет расширения (до 10 МиБ)</label>
        <input id="файл-пакета-модуля" type="file" accept=".wasm,.bin,application/octet-stream">
        <label for="подпись-пакета-модуля">Подпись издателя Ed25519 (ровно 64 байта)</label>
        <input id="подпись-пакета-модуля" type="file" accept=".sig,.bin,application/octet-stream">
        <label for="ключ-издателя-модуля">Проверенный открытый ключ издателя (64 символа hex)</label>
        <input id="ключ-издателя-модуля" type="text" inputmode="text" maxlength="64" autocomplete="off" spellcheck="false" placeholder="Открытый ключ Ed25519">
        <label class="плагин-обновление"><input id="обновить-подписанный-модуль" type="checkbox"> Это обновление уже подготовленного модуля</label>
        <button id="импортировать-подписанный-модуль" type="button">Проверить подпись и сохранить</button>
        <p id="статус-импорта-подписанного-модуля" role="status" aria-live="polite">Импорт ещё не выполнялся.</p>
        <pre id="сведения-подписанного-модуля" hidden></pre>
      </details>
      <button id="аудит-подготовленных-модулей" type="button">Показать журнал плана</button>
      <p id="статус-подготовленных-модулей" role="status" aria-live="polite">Список ещё не запрошен.</p>
      <ul id="подготовленные-модули"></ul>
      <pre id="журнал-подготовленных-модулей" hidden></pre>
      <button id="обновить-подписки-модулей" type="button">Обновить подписки</button>
      <p id="статус-подписок-модулей" role="status" aria-live="polite">Подписки ещё не запрошены.</p>
      <ul id="список-подписок-модулей"></ul>
    </section>
    <section class="card карточка-каталога-модулей">
      <h3>Каталог подключаемых модулей</h3>
      <p id="статус-модулей">Список модулей не загружен.</p>
      <ul id="модули"></ul>
    </section>
    </div>
    </section>
    <section class="страница" data-page="раздел-поставщики" hidden>
    <h2 id="раздел-поставщики">Поставщики</h2>
    <div class="card">
      <p>Пробное сравнение цен и наличия. Закупки и импорт не выполняются.</p>
      <button id="показать-сравнение" type="button">Показать сравнение</button>
      <div id="сравнение-поставщиков" class="результат-сравнения-поставщиков" role="status" aria-live="polite">Сравнение ещё не загружено.</div>
    </div>
    <div class="card" id="предпросмотр-gengine">
      <h3>Снимок каталога G-Engine</h3>
      <p>Проверьте разрешённый локальный снимок каталога. Предложения показаны по возрастанию цены без подключения к поставщику и сохранения файла.</p>
      <form id="форма-снимка-gengine" class="форма-правки-товара">
        <label for="файл-gengine">JSON со страницами каталога</label>
        <input id="файл-gengine" type="file" accept=".json,application/json" required>
        <label for="валюта-gengine">Подтверждённая валюта цены</label>
        <select id="валюта-gengine" required><option value="">Выберите валюту</option><option value="RUB">Рубль (₽)</option><option value="USD">Доллар США ($)</option><option value="EUR">Евро (€)</option></select>
        <label for="поиск-gengine">Поиск по названию или ID</label>
        <input id="поиск-gengine" type="search" maxlength="64">
        <button type="submit">Проверить снимок</button>
      </form>
      <p id="статус-gengine" role="status" aria-live="polite">Снимок ещё не проверен.</p>
      <div id="результат-gengine" hidden>
        <div class="таблица-прокрутка">
          <table><thead><tr><th>Товар</th><th>Номинал</th><th>Предложение</th><th>Цена</th><th>Остаток</th><th>Активация</th><th>Действие</th></tr></thead><tbody id="строки-gengine"></tbody></table>
        </div>
        <div class="действия-импорта"><button id="назад-gengine" type="button" disabled>Предыдущая страница</button><button id="далее-gengine" type="button" disabled>Следующая страница</button></div>
      </div>
      <div id="область-подготовки-gengine" hidden>
        <h4>Подготовка выбранного предложения</h4>
        <p id="выбор-gengine"></p>
        <p>Товар попадёт в отдельный подготовленный каталог с нулевым локальным остатком.</p>
        <form id="форма-подготовки-gengine" class="форма-правки-товара">
          <label for="id-подготовки-gengine">Локальный ID</label><input id="id-подготовки-gengine" required maxlength="128">
          <label for="категория-подготовки-gengine">Категория</label><input id="категория-подготовки-gengine" required maxlength="128">
          <label for="цена-подготовки-gengine">Цена продажи в выбранной валюте</label><input id="цена-подготовки-gengine" required inputmode="decimal">
          <label for="выдача-подготовки-gengine">Способ выдачи</label><input id="выдача-подготовки-gengine" required maxlength="80" value="Ручная проверка">
          <label for="риск-подготовки-gengine">Уровень риска</label><input id="риск-подготовки-gengine" required maxlength="80" value="Требует проверки">
          <button type="submit">Проверить сопоставление</button>
          <button id="сохранить-gengine" type="button" disabled>Сохранить в подготовленный каталог</button>
        </form>
        <p id="статус-подготовки-gengine" role="status" aria-live="polite"></p>
      </div>
    </div>
    <div class="card">
      <h3>Подготовка каталога поставщика</h3>
      <p>Товары сохраняются в отдельный каталог проекта с нулевым локальным остатком. Рабочий каталог и закупки не изменяются.</p>
      <button id="загрузить-поставщиков" type="button">Загрузить настройки и подготовленные товары</button>
      <p id="статус-импорта" role="status" aria-live="polite">Подготовка ещё не загружена. Сначала загрузите настройки поставщиков.</p>
      <div id="область-подготовки-поставщика" hidden>
      <label for="источник-импорта">Поставщик</label>
      <select id="источник-импорта"></select>
      <button id="читать-каталог-поставщика" type="button">Прочитать каталог поставщика</button>
      <div class="баланс-поставщика">
        <label for="валюта-баланса-поставщика">Валюта баланса</label>
        <select id="валюта-баланса-поставщика"><option value="RUB">Российский рубль (₽)</option><option value="USD">Доллар США ($)</option></select>
        <button id="читать-баланс-поставщика" type="button" disabled>Проверить баланс и лимит</button>
        <p id="баланс-поставщика" role="status" aria-live="polite">Баланс ещё не запрошен.</p>
      </div>
      <details class="пакет-импорта">
        <summary>История поставщика</summary>
        <p>Выберите историю заказов или операций. Используется валюта запросов выше. Между запросами истории выдерживается пауза не менее 5 секунд.</p>
        <label for="вид-истории-поставщика">Вид истории</label>
        <select id="вид-истории-поставщика"><option value="orders">Заказы</option><option value="transactions">Операции баланса</option></select>
        <div class="действия-импорта">
          <button id="читать-историю-поставщика" type="button" disabled>Загрузить историю</button>
          <button id="назад-история-поставщика" type="button" disabled>Предыдущая страница</button>
          <button id="далее-история-поставщика" type="button" disabled>Следующая страница</button>
        </div>
        <p id="статус-истории-поставщика" role="status" aria-live="polite">История ещё не запрошена.</p>
        <ul id="записи-истории-поставщика"></ul>
      </details>
      <div id="область-каталога-поставщика" hidden>
      <form id="форма-импорта-поставщика">
        <label for="товар-импорта">Товар поставщика</label><select id="товар-импорта" required></select>
        <label id="метка-количества-littlefox" for="количество-littlefox" hidden>Количество для расчёта LittleFox</label>
        <input id="количество-littlefox" type="number" min="1" max="100" step="1" value="1" required hidden disabled>
        <label for="id-импорта">Локальный ID</label><input id="id-импорта" required maxlength="128">
        <label for="категория-импорта">Категория</label><input id="категория-импорта" required maxlength="128">
        <label for="цена-импорта">Цена продажи</label><input id="цена-импорта" required inputmode="decimal">
        <label for="отображаемая-валюта-импорта">Валюта поставщика</label><input id="отображаемая-валюта-импорта" required maxlength="80" readonly><input id="валюта-импорта" type="hidden" maxlength="12">
        <label for="выдача-импорта">Способ выдачи</label><input id="выдача-импорта" required maxlength="80">
        <label for="риск-импорта">Уровень риска</label><input id="риск-импорта" required maxlength="80">
        <div class="действия-импорта">
          <button type="submit">Проверить сопоставление</button>
          <button id="сохранить-импорт" type="button" disabled>Сохранить в подготовленный каталог</button>
        </div>
      </form>
      <details>
        <summary>Сведения о выбранном товаре поставщика</summary>
        <p id="категория-источника-импорта">Категория не указана.</p>
        <pre id="описание-источника-импорта">Описание не указано.</pre>
      </details>
      <p id="пояснение-пакета-littlefox" hidden>Для LittleFox подготовьте каждый товар отдельно, чтобы проверить оптовую цену и количество.</p>
      <details id="пакет-импорта-поставщика" class="пакет-импорта">
        <summary>Пакетная подготовка товаров</summary>
        <p>Прочитайте каталог выше, выберите до 100 товаров и заполните сопоставление для каждого. Пакет сохраняется целиком после проверки.</p>
        <form id="форма-пакета-импорта">
          <label for="товары-пакета-импорта">Товары поставщика</label>
          <select id="товары-пакета-импорта" multiple size="6"></select>
          <div id="строки-пакета-импорта"></div>
          <div class="действия-импорта">
            <button type="submit">Проверить пакет</button>
            <button id="сохранить-пакет-импорта" type="button" disabled>Сохранить пакет</button>
          </div>
        </form>
        <p id="статус-пакета-импорта" role="status" aria-live="polite">Пакет ещё не подготовлен.</p>
        <pre id="предпросмотр-пакета-импорта"></pre>
      </details>
      </div>
      <pre id="предпросмотр-импорта"></pre>
      <div id="пакет-черновиков-поставщика" hidden></div>
      <ul id="подготовленные-товары"></ul>
      <button id="экспорт-импорта" type="button">Создать снимок каталога</button>
      </div>
    </div>
    </section>
    <section class="страница" data-page="раздел-настройки" hidden>
    <h2 id="раздел-настройки">Настройки</h2>
    <div class="card">
      <p>Параметры режима доступны только для просмотра. Изменение настроек и конфигурации магазина из панели выключено.</p>
      <p id="статус-настроек" role="status" aria-live="polite">Настройки режима ещё не загружены.</p>
      <ul id="настройки-режима"></ul>
    </div>
    </section>
    <section class="страница" data-page="раздел-автоматизация" hidden>
    <h2 id="раздел-автоматизация">Автоматизация</h2>
    <section class="card автоматизация-вступление">
      <span class="автоматизация-метка">Только чтение</span>
      <p>Здесь показаны только подтверждённые безопасные настройки панели и доступные режимы. Страница не запускает выдачу, публикацию цен, создание лотов или фоновые задачи.</p>
      <p id="пояснение-состояния-автоматизации" role="status" aria-live="polite">Сверяю безопасные настройки режима…</p>
    </section>
    <div class="card">
      <h3>Аварийная остановка отправок Steam</h3>
      <p>Проверка локального предохранителя отправок и подтверждений ASF. Уже начатый запрос мог завершиться.</p>
      <button id="проверить-остановку" type="button">Проверить предохранитель</button>
      <p id="статус-остановки" role="status" aria-live="polite">Состояние не проверено.</p>
    </div>
    <div class="автоматизация-сетка" aria-label="Состояния автоматизации">
      <article class="card автоматизация-карточка"><span>Автовыдача</span><strong id="статус-автовыдачи" data-state="unknown">Не подтверждено</strong><small>Изменения заказа и передача товара из этой страницы недоступны.</small></article>
      <article class="card автоматизация-карточка"><span>Расчёт ценообразования</span><strong id="статус-предпросмотра-цен" data-state="info">Ручной пробный расчёт</strong><small>Сценарий запускается только вручную в разделе «Цены»; цены автоматически не меняются.</small></article>
      <article class="card автоматизация-карточка"><span>Изменение реальных цен и лотов</span><strong id="статус-изменения-цен-и-лотов" data-state="unknown">Не подтверждено</strong><small>Состояние публикуется только при подтверждённом безопасном режиме.</small></article>
      <article class="card автоматизация-карточка"><span>Автосоздание лотов</span><strong id="статус-автосоздания-лотов" data-state="info">Не подключено к панели</strong><small>Управление созданием лотов из панели не подключено.</small></article>
      <article class="card автоматизация-карточка"><span>Планировщик</span><strong id="статус-планировщика" data-state="unknown">Не подтверждено</strong><small>Панель только для чтения не показывает состояние планировщика.</small></article>
    </div>
    <section class="card автоматизация-очередь">
      <h3>Очередь событий Playerok</h3>
      <p id="очередь-автоматизации" role="status" aria-live="polite">Агрегаты очереди не подтверждены.</p>
      <small>Это локальная очередь событий, а не планировщик. Идентификаторы событий и заказов не показываются.</small>
    </section>
    </section>
    <section class="страница" data-page="раздел-журналы" hidden>
    <h2 id="раздел-журналы">Системные журналы</h2>
    <div class="card">
      <p>Только чтение. Показывается ограниченный хвост разрешённых журналов; секреты маскируются.</p>
      <button id="обновить-журналы" type="button">Обновить журналы</button>
      <p id="статус-журналов" role="status" aria-live="polite">Журналы ещё не загружены.</p>
      <div id="список-журналов"></div>
    </div>
    </section>
  </section>
  </main>
  </div>
  <script src="/app.js" defer></script>
</body>
</html>
"""
_JS = """'use strict';
const form = document.querySelector('#форма');
const tokenInput = document.querySelector('#токен');
const queueReview = Object.fromEntries(['source','load','next','status','table','rows'].map(
  key => [key, document.querySelector('#queue-review-' + key)]));
let queueReviewCursor = null;
let queueReviewGeneration = 0;
const queueReviewTypes = {paid:'Оплата', deal_paid:'Оплата', cancelled:'Отмена', refunded:'Возврат',
  reconcile_order:'Сверка заказа', sync:'Синхронизация', unknown:'Неизвестный тип'};
const playerokReviewTypes = {initial_sync:'Начальная синхронизация', item_paid:'Оплата товара',
  new_deal:'Новая сделка', new_message:'Новое сообщение', item_sent:'Товар отправлен',
  deal_confirmed:'Сделка подтверждена', deal_confirmed_automatically:'Автоподтверждение сделки',
  deal_rolled_back:'Откат сделки', deal_has_problem:'Проблема сделки',
  deal_problem_resolved:'Проблема решена', deal_status_changed:'Изменение статуса сделки'};
const playerokReviewStatuses = {paid:'Оплачено', pending:'Ожидает', sent:'Отправлено',
  confirmed:'Подтверждено', rolled_back:'Возврат', problem:'Проблема',
  problem_resolved:'Проблема решена', unknown:'Статус неизвестен'};
function formatQueueReviewType(value) {
  if (typeof value !== 'string') return null;
  if (Object.hasOwn(queueReviewTypes, value)) return queueReviewTypes[value];
  const parts = value.split(':');
  if (parts.length !== 2 || !Object.hasOwn(playerokReviewTypes, parts[0]) ||
      !Object.hasOwn(playerokReviewStatuses, parts[1])) return null;
  return playerokReviewTypes[parts[0]] + ' · ' + playerokReviewStatuses[parts[1]];
}
async function loadQueueReview(before = null) {
  const generation = ++queueReviewGeneration;
  const source = queueReview.source.value;
  queueReview.table.hidden = true;
  queueReview.rows.replaceChildren();
  queueReview.next.disabled = true;
  queueReviewCursor = null;
  queueReview.status.textContent = 'Читаю локальную очередь…';
  try {
    const response = await fetch('/api/queues/' + source + '/review' +
      (before === null ? '' : '?before=' + before), {headers:{Authorization:'Bearer ' + tokenInput.value.trim()}, cache:'no-store'});
    if (!response.ok) throw new Error(response.status === 401 ? 'Токен не принят.' : 'Локальная очередь недоступна.');
    const data = await response.json();
    if (generation !== queueReviewGeneration) return;
    if (!Array.isArray(data.события) || data.события.length > 50 ||
        !(data.до === null || Number.isSafeInteger(data.до) && data.до > 0)) throw new Error('Формат очереди не подтверждён.');
    for (const item of data.события) {
      if (!Number.isSafeInteger(item.номер) || item.номер < 1 || !Number.isSafeInteger(item.попытки) ||
          item.попытки < 0 || !(item.заказ === null || typeof item.заказ === 'string') ||
          !formatQueueReviewType(item.тип)) throw new Error('Формат очереди не подтверждён.');
      const row = document.createElement('tr');
      const cells = [['Номер записи', item.номер], ['Заказ', item.заказ || 'Не указан'],
        ['Тип', formatQueueReviewType(item.тип)], ['Попытки', item.попытки]];
      for (const [label, value] of cells) {
        const cell = document.createElement('td'); cell.dataset.label = label; cell.textContent = String(value); row.append(cell);
      }
      queueReview.rows.append(row);
    }
    queueReviewCursor = data.до;
    queueReview.table.hidden = data.события.length === 0;
    queueReview.next.disabled = queueReviewCursor === null;
    queueReview.status.textContent = data.события.length ? 'Показано записей: ' + data.события.length + '.' : 'Событий на проверке нет.';
  } catch (error) {
    if (generation === queueReviewGeneration) {
      queueReview.rows.replaceChildren();
      queueReview.status.textContent = error.message || 'Очередь недоступна.';
    }
  }
}
queueReview.load.addEventListener('click', () => loadQueueReview());
queueReview.next.addEventListener('click', () => { if (queueReviewCursor !== null) loadQueueReview(queueReviewCursor); });
queueReview.source.addEventListener('change', () => {
  queueReviewGeneration++; queueReviewCursor = null; queueReview.next.disabled = true;
  queueReview.table.hidden = true;
  queueReview.rows.replaceChildren(); queueReview.status.textContent = 'Загрузите события выбранной площадки.';
});
const backupPassword = document.querySelector('#пароль-копий-лотов');
const backupSelect = document.querySelector('#список-копий-лотов');
const backupStatus = document.querySelector('#статус-копий-лотов');
const backupButtons = ['обновить-копии-лотов', 'создать-копию-лотов', 'проверить-копию-лотов', 'восстановить-копию-лотов']
  .map(id => document.getElementById(id));
async function listingBackupRequest(action) {
  const identity = backupSelect.value;
  if ((action === 'verify' || action === 'restore') && !identity) {
    backupStatus.textContent = 'Выберите резервную копию.'; return;
  }
  if (action !== 'list' && backupPassword.value.length < 32) {
    backupStatus.textContent = 'Введите парольную фразу длиной не менее 32 символов.'; return;
  }
  const body = {action};
  if (action !== 'list') {
    body.phrase = backupPassword.value;
    backupPassword.value = '';
    if (action !== 'create') body.id = identity;
  }
  backupButtons.forEach(button => { button.disabled = true; });
  backupStatus.textContent = 'Выполняю операцию…';
  try {
    const response = await fetch('/api/system/listing-backups', {method:'POST', cache:'no-store',
      headers:{Authorization:`Bearer ${tokenInput.value.trim()}`, 'Content-Type':'application/json'}, body:JSON.stringify(body)});
    if (!response.ok) throw new Error('unavailable');
    const result = await response.json();
    if (action === 'list') {
      backupSelect.replaceChildren(...(result.entries.length ? result.entries.map(entry => new Option(
        entry.created_at + ' · ' + entry.id.slice(0, 8), entry.id)) : [new Option('Копий пока нет', '')]));
      if ([...backupSelect.options].some(option => option.value === identity)) backupSelect.value = identity;
      backupStatus.textContent = `Копий найдено · ${result.entries.length}.`;
    } else {
      backupStatus.textContent = (result.demo ? 'Демо · ' : '') + (action === 'create' ? 'Копия создана и проверена.'
        : action === 'verify' ? 'Целостность копии подтверждена.' : 'Восстановление проверено · ' + result.destination);
      if (action === 'create') {
        const list = await fetch('/api/system/listing-backups', {method:'POST', cache:'no-store',
          headers:{Authorization:`Bearer ${tokenInput.value.trim()}`, 'Content-Type':'application/json'}, body:JSON.stringify({action:'list'})});
        if (list.ok) {
          const data = await list.json();
          backupSelect.replaceChildren(...data.entries.map(entry => new Option(entry.created_at + ' · ' + entry.id.slice(0, 8), entry.id)));
          backupSelect.value = result.id;
        }
      }
    }
  } catch { backupStatus.textContent = 'Операция не выполнена. Проверьте парольную фразу и доступность хранилища.'; }
  finally { backupButtons.forEach(button => { button.disabled = false; }); }
}
['list', 'create', 'verify', 'restore'].forEach((action, index) =>
  backupButtons[index].addEventListener('click', () => listingBackupRequest(action)));
const message = document.querySelector('#сообщение');
const summary = document.querySelector('#сводка');
const navigation = document.querySelector('nav[aria-label="Основная навигация"]');
const tableScrollHint = document.querySelector('.подсказка-таблиц');
const updateTableScrollHint = () => {
  const activePage = summary.querySelector('.страница[data-page]:not([hidden])');
  const hasOverflowingTable = activePage && Array.from(
    activePage.querySelectorAll('.таблица-прокрутка'),
  ).some((scroller) => scroller.clientWidth > 0 && scroller.scrollWidth > scroller.clientWidth + 1);
  tableScrollHint.hidden = summary.hidden || !hasOverflowingTable;
};
const navigationLinks = Array.from(navigation.querySelectorAll('a[href^="#"]'));
const navigationGroups = Array.from(navigation.querySelectorAll('.группа[data-nav-group]'));
const mobileNavigationGroupSelect = document.querySelector('#выбор-группы-навигации');
const navigationScrollCue = navigation.querySelector('.подсказка-прокрутки-навигации');
const updateTableScrollPosition = (scroller) => {
  const maxScroll = scroller.scrollWidth - scroller.clientWidth;
  const position = maxScroll <= 1 ? 'none'
    : scroller.scrollLeft <= 1 ? 'start'
      : scroller.scrollLeft >= maxScroll - 1 ? 'end' : 'middle';
  if (scroller.dataset.scrollPosition !== position) {
    scroller.dataset.scrollPosition = position;
  }
};
const observedTableScrollers = new WeakSet();
const tableScrollResizeObserver = new ResizeObserver((entries) => {
  entries.forEach(({target}) => updateTableScrollPosition(target));
});
const updateAllTableScrollPositions = () => {
  document.querySelectorAll('.таблица-прокрутка').forEach((scroller) => {
    if (!observedTableScrollers.has(scroller)) {
      tableScrollResizeObserver.observe(scroller);
      observedTableScrollers.add(scroller);
    }
    updateTableScrollPosition(scroller);
  });
};
let tableScrollUpdateScheduled = false;
const scheduleTableScrollPositionUpdate = () => {
  if (tableScrollUpdateScheduled) return;
  tableScrollUpdateScheduled = true;
  window.requestAnimationFrame(() => {
    tableScrollUpdateScheduled = false;
    updateAllTableScrollPositions();
    updateTableScrollHint();
  });
};
document.addEventListener('scroll', (event) => {
  if (event.target instanceof Element) {
    const scroller = event.target.closest('.таблица-прокрутка');
    if (scroller) updateTableScrollPosition(scroller);
  }
}, true);
document.addEventListener('keydown', (event) => {
  const scroller = event.target instanceof Element
    ? event.target.closest('.профили-таблица[tabindex="0"]') : null;
  if (!scroller || event.target !== scroller) return;
  const maxScroll = scroller.scrollWidth - scroller.clientWidth;
  const delta = event.key === 'ArrowRight' ? 160 : event.key === 'ArrowLeft' ? -160 : 0;
  if (!delta || maxScroll <= 1) return;
  const nextScroll = Math.max(0, Math.min(maxScroll, scroller.scrollLeft + delta));
  if (nextScroll === scroller.scrollLeft) return;
  event.preventDefault();
  scroller.scrollLeft = nextScroll;
  updateTableScrollPosition(scroller);
});
window.addEventListener('resize', scheduleTableScrollPositionUpdate);
const tableScrollMutationObserver = new MutationObserver(scheduleTableScrollPositionUpdate);
tableScrollMutationObserver.observe(summary, {
  attributes: true,
  attributeFilter: ['class', 'hidden', 'style'],
  childList: true,
  subtree: true,
  characterData: true,
});
document.addEventListener('toggle', scheduleTableScrollPositionUpdate, true);
updateAllTableScrollPositions();
const updateNavigationScrollCue = () => {
  const isMobile = window.matchMedia('(max-width: 760px)').matches;
  if (!isMobile) {
    const maxScroll = navigation.scrollHeight - navigation.clientHeight;
    const hasHiddenItemsBelow = maxScroll > 1 && navigation.scrollTop < maxScroll - 1;
    navigationScrollCue.textContent = '⌄';
    navigationScrollCue.hidden = !hasHiddenItemsBelow;
    return;
  }
  const visibleItems = Array.from(navigation.querySelectorAll(
    '.группа-переключатель, .группа-ссылки a[href^="#"]',
  )).filter((item) => item.getClientRects().length > 0);
  const lastItem = visibleItems[visibleItems.length - 1];
  const menuBounds = navigation.getBoundingClientRect();
  const hasHiddenItemsToRight = lastItem
    && lastItem.getBoundingClientRect().right > menuBounds.right + 1;
  navigationScrollCue.textContent = '›';
  navigationScrollCue.hidden = !hasHiddenItemsToRight;
};
const revealActiveNavigationLink = () => {
  if (!window.matchMedia('(max-width: 760px)').matches) {
    updateNavigationScrollCue();
    return;
  }
  const activeLink = navigation.querySelector('a[aria-current="page"]');
  if (!activeLink) return;
  updateNavigationScrollCue();
  const menuBounds = navigation.getBoundingClientRect();
  const linkBounds = activeLink.getBoundingClientRect();
  const cueWidth = navigationScrollCue.hidden
    ? 0
    : navigationScrollCue.getBoundingClientRect().width;
  const visibleRight = menuBounds.right - cueWidth;
  let scrollDelta = 0;
  if (linkBounds.left < menuBounds.left) {
    scrollDelta = linkBounds.left - menuBounds.left;
  } else if (linkBounds.right > visibleRight) {
    scrollDelta = linkBounds.right - visibleRight;
  }
  if (scrollDelta) navigation.scrollLeft += Math.sign(scrollDelta) * Math.ceil(Math.abs(scrollDelta));
  updateNavigationScrollCue();
};
navigation.addEventListener('scroll', updateNavigationScrollCue, {passive: true});
window.addEventListener('resize', () => {
  updateNavigationScrollCue();
  window.requestAnimationFrame(revealActiveNavigationLink);
});
const dashboardPages = Array.from(summary.querySelectorAll('.страница[data-page]'));
const themeButton = document.querySelector('#переключить-тему');
const sidebarButton = document.querySelector('#переключить-меню');
const accessDetails = document.querySelector('#форма-доступа');
const refreshButton = document.querySelector('#обновить-снимок');
const snapshotStatus = document.querySelector('#состояние-снимка');
const servicesStatus = document.querySelector('#состояние-сервисов');
const notificationButton = document.querySelector('#кнопка-уведомлений');
const notificationCenter = document.querySelector('#центр-уведомлений');
const notificationList = document.querySelector('#список-уведомлений');
const notificationCount = document.querySelector('#счётчик-уведомлений');
const navigationSearchButton = document.querySelector('#открыть-поиск-разделов');
const navigationSearchDialog = document.querySelector('#диалог-поиска-разделов');
const navigationSearchInput = document.querySelector('#поиск-разделов');
const navigationSearchSummary = document.querySelector('#поиск-разделов-резюме');
const navigationSearchResults = document.querySelector('#результаты-поиска-разделов');
const navigationSearchCloseButton = document.querySelector('#закрыть-поиск-разделов');
const readPreference = (key) => { try { return localStorage.getItem(key); } catch { return null; } };
const writePreference = (key, value) => { try { localStorage.setItem(key, value); } catch { /* Хранилище браузера может быть отключено. */ } };
const setNavigationGroupExpanded = (group, expanded, persist = true) => {
  const toggle = group.querySelector('.группа-переключатель');
  const content = group.querySelector('.группа-ссылки');
  if (!toggle || !content) return;
  toggle.setAttribute('aria-expanded', expanded ? 'true' : 'false');
  toggle.setAttribute(
    'aria-label',
    `${expanded ? 'Свернуть' : 'Развернуть'} группу ${group.dataset.groupLabel}`,
  );
  content.hidden = !expanded;
  if (persist) {
    writePreference(
      `steam-cart-navigation-${group.dataset.navGroup}`,
      expanded ? 'expanded' : 'collapsed',
    );
  }
  updateNavigationScrollCue();
};
for (const group of navigationGroups) {
  group.dataset.mobileSingleton = group.querySelectorAll('.группа-ссылки a[href^="#"]').length === 1
    ? 'true' : 'false';
  const option = document.createElement('option');
  option.value = group.dataset.navGroup;
  option.textContent = group.dataset.groupLabel;
  mobileNavigationGroupSelect.append(option);
  const collapsed = readPreference(`steam-cart-navigation-${group.dataset.navGroup}`) === 'collapsed';
  setNavigationGroupExpanded(group, !collapsed, false);
  group.querySelector('.группа-переключатель')?.addEventListener('click', () => {
    const expanded = group.querySelector('.группа-переключатель')?.getAttribute('aria-expanded') === 'true';
    setNavigationGroupExpanded(group, !expanded);
  });
}
const setMobileNavigationGroup = (selectedGroup) => {
  if (!selectedGroup) return;
  for (const group of navigationGroups) {
    group.dataset.mobileActive = group === selectedGroup ? 'true' : 'false';
  }
  mobileNavigationGroupSelect.value = selectedGroup.dataset.navGroup;
  setNavigationGroupExpanded(selectedGroup, true, false);
  updateNavigationScrollCue();
};
mobileNavigationGroupSelect.addEventListener('change', () => {
  const selectedGroup = navigationGroups.find(
    (group) => group.dataset.navGroup === mobileNavigationGroupSelect.value,
  );
  setMobileNavigationGroup(selectedGroup);
  if (selectedGroup?.dataset.mobileSingleton === 'true') {
    selectedGroup.querySelector('.группа-ссылки a[href^="#"]')?.click();
  }
});
setMobileNavigationGroup(navigationGroups[0]);
const savedTheme = readPreference('steam-cart-theme');
document.documentElement.dataset.theme = savedTheme === 'light' ? 'light' : 'dark';
const setTheme = (theme) => {
  const isLight = theme === 'light';
  document.documentElement.dataset.theme = isLight ? 'light' : 'dark';
  themeButton.setAttribute('aria-label', isLight ? 'Тёмная тема' : 'Светлая тема');
  writePreference('steam-cart-theme', isLight ? 'light' : 'dark');
};
setTheme(document.documentElement.dataset.theme);
const setSidebarCollapsed = (collapsed) => {
  document.body.dataset.sidebar = collapsed ? 'collapsed' : 'expanded';
  sidebarButton.setAttribute('aria-label', collapsed ? 'Развернуть меню' : 'Свернуть меню');
  writePreference('steam-cart-sidebar', collapsed ? 'collapsed' : 'expanded');
};
setSidebarCollapsed(readPreference('steam-cart-sidebar') === 'collapsed');
const steamProfileControls = document.querySelector('#выбор-и-диагностика-steam');
const steamInventoryControlsHome = steamProfileControls.parentElement;
const steamInventoryControlsNext = steamProfileControls.nextElementSibling;
const steamFarmingControlsHome = document.querySelector('#профиль-фарма-asf');
const activateDashboardPage = (pageName, updateLocation = false) => {
  const openedProfile = document.querySelector('#карточка-профиля-steam[open]');
  if (openedProfile && pageName !== 'раздел-steam-аккаунты') openedProfile.close();
  if (pageName !== 'раздел-steam-аккаунты') clearSteamImport();
  const page = dashboardPages.find((candidate) => candidate.dataset.page === pageName) || dashboardPages[0];
  if (!page) return;
  const profileControlsHome = page.dataset.page === 'раздел-steam-фарм'
    ? steamFarmingControlsHome : steamInventoryControlsHome;
  if (steamProfileControls.parentElement !== profileControlsHome) {
    profileControlsHome.insertBefore(steamProfileControls,
      profileControlsHome === steamInventoryControlsHome ? steamInventoryControlsNext : null);
  }
  for (const candidate of dashboardPages) candidate.hidden = candidate !== page;
  updateTableScrollHint();
  updateAllTableScrollPositions();
  const pageHeading = page.querySelector('h2');
  document.querySelector('#заголовок-страницы').textContent = pageHeading?.textContent.trim()
    || 'Обзор магазина';
  const link = navigationLinks.find((candidate) => {
    if (page.dataset.page === 'главная') return candidate.getAttribute('href') === '#сводка';
    return candidate.getAttribute('href') === `#${page.dataset.page}`;
  });
  const activeGroup = link?.closest('.группа[data-nav-group]');
  if (activeGroup) {
    setNavigationGroupExpanded(activeGroup, true);
    setMobileNavigationGroup(activeGroup);
  }
  for (const candidate of navigationLinks) {
    if (candidate === link) candidate.setAttribute('aria-current', 'page');
    else candidate.removeAttribute('aria-current');
  }
  if (link) revealActiveNavigationLink();
  writePreference('steam-cart-page', page.dataset.page);
  if (updateLocation) {
    window.scrollTo(0, 0);
    const target = page.dataset.page === 'главная' ? 'сводка' : page.dataset.page;
    history.replaceState(null, '', `#${target}`);
  }
};
const pageFromLocation = () => {
  const hashTarget = decodeURIComponent(window.location.hash.slice(1));
  if (hashTarget === 'сводка') return 'главная';
  if (hashTarget && document.getElementById(hashTarget)?.closest('.страница')) {
    return document.getElementById(hashTarget).closest('.страница').dataset.page;
  }
  return readPreference('steam-cart-page') || 'главная';
};
navigation.addEventListener('click', (event) => {
  const link = event.target.closest('a[href^="#"]');
  if (!link) return;
  event.preventDefault();
  const pageName = link.getAttribute('href') === '#сводка'
    ? 'главная'
    : document.getElementById(decodeURIComponent(link.hash.slice(1)))?.closest('.страница')?.dataset.page;
  activateDashboardPage(pageName || 'главная', true);
});
document.querySelector('#быстрые-настройки').addEventListener('click', () => {
  activateDashboardPage('раздел-настройки', true);
  document.querySelector('#основное-содержимое').focus({preventScroll: true});
});
document.querySelectorAll('a[data-dashboard-page]').forEach((link) => {
  link.addEventListener('click', (event) => {
    const pageName = link.dataset.dashboardPage;
    if (!dashboardPages.some((page) => page.dataset.page === pageName)) return;
    event.preventDefault();
    activateDashboardPage(pageName, true);
    document.querySelector('#основное-содержимое').focus({preventScroll: true});
  });
});
const normalizedNavigationText = (value) => String(value || '').trim().toLocaleLowerCase('ru-RU');
const renderNavigationSearchResults = () => {
  const query = normalizedNavigationText(navigationSearchInput.value);
  const matchingLinks = navigationLinks.map((link) => {
    const name = link.querySelector('.название-ссылки')?.textContent.trim()
      || link.getAttribute('aria-label') || link.textContent.trim();
    const group = link.closest('.группа[data-nav-group]');
    const groupLabel = group?.dataset.groupLabel || group?.getAttribute('aria-label') || '';
    return {link, name, groupLabel};
  }).filter((entry) => normalizedNavigationText(`${entry.name} ${entry.groupLabel}`).includes(query));
  navigationSearchResults.replaceChildren();
  for (const entry of matchingLinks) {
    const result = document.createElement('button');
    result.type = 'button';
    result.className = 'поиск-результат';
    result.dataset.searchResult = 'true';
    result.setAttribute('aria-label', `${entry.groupLabel} · ${entry.name}`);
    const title = document.createElement('strong');
    title.textContent = entry.name;
    const group = document.createElement('span');
    group.textContent = entry.groupLabel;
    result.append(title, group);
    result.addEventListener('click', () => {
      entry.link.click();
      navigationSearchDialog.close();
    });
    navigationSearchResults.append(result);
  }
  if (!query) navigationSearchSummary.textContent = 'Введите запрос, чтобы найти раздел.';
  else if (!matchingLinks.length) navigationSearchSummary.textContent = 'Разделы не найдены.';
  else navigationSearchSummary.textContent = `Найдено разделов: ${matchingLinks.length}.`;
};
const navigationSearchResultButtons = () => [...navigationSearchResults.querySelectorAll('button[data-search-result]')];
const moveNavigationSearchFocus = (direction) => {
  const results = navigationSearchResultButtons();
  if (!results.length) return;
  const activeIndex = results.indexOf(document.activeElement);
  if (activeIndex === -1) {
    if (direction > 0) results[0].focus();
    return;
  }
  const nextIndex = activeIndex + direction;
  if (nextIndex < 0) navigationSearchInput.focus();
  else if (nextIndex < results.length) results[nextIndex].focus();
};
const openNavigationSearch = () => {
  if (!navigationSearchDialog.open) navigationSearchDialog.showModal();
  navigationSearchInput.value = '';
  renderNavigationSearchResults();
  navigationSearchInput.focus();
};
navigationSearchButton.addEventListener('click', openNavigationSearch);
navigationSearchCloseButton.addEventListener('click', () => navigationSearchDialog.close());
navigationSearchInput.addEventListener('input', renderNavigationSearchResults);
navigationSearchDialog.addEventListener('keydown', (event) => {
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    moveNavigationSearchFocus(event.key === 'ArrowDown' ? 1 : -1);
    return;
  }
  if (event.key === 'Enter' && document.activeElement === navigationSearchInput) {
    const firstResult = navigationSearchResultButtons()[0];
    if (firstResult) {
      event.preventDefault();
      firstResult.click();
    }
  }
});
navigationSearchDialog.addEventListener('click', (event) => {
  if (event.target === navigationSearchDialog) navigationSearchDialog.close();
});
navigationSearchDialog.addEventListener('close', () => {
  navigationSearchInput.value = '';
  renderNavigationSearchResults();
  navigationSearchButton.focus();
});
document.addEventListener('keydown', (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLocaleLowerCase('ru-RU') === 'k') {
    event.preventDefault();
    if (document.querySelector('#карточка-профиля-steam[open]')) return;
    openNavigationSearch();
  }
});
themeButton.addEventListener('click', () => setTheme(document.documentElement.dataset.theme === 'light' ? 'dark' : 'light'));
sidebarButton.addEventListener('click', () => setSidebarCollapsed(document.body.dataset.sidebar !== 'collapsed'));
const setNotificationCenterOpen = (open) => {
  notificationCenter.hidden = !open;
  notificationButton.setAttribute('aria-expanded', open ? 'true' : 'false');
};
notificationButton.addEventListener('click', () => {
  setNotificationCenterOpen(notificationCenter.hidden);
});
document.addEventListener('click', (event) => {
  if (!notificationCenter.hidden && !event.target.closest('.контейнер-уведомлений')) {
    setNotificationCenterOpen(false);
  }
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && !notificationCenter.hidden) {
    setNotificationCenterOpen(false);
    notificationButton.focus();
  }
});
refreshButton.addEventListener('click', () => {
  if (!tokenInput.value.trim()) {
    accessDetails.open = true;
    tokenInput.focus();
    message.textContent = 'Укажите локальный токен доступа, чтобы получить снимок.';
    message.dataset.state = 'warning';
    return;
  }
  form.requestSubmit();
});
window.addEventListener('hashchange', () => activateDashboardPage(pageFromLocation()));
const comparisonButton = document.querySelector('#показать-сравнение');

const gengineForm = document.querySelector('#форма-снимка-gengine');
const gengineFile = document.querySelector('#файл-gengine');
const gengineCurrency = document.querySelector('#валюта-gengine');
const gengineSearch = document.querySelector('#поиск-gengine');
const gengineStatus = document.querySelector('#статус-gengine');
const gengineResult = document.querySelector('#результат-gengine');
const gengineRows = document.querySelector('#строки-gengine');
const genginePrev = document.querySelector('#назад-gengine');
const gengineNext = document.querySelector('#далее-gengine');
const gengineStageArea = document.querySelector('#область-подготовки-gengine');
const gengineStageForm = document.querySelector('#форма-подготовки-gengine');
const gengineStageSave = document.querySelector('#сохранить-gengine');
const gengineStageStatus = document.querySelector('#статус-подготовки-gengine');
const gengineStageFields = {
  product_id:'#id-подготовки-gengine', category:'#категория-подготовки-gengine',
  sale_price:'#цена-подготовки-gengine', delivery_method:'#выдача-подготовки-gengine',
  risk_level:'#риск-подготовки-gengine'
};
let gengineSelected = null, gengineRevision = null, gengineStageRequest = 0;
function resetGengineStage() {
  gengineStageRequest++; gengineSelected = null; gengineRevision = null;
  gengineStageArea.hidden = true; gengineStageSave.disabled = true; gengineStageStatus.textContent = '';
}
function selectGengineOffer(item) {
  resetGengineStage(); gengineSelected = item.key; gengineStageForm.reset();
  document.querySelector('#выбор-gengine').textContent = item.name + ' · ' + item.denomination +
    ' · ' + item.price + ' ' + gengineCurrency.value + ' · предложение ' + item.listing;
  gengineStageArea.hidden = false;
  document.querySelector('#id-подготовки-gengine').focus();
}
function invalidateGengineStage() {
  gengineStageRequest++; gengineRevision = null; gengineStageSave.disabled = true;
  gengineStageStatus.textContent = 'Проверьте сопоставление перед сохранением.';
}
async function sendGengineStage(action) {
  const request = ++gengineStageRequest;
  const file = gengineFile.files[0], selected = gengineSelected, revision = gengineRevision;
  if (!file || file.size > 2 * 1024 * 1024 || !selected || (action === 'save' && !revision)) return;
  const mapping = Object.fromEntries(Object.entries(gengineStageFields).map(([key, selector]) =>
    [key, document.querySelector(selector).value.trim()]));
  mapping.currency = gengineCurrency.value;
  gengineStageSave.disabled = true;
  const locked = action === 'save' ? [...gengineForm.querySelectorAll('input,select,button'),
    ...gengineStageForm.querySelectorAll('input,button'), genginePrev, gengineNext].map(el => [el, el.disabled]) : [];
  for (const [el] of locked) el.disabled = true;
  gengineStageStatus.textContent = action === 'save' ? 'Сохраняю подготовленный товар…' : 'Проверяю сопоставление…';
  try {
    const snapshot = new TextDecoder('utf-8', {fatal:true}).decode(await file.arrayBuffer());
    if (request !== gengineStageRequest) return;
    const body = {action, snapshot, currency:mapping.currency, external_id:selected, mapping};
    if (action === 'save') Object.assign(body, {revision, confirm:true});
    const response = await fetch('/api/suppliers/gengine-staging', {method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json', Authorization:'Bearer ' + tokenInput.value.trim()},
      body:JSON.stringify(body)});
    if (!response.ok) throw new Error();
    const result = await response.json();
    if (request !== gengineStageRequest) return;
    if (action === 'save') {
      gengineRevision = null; gengineStageStatus.textContent = 'Товар сохранён в подготовленный каталог. Рабочий склад не изменён.';
    } else {
      gengineRevision = result.revision; gengineStageSave.disabled = false;
      gengineStageStatus.textContent = 'Проверено · ' + result.product.product_id + ' · себестоимость ' +
        result.product.purchase_price + ' ' + result.product.currency + ' · локальный остаток 0.';
    }
  } catch {
    if (request === gengineStageRequest) {
      gengineRevision = null;
      gengineStageStatus.textContent = 'Подготовка отклонена. Проверьте сопоставление и отсутствие дубликатов, затем повторите проверку.';
    }
  } finally {
    for (const [el, disabled] of locked) el.disabled = disabled;
  }
}
gengineStageForm.addEventListener('input', invalidateGengineStage);
gengineStageForm.addEventListener('submit', event => { event.preventDefault(); sendGengineStage('preview'); });
gengineStageSave.addEventListener('click', () => {
  if (gengineRevision && window.confirm('Сохранить товар в отдельный подготовленный каталог?')) sendGengineStage('save');
});


let gengineRequest = 0, gengineOffset = 0;
function resetGengine() {
  resetGengineStage();
  gengineRequest++; gengineOffset = 0; gengineResult.hidden = true;
  gengineRows.replaceChildren(); genginePrev.disabled = true; gengineNext.disabled = true;
  gengineStatus.textContent = 'Параметры изменены. Проверьте снимок заново.';
}
async function loadGengine(offset) {
  resetGengineStage();
  const request = ++gengineRequest;
  const file = gengineFile.files[0];
  if (!file || file.size > 2 * 1024 * 1024 || !gengineCurrency.value) {
    gengineStatus.textContent = 'Выберите JSON до 2 МиБ и подтвердите валюту.'; return;
  }
  gengineResult.hidden = true; gengineStatus.textContent = 'Проверяю локальный снимок…';
  try {
    const snapshot = new TextDecoder('utf-8', {fatal:true}).decode(await file.arrayBuffer());
    const response = await fetch('/api/suppliers/gengine-preview', {method:'POST', cache:'no-store',
      headers:{'Content-Type':'application/json', Authorization:'Bearer ' + tokenInput.value.trim()},
      body:JSON.stringify({snapshot, currency:gengineCurrency.value, search:gengineSearch.value, offset})});
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (request !== gengineRequest) return;
    gengineOffset = data.offset; gengineRows.replaceChildren();
    for (const item of data.items) {
      const row = document.createElement('tr');
      for (const value of [item.name + ' · ' + item.product, item.denomination, item.listing,
        item.price === null ? 'Неизвестна' : item.price + ' ' + data.currency,
        item.stock === null ? 'Неизвестен' : item.stock, item.activation ? 'Требуется' : 'Не требуется']) {
        const cell = document.createElement('td'); cell.textContent = value; row.append(cell);
      }
      const action = document.createElement('td');
      const prepare = document.createElement('button'); prepare.type = 'button'; prepare.textContent = 'Подготовить';
      prepare.disabled = item.activation || item.price === null;
      if (prepare.disabled) prepare.title = 'Требуется цена и отсутствие обязательной активации.';
      prepare.addEventListener('click', () => selectGengineOffer(item));
      action.append(prepare); row.append(action); gengineRows.append(row);
    }
    genginePrev.disabled = data.offset === 0;
    gengineNext.disabled = data.offset + data.page_size >= data.total;
    gengineResult.hidden = data.total === 0;
    gengineStatus.textContent = 'Предложений в снимке · ' + data.offers + '. Найдено · ' + data.total +
      (data.total ? '. С позиции ' + (data.offset + 1) + ' по ' + Math.min(data.offset + data.page_size, data.total) : '') + '.';
  } catch {
    if (request === gengineRequest) gengineStatus.textContent = 'Проверка отклонена. Проверьте доступ, формат JSON, полноту страниц и валюту.';
  }
}
gengineForm.addEventListener('submit', event => { event.preventDefault(); loadGengine(0); });
for (const input of [gengineFile, gengineCurrency, gengineSearch]) input.addEventListener('input', resetGengine);
genginePrev.addEventListener('click', () => loadGengine(Math.max(0, gengineOffset - 50)));
gengineNext.addEventListener('click', () => loadGengine(gengineOffset + 50));

const comparison = document.querySelector('#сравнение-поставщиков');
const stagingForm = document.querySelector('#форма-импорта-поставщика');
const stagingSource = document.querySelector('#источник-импорта');
const stagingWorkspace = document.querySelector('#область-подготовки-поставщика');
const stagingCatalogWorkspace = document.querySelector('#область-каталога-поставщика');
const stagingItem = document.querySelector('#товар-импорта');
const stagingStatus = document.querySelector('#статус-импорта');
const stagingPreview = document.querySelector('#предпросмотр-импорта');
const stagingSave = document.querySelector('#сохранить-импорт');
const stagingFields = {
  product_id: '#id-импорта', category: '#категория-импорта', sale_price: '#цена-импорта',
  currency: '#валюта-импорта', delivery_method: '#выдача-импорта', risk_level: '#риск-импорта'
};
let stagingItems = [];
let littlefoxSources = new Set();
const littlefoxQuantity = document.querySelector('#количество-littlefox');
function updateLittlefoxFields() {
  const enabled = littlefoxSources.has(stagingSource.value);
  document.querySelector('#метка-количества-littlefox').hidden = !enabled;
  littlefoxQuantity.hidden = !enabled;
  littlefoxQuantity.disabled = !enabled;
  document.querySelector('#пакет-импорта-поставщика').hidden = enabled;
  document.querySelector('#пояснение-пакета-littlefox').hidden = !enabled;
}
let stagingRevision = null;
let stagingRequest = 0;
const balanceButton = document.querySelector('#читать-баланс-поставщика');
const balanceCurrency = document.querySelector('#валюта-баланса-поставщика');
const balanceStatus = document.querySelector('#баланс-поставщика');
let balanceSources = new Set();
let balanceRequest = 0;
const supplierHistoryKind = document.querySelector('#вид-истории-поставщика');
const supplierHistoryLoad = document.querySelector('#читать-историю-поставщика');
const supplierHistoryPrev = document.querySelector('#назад-история-поставщика');
const supplierHistoryNext = document.querySelector('#далее-история-поставщика');
const supplierHistoryStatus = document.querySelector('#статус-истории-поставщика');
const supplierHistoryList = document.querySelector('#записи-истории-поставщика');
let supplierHistoryPage = 0;
let supplierHistoryMore = false;
let supplierHistoryRequest = 0;
function resetSupplierHistory() {
  supplierHistoryRequest++;
  supplierHistoryPage = 0;
  supplierHistoryMore = false;
  supplierHistoryLoad.disabled = !balanceSources.has(stagingSource.value);
  supplierHistoryPrev.disabled = true;
  supplierHistoryNext.disabled = true;
  supplierHistoryList.replaceChildren();
  supplierHistoryStatus.textContent = 'История ещё не запрошена.';
}
async function loadSupplierHistory(page) {
  const request = ++supplierHistoryRequest;
  supplierHistoryLoad.disabled = supplierHistoryPrev.disabled = supplierHistoryNext.disabled = true;
  supplierHistoryStatus.textContent = 'Загружаю историю…';
  try {
    const data = await stagingApi({action: 'supplier_history', source: stagingSource.value,
      kind: supplierHistoryKind.value, page, currency: balanceCurrency.value});
    if (request !== supplierHistoryRequest) return;
    const names = {processing: 'Обрабатывается', recovering: 'Уточняется', delivered: 'Выдан',
      failed: 'Ошибка', refunded: 'Возвращён', unknown: 'Неизвестен',
      purchase: 'Покупка', purchase_hold: 'Резерв', purchase_refund: 'Возврат', other: 'Другая операция'};
    const money = n => formatPricingMinorAmount(n, data.currency);
    supplierHistoryList.replaceChildren(...data.items.map(item => {
      const row = document.createElement('li');
      const date = new Date(item.created_at).toLocaleString('ru-RU');
      row.textContent = data.kind === 'orders'
        ? item.id + ' · товар ' + item.product_id + ' · ' + (names[item.status] || names.unknown)
          + ' · ' + item.quantity + ' шт. · сумма ' + money(item.total_minor)
          + ' · списано ' + money(item.charged_minor) + ' · резерв ' + money(item.held_minor)
          + ' · возврат ' + money(item.refunded_minor) + ' · ' + date
        : 'Операция ' + item.id + ' · ' + (names[item.type] || names.other) + ' · ' + money(item.amount_minor)
          + (item.order_id ? ' · заказ ' + item.order_id : '') + ' · ' + date;
      return row;
    }));
    supplierHistoryPage = data.page;
    supplierHistoryMore = data.has_more;
    supplierHistoryStatus.textContent = 'Страница ' + data.page + ' · записей ' + data.items.length;
  } catch (error) {
    if (request === supplierHistoryRequest) supplierHistoryStatus.textContent = error.message || 'История недоступна.';
  } finally {
    if (request === supplierHistoryRequest) {
      supplierHistoryLoad.disabled = !balanceSources.has(stagingSource.value);
      supplierHistoryPrev.disabled = supplierHistoryPage <= 1;
      supplierHistoryNext.disabled = !supplierHistoryMore || supplierHistoryPage >= 1000;
    }
  }
}
supplierHistoryKind.addEventListener('change', resetSupplierHistory);
supplierHistoryLoad.addEventListener('click', () => loadSupplierHistory(1));
supplierHistoryPrev.addEventListener('click', () => loadSupplierHistory(supplierHistoryPage - 1));
supplierHistoryNext.addEventListener('click', () => loadSupplierHistory(supplierHistoryPage + 1));
function resetBalance() {
  balanceRequest++;
  balanceButton.disabled = !balanceSources.has(stagingSource.value);
  balanceStatus.textContent = balanceButton.disabled ? 'Баланс для этого поставщика не подключён.' : 'Баланс ещё не запрошен.';
}
balanceCurrency.addEventListener('change', () => { resetBalance(); resetSupplierHistory(); });
balanceButton.addEventListener('click', async () => {
  const request = ++balanceRequest;
  balanceButton.disabled = true;
  balanceStatus.textContent = 'Запрашиваю баланс…';
  try {
    const data = await stagingApi({action: 'balance', source: stagingSource.value, currency: balanceCurrency.value});
    if (request !== balanceRequest) return;
    const money = n => formatPricingMinorAmount(n, data.currency);
    balanceStatus.textContent = 'Доступно · ' + money(data.available_minor) + ' · В резерве · ' + money(data.held_minor)
      + ' · Лимит запросов в минуту · ' + (data.requests_per_minute ?? 'не указан');
  } catch (error) {
    if (request === balanceRequest) balanceStatus.textContent = error.message || 'Баланс недоступен.';
  } finally {
    if (request === balanceRequest) balanceButton.disabled = !balanceSources.has(stagingSource.value);
  }
});
const batchForm = document.querySelector('#форма-пакета-импорта');
const batchSelect = document.querySelector('#товары-пакета-импорта');
const batchRows = document.querySelector('#строки-пакета-импорта');
const batchSave = document.querySelector('#сохранить-пакет-импорта');
const batchStatus = document.querySelector('#статус-пакета-импорта');
const batchPreview = document.querySelector('#предпросмотр-пакета-импорта');
let batchRevision = null;
let batchRequest = 0;
const batchFields = [
  ['product_id', 'Локальный ID'], ['category', 'Категория'], ['sale_price', 'Цена продажи'],
  ['delivery_method', 'Способ выдачи'], ['risk_level', 'Уровень риска']
];
function resetBatchPreview() {
  batchRequest++;
  batchRevision = null;
  batchSave.disabled = true;
  batchPreview.textContent = '';
}
function resetBatchCatalog() {
  resetBatchPreview();
  batchSelect.replaceChildren(...stagingItems.map(i => new Option(i.name + ' · ' + formatPricingAmount(i.price, i.currency), i.id)));
  batchRows.replaceChildren();
  batchStatus.textContent = 'Выберите товары для пакета.';
}
batchSelect.addEventListener('change', () => {
  resetBatchPreview();
  const selected = [...batchSelect.selectedOptions].map(option => option.value);
  if (selected.length > 100) {
    batchStatus.textContent = 'Выберите не более 100 товаров.';
    batchSave.disabled = true;
    return;
  }
  for (const row of [...batchRows.children]) if (!selected.includes(row.dataset.externalId)) row.remove();
  const existing = new Set([...batchRows.children].map(row => row.dataset.externalId));
  for (const id of selected) {
    if (existing.has(id)) continue;
    const item = stagingItems.find(i => i.id === id);
    if (!item) continue;
    const row = document.createElement('section');
    row.className = 'строка-пакета-импорта';
    row.dataset.externalId = id;
    const title = document.createElement('h4');
    title.textContent = item.name + ' · ' + item.price + ' ' + item.currency;
    row.append(title);
    for (const [key, title] of batchFields) {
      const label = document.createElement('label');
      label.textContent = title;
      const input = document.createElement('input');
      input.required = true;
      input.maxLength = key === 'product_id' || key === 'category' ? 128 : 80;
      input.dataset.field = key;
      label.append(input);
      row.append(label);
    }
    batchRows.append(row);
  }
  batchStatus.textContent = 'Выбрано товаров · ' + selected.length;
});
function batchEntries() {
  const selected = [...batchSelect.selectedOptions].map(option => option.value);
  if (selected.length > 100) return [];
  return [...batchRows.children].filter(row => selected.includes(row.dataset.externalId)).map(row => {
    const mapping = Object.fromEntries([...row.querySelectorAll('input')].map(input => [input.dataset.field, input.value.trim()]));
    mapping.currency = stagingItems.find(i => i.id === row.dataset.externalId)?.currency || '';
    return {external_id: row.dataset.externalId, mapping};
  });
}
batchForm.addEventListener('input', resetBatchPreview);
batchForm.addEventListener('submit', async event => {
  event.preventDefault();
  resetBatchPreview();
  const entries = batchEntries();
  if (!stagingSource.value || !entries.length) { batchStatus.textContent = 'Выберите от 1 до 100 товаров.'; return; }
  const request = batchRequest;
  batchStatus.textContent = 'Проверяю пакет…';
  try {
    const result = await stagingApi({action: 'preview_batch', source: stagingSource.value, entries});
    if (request !== batchRequest) return;
    batchRevision = result.revision;
    batchPreview.textContent = result.items.map(item => {
      const p = item.product;
      return p.product_id + ' · ' + p.name + ' · ' + formatPricingAmount(p.sale_price, p.currency) + ' · локальный остаток 0';
    }).join(String.fromCharCode(10));
    batchSave.disabled = false;
    batchStatus.textContent = 'Пакет проверен · товаров ' + result.items.length;
  } catch (error) { batchStatus.textContent = error.message || 'Проверка пакета не удалась.'; }
});
batchSave.addEventListener('click', async () => {
  if (!batchRevision) return;
  const data = {action: 'save_batch', source: stagingSource.value, entries: batchEntries(), revision: batchRevision};
  resetBatchPreview();
  batchStatus.textContent = 'Сохраняю пакет…';
  try {
    const result = await stagingApi(data);
    const status = await stagingApi({action: 'status'});
    renderStagedProducts(status.records);
    batchStatus.textContent = 'Пакет сохранён · товаров ' + result.items.length;
  } catch (error) { batchStatus.textContent = error.message || 'Не удалось подтвердить сохранение. Обновите список.'; }
});
function resetStagingPreview() {
  stagingRequest++;
  stagingRevision = null;
  stagingSave.disabled = true;
  stagingPreview.textContent = '';
}
async function stagingApi(data) {
  const response = await fetch('/api/suppliers/staging', {
    method: 'POST', headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + tokenInput.value.trim()},
    body: JSON.stringify(data), cache: 'no-store'
  });
  if (!response.ok) {
    const message = response.status === 401 ? 'Требуется действующий токен.' : await response.text();
    throw new Error(message);
  }
  return response.json();
}
function stagingMapping() {
  return Object.fromEntries(Object.entries(stagingFields).map(([key, selector]) =>
    [key, document.querySelector(selector).value.trim()]));
}
function setSupplierImportCurrency(currency) {
  document.querySelector('#валюта-импорта').value = currency || '';
  document.querySelector('#отображаемая-валюта-импорта').value = formatPricingCurrencyLabel(currency);
}
function renderSupplierMetadata() {
  const item = stagingItems.find(i => i.id === stagingItem.value);
  const category = item?.category_name || item?.category_id;
  document.querySelector('#категория-источника-импорта').textContent = category
    ? 'Категория · ' + (item.category_name || 'без названия') + (item.category_id ? ' · ID ' + item.category_id : '')
    : 'Категория не указана.';
  document.querySelector('#описание-источника-импорта').textContent = item?.description || 'Описание не указано.';
}
let stagingMutationPending = false;
function renderSupplierListingBatch(records) {
  const box = document.querySelector('#пакет-черновиков-поставщика');
  box.replaceChildren();
  const active = records.filter(record => !record.archived);
  box.hidden = !active.length;
  if (!active.length) return;
  const details = document.createElement('details');
  const summary = document.createElement('summary');
  summary.textContent = 'Пакетная подготовка черновиков лотов';
  const form = document.createElement('form');
  const selection = document.createElement('select');
  selection.multiple = true;
  selection.required = true;
  selection.size = Math.min(8, Math.max(2, active.length));
  for (const record of active) {
    const p = record.product;
    selection.add(new Option(p.product_id + ' · ' + p.name, p.product_id));
  }
  function labeled(name, field) {
    const label = document.createElement('label');
    label.append(document.createTextNode(name + ' '), field);
    form.append(label);
  }
  labeled('Товары (до 50)', selection);
  const platform = document.createElement('select');
  for (const [value, name] of [['both', 'FunPay и Playerok'], ['FunPay', 'FunPay'], ['Playerok', 'Playerok']])
    platform.add(new Option(name, value));
  labeled('Площадки', platform);
  const units = document.createElement('input'), lots = document.createElement('input');
  for (const input of [units, lots]) {
    input.type = 'number'; input.min = '1'; input.max = '100000'; input.value = '1'; input.required = true;
  }
  labeled('Единиц в лоте', units);
  labeled('Количество лотов', lots);
  const language = document.createElement('select');
  language.add(new Option('Русский', 'ru'));
  language.add(new Option('Английский', 'en'));
  labeled('Язык', language);
  const preview = document.createElement('button');
  preview.type = 'submit'; preview.textContent = 'Проверить черновики';
  const save = document.createElement('button');
  save.type = 'button'; save.textContent = 'Сохранить пакет черновиков'; save.disabled = true;
  const output = document.createElement('pre');
  output.setAttribute('role', 'status');
  let pending = null, generation = 0;
  form.addEventListener('input', () => {
    generation++; pending = null; save.disabled = true; output.textContent = 'Повторите предпросмотр.';
  });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const ids = [...selection.selectedOptions].map(option => option.value);
    pending = null; save.disabled = true;
    if (!ids.length || ids.length > 50) { output.textContent = 'Выберите от 1 до 50 товаров.'; return; }
    const entries = ids.map(id => ({product_id: id, revision: active.find(r => r.product.product_id === id).revision}));
    const options = {platforms: platform.value === 'both' ? ['FunPay', 'Playerok'] : [platform.value],
      units_per_lot: Number(units.value), lots: Number(lots.value), language: language.value};
    const request = ++generation;
    preview.disabled = true; output.textContent = 'Проверяю пакет…';
    try {
      const result = await stagingApi({action:'listing_batch_preview', entries, options});
      if (request !== generation || !box.isConnected) return;
      pending = {entries, options, revision:result.revision};
      save.disabled = false;
      output.textContent = result.snapshots.flatMap(s => s.rows.map(r =>
        [s.product_id, r.platform, r.title, formatPricingAmount(r.price, r.currency), r.issues.join(' ')].join(' · ')
      )).join(String.fromCharCode(10)) + String.fromCharCode(10) + 'Публикация недоступна.';
    } catch (error) { if (request === generation) output.textContent = error.message || 'Проверка недоступна.'; }
    finally { preview.disabled = false; }
  });
  save.addEventListener('click', async () => {
    if (!pending) return;
    const plan = pending;
    save.disabled = true;
    try {
      const result = await stagingApi({action:'listing_batch_save', entries:plan.entries, options:plan.options, plan_revision:plan.revision});
      if (pending === plan) {
        const created = result.entries.filter(entry => entry.created).length;
        output.textContent = 'Пакет сохранён. Новых записей · ' + created + ', ранее сохранённых · ' + (result.entries.length - created) + '.';
      }
    } catch (error) { if (pending === plan) output.textContent = error.message || 'Сохранение недоступно.'; }
    finally { if (pending === plan) save.disabled = false; }
  });
  form.append(preview, save, output);
  details.append(summary, form);
  box.append(details);
}

function renderStagedProducts(records) {
  renderSupplierListingBatch(records);
  const list = document.querySelector('#подготовленные-товары');
  const operations = {create: 'Создан', initial: 'Начальный снимок', edit: 'Изменён', archive: 'В архиве', restore: 'Восстановлен'};
  list.replaceChildren(...records.map(record => {
    const p = record.product;
    const row = document.createElement('li');
    row.className = 'подготовленный-товар';
    const title = document.createElement('strong');
    title.textContent = p.product_id + ' · ' + p.name + ' · ' + formatPricingAmount(p.sale_price, p.currency)
      + (record.archived ? ' · Архив' : '');
    row.append(title);
    const actions = document.createElement('div');
    actions.className = 'действия-подготовленного';
    const history = document.createElement('pre');
    history.className = 'история-подготовленного';
    async function change(operation, changes = null) {
      if (stagingMutationPending) return;
      stagingMutationPending = true;
      const buttons = [...list.querySelectorAll('button')].map(button => [button, button.disabled]);
      for (const [button] of buttons) button.disabled = true;
      list.setAttribute('aria-busy', 'true');
      try {
        await stagingApi({action: 'change', product_id: p.product_id, operation, changes, revision: record.revision});
        const status = await stagingApi({action: 'status'});
        renderStagedProducts(status.records);
        stagingStatus.textContent = 'Подготовленный товар обновлён.';
      } catch (error) { stagingStatus.textContent = error.message || 'Обновление не удалось. Загрузите список заново.'; }
      finally {
        for (const [button, disabled] of buttons) if (button.isConnected) button.disabled = disabled;
        list.removeAttribute('aria-busy');
        stagingMutationPending = false;
      }
    }
    const archive = document.createElement('button');
    archive.type = 'button';
    archive.textContent = record.archived ? 'Восстановить' : 'В архив';
    archive.addEventListener('click', () => change(record.archived ? 'restore' : 'archive'));
    const historyButton = document.createElement('button');
    historyButton.type = 'button';
    historyButton.textContent = 'История';
    historyButton.addEventListener('click', async () => {
      try {
        const data = await stagingApi({action: 'history', product_id: p.product_id});
        history.textContent = data.history.map(h => (operations[h.operation] || h.operation) + ' · '
          + (h.at || 'время неизвестно') + ' · ' + formatPricingAmount(h.product.sale_price, h.product.currency)
          + ' · ' + h.product.category).join(String.fromCharCode(10));
      } catch (error) { history.textContent = error.message || 'История недоступна.'; }
    });
    actions.append(archive, historyButton);
    row.append(actions);
    if (!record.archived) {
      const details = document.createElement('details');
      const summary = document.createElement('summary');
      summary.textContent = 'Предпросмотр лотов поставщика';
      const platform = document.createElement('select');
      platform.setAttribute('aria-label', 'Площадка предпросмотра');
      for (const [label, value] of [['Обе площадки', 'both'], ['FunPay', 'FunPay'], ['Playerok', 'Playerok']])
        platform.add(new Option(label, value));
      const units = document.createElement('input'), lots = document.createElement('input');
      for (const [field, label] of [[units, 'Единиц на лот'], [lots, 'Количество лотов']]) {
        field.type = 'number'; field.min = '1'; field.max = '100000'; field.value = '1';
        field.setAttribute('aria-label', label);
      }
      const language = document.createElement('select');
      language.setAttribute('aria-label', 'Язык текста');
      language.add(new Option('Русский', 'ru')); language.add(new Option('Английский', 'en'));
      const priceFields = {};
      const priceGroup = document.createElement('div');
      for (const name of ['FunPay', 'Playerok']) {
        const label = document.createElement('label');
        label.textContent = 'Цена черновика ' + name + ' (' + formatPricingCurrencySymbol(p.currency) + ', необязательно)';
        const field = document.createElement('input');
        field.inputMode = 'decimal'; field.maxLength = 24; field.placeholder = p.sale_price;
        priceFields[name] = field; label.append(field); priceGroup.append(label);
      }
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = 'Проверить тексты лотов';
      const output = document.createElement('pre');
      output.setAttribute('role', 'status');
      const save = document.createElement('button');
      save.type = 'button'; save.textContent = 'Сохранить предварительные лоты'; save.disabled = true;
      const historyButton = document.createElement('button');
      historyButton.type = 'button'; historyButton.textContent = 'История предварительных лотов';
      const history = document.createElement('pre');
      let pending = null;
      for (const field of [platform, units, lots, language, ...Object.values(priceFields)])
        field.addEventListener('input', () => { pending = null; save.disabled = true; output.textContent = 'Повторите предпросмотр.'; });
      button.addEventListener('click', async () => {
        if (!units.reportValidity() || !lots.reportValidity()) return;
        button.disabled = true;
        pending = null; save.disabled = true;
        const selected = platform.value, count = units.value, quantity = lots.value, lang = language.value;
        const rawPrices = Object.fromEntries(Object.entries(priceFields).map(([name, field]) => [name, field.value.trim()]));
        if (selected !== 'both' && Object.entries(rawPrices).some(([name, value]) => name !== selected && value)) {
          button.disabled = false; output.textContent = 'Очистите цену невыбранной площадки.'; return;
        }
        const prices = Object.fromEntries(Object.entries(rawPrices).filter(([, value]) => value).map(([name, value]) => [name, value.replace(',', '.')]));
        const unchanged = () => selected === platform.value && count === units.value && quantity === lots.value && lang === language.value
          && Object.entries(priceFields).every(([name, field]) => field.value.trim() === rawPrices[name]);
        output.textContent = 'Проверяю локальные шаблоны…';
        try {
          const data = await stagingApi({action:'listing_preview', product_id:p.product_id, revision:record.revision,
            options:{platforms:selected === 'both' ? ['FunPay', 'Playerok'] : [selected],
              units_per_lot:Number(count), lots:Number(quantity), language:lang, ...(Object.keys(prices).length ? {prices} : {})}});
          if (!unchanged()) return;
          pending = {revision:data.revision, options:data.options};
          save.disabled = false;
          output.textContent = data.rows.map(r => [r.platform + ' · ' + r.category, r.title, r.description,
            formatPricingAmount(r.price, r.currency), r.issues.join(' ')].join(String.fromCharCode(10))).join(String.fromCharCode(10, 10))
            + String.fromCharCode(10) + data.notice;
        } catch (error) { if (unchanged()) output.textContent = error.message || 'Предпросмотр недоступен.'; }
        finally { button.disabled = false; }
      });
      save.addEventListener('click', async () => {
        if (!pending) return;
        const plan = pending;
        save.disabled = true;
        try {
          const result = await stagingApi({action:'listing_save', product_id:p.product_id, revision:record.revision,
            options:plan.options, plan_revision:plan.revision});
          if (pending === plan) output.textContent = `Предварительные лоты сохранены · запись №${result.id}. Публикация недоступна.`;
        } catch (error) { if (pending === plan) output.textContent = error.message || 'Сохранение недоступно.'; }
        finally { if (pending === plan) save.disabled = false; }
      });
      historyButton.addEventListener('click', async () => {
        try {
          const result = await stagingApi({action:'listing_history', product_id:p.product_id});
          history.textContent = result.entries.length ? result.entries.map(entry => `№${entry.id} · ${entry.created_at}`
            + String.fromCharCode(10) + entry.snapshot.rows.map(r => [r.platform, r.title, r.description,
              formatPricingAmount(r.price, r.currency)].join(' · ')).join(String.fromCharCode(10))).join(String.fromCharCode(10, 10))
            : 'Предварительных лотов пока нет.';
        } catch (error) { history.textContent = error.message || 'История недоступна.'; }
      });
      details.append(summary, platform, units, lots, language, priceGroup, button, save, output, historyButton, history);
      row.append(details);
    }
    if (record.supplier_metadata?.category_name || record.supplier_metadata?.category_id || record.supplier_metadata?.description) {
      const sourceDetails = document.createElement('details');
      const sourceTitle = document.createElement('summary');
      sourceTitle.textContent = 'Сведения поставщика при импорте';
      const sourceText = document.createElement('pre');
      sourceText.className = 'история-подготовленного';
      const meta = record.supplier_metadata;
      sourceText.textContent = ['Категория · ' + (meta.category_name || 'не указана') +
        (meta.category_id ? ' · ID ' + meta.category_id : ''), meta.description || 'Описание не указано.'].join(String.fromCharCode(10));
      sourceDetails.append(sourceTitle, sourceText);
      row.append(sourceDetails);
    }
    if (!record.archived) {
      const details = document.createElement('details');
      const summary = document.createElement('summary');
      summary.textContent = 'Изменить подготовленный товар';
      const form = document.createElement('form');
      form.className = 'форма-правки-товара';
      for (const [key, name] of [['category', 'Категория'], ['sale_price', 'Цена продажи'],
        ['delivery_method', 'Способ выдачи'], ['risk_level', 'Уровень риска']]) {
        const label = document.createElement('label');
        label.textContent = name;
        const input = document.createElement('input');
        input.required = true;
        input.value = p[key];
        input.dataset.field = key;
        label.append(input);
        form.append(label);
      }
      const save = document.createElement('button');
      save.type = 'submit';
      save.textContent = 'Сохранить изменения';
      form.append(save);
      form.addEventListener('submit', event => {
        event.preventDefault();
        const changes = Object.fromEntries([...form.querySelectorAll('input')].map(i => [i.dataset.field, i.value.trim()]));
        change('edit', changes);
      });
      details.append(summary, form);
      row.append(details);
    }
    row.append(history);
    return row;
  }));
}
document.querySelector('#загрузить-поставщиков').addEventListener('click', async () => {
  stagingWorkspace.hidden = true;
  stagingCatalogWorkspace.hidden = true;
  resetStagingPreview();
  const request = stagingRequest;
  stagingStatus.textContent = 'Загружаю настройки…';
  try {
    const data = await stagingApi({action: 'status'});
    if (request !== stagingRequest) return;
    stagingSource.replaceChildren(...data.sources.map(s => new Option(s, s)));
    balanceSources = new Set(data.balance_sources);
    littlefoxSources = new Set(data.littlefox_sources || []);
    updateLittlefoxFields();
    resetBalance();
    resetSupplierHistory();
    stagingItems = [];
    stagingItem.replaceChildren();
    resetBatchCatalog();
    renderSupplierMetadata();
    setSupplierImportCurrency('');
    renderStagedProducts(data.records);
    stagingWorkspace.hidden = data.sources.length === 0 && data.records.length === 0;
    stagingStatus.textContent = data.sources.length
      ? 'Выберите поставщика и прочитайте каталог.'
      : data.records.length
        ? 'Поставщики не настроены; показаны ранее подготовленные товары.'
        : 'Поставщики не настроены в окружении приложения.';
  } catch (error) { stagingStatus.textContent = error.message || 'Не удалось загрузить каталог.'; }
});
stagingSource.addEventListener('change', () => {
  stagingCatalogWorkspace.hidden = true;
  updateLittlefoxFields();
  resetBalance();
  resetSupplierHistory();
  resetStagingPreview();
  stagingItems = [];
  stagingItem.replaceChildren();
  resetBatchCatalog();
  renderSupplierMetadata();
  setSupplierImportCurrency('');
  stagingStatus.textContent = 'Прочитайте каталог выбранного поставщика.';
});
document.querySelector('#читать-каталог-поставщика').addEventListener('click', async () => {
  stagingCatalogWorkspace.hidden = true;
  resetStagingPreview();
  stagingItems = [];
  stagingItem.replaceChildren();
  resetBatchCatalog();
  renderSupplierMetadata();
  const request = stagingRequest;
  if (!stagingSource.value) { stagingStatus.textContent = 'Сначала загрузите настройки поставщиков.'; return; }
  stagingStatus.textContent = 'Читаю каталог поставщика…';
  try {
    const data = await stagingApi({action: 'catalog', source: stagingSource.value});
    if (request !== stagingRequest) return;
    stagingItems = data.items;
    resetBatchCatalog();
    stagingItem.replaceChildren(...stagingItems.map(i => new Option(i.name + ' · ' + formatPricingAmount(i.price, i.currency), i.id)));
    renderSupplierMetadata();
    setSupplierImportCurrency(stagingItems[0]?.currency || '');
    stagingCatalogWorkspace.hidden = stagingItems.length === 0;
    stagingStatus.textContent = stagingItems.length
      ? 'Получено товаров · ' + stagingItems.length
      : 'Каталог поставщика пуст.';
  } catch (error) { stagingStatus.textContent = error.message || 'Не удалось прочитать каталог.'; }
});
stagingItem.addEventListener('change', () => {
  resetStagingPreview();
  setSupplierImportCurrency(stagingItems.find(i => i.id === stagingItem.value)?.currency || '');
  renderSupplierMetadata();
});
stagingForm.addEventListener('input', resetStagingPreview);
stagingForm.addEventListener('submit', async event => {
  event.preventDefault();
  resetStagingPreview();
  const request = stagingRequest;
  if (!stagingSource.value || !stagingItem.value) { stagingStatus.textContent = 'Выберите товар поставщика.'; return; }
  stagingStatus.textContent = 'Проверяю сопоставление…';
  try {
    const isLittlefox = littlefoxSources.has(stagingSource.value);
    const data = await stagingApi({action: isLittlefox ? 'littlefox_preview' : 'preview', source: stagingSource.value,
      external_id: stagingItem.value, mapping: stagingMapping(),
      ...(isLittlefox ? {quantity: Number(littlefoxQuantity.value)} : {})});
    if (request !== stagingRequest) return;
    stagingRevision = data.revision;
    const p = data.product;
    stagingPreview.textContent = [
      'Товар · ' + p.name, 'Локальный ID · ' + p.product_id, 'Категория · ' + p.category,
      'Источник · ' + p.source + ' / ' + p.source_product_id,
      (data.quote ? 'Базовая себестоимость · ' : 'Себестоимость · ') + formatPricingAmount(p.purchase_price, p.currency),
      'Цена продажи · ' + formatPricingAmount(p.sale_price, p.currency),
      'Остаток у поставщика · ' + (data.supplier_available ?? 'не указан'),
      ...(data.quote ? [
        'Количество для расчёта · ' + data.quote.quantity,
        'Цена за единицу · ' + formatPricingMinorAmount(data.quote.unit_price_kopeks, data.quote.currency),
        'Итого у поставщика · ' + formatPricingMinorAmount(data.quote.total_kopeks, data.quote.currency),
        'Доступность · ' + ({available:'подтверждена снимком', insufficient:'недостаточно', unknown:'не подтверждена'}[data.quote.availability] || 'неизвестна'),
        data.quote.tier_minimum ? 'Оптовый порог · от ' + data.quote.tier_minimum : 'Применена базовая цена'
      ] : []),
      'Локальный остаток · ' + p.quantity, 'Выдача · ' + p.delivery_method, 'Риск · ' + p.risk_level
    ].join(String.fromCharCode(10));
    stagingSave.disabled = false;
    stagingStatus.textContent = 'Проверьте данные перед сохранением.';
  } catch (error) { stagingStatus.textContent = error.message || 'Проверка не удалась.'; }
});
stagingSave.addEventListener('click', async () => {
  if (!stagingRevision) return;
  const isLittlefox = littlefoxSources.has(stagingSource.value);
  const data = {action: isLittlefox ? 'littlefox_save' : 'save', source: stagingSource.value, external_id: stagingItem.value,
    mapping: stagingMapping(), revision: stagingRevision,
    ...(isLittlefox ? {quantity: Number(littlefoxQuantity.value), confirm: true} : {})};
  resetStagingPreview();
  stagingStatus.textContent = 'Сохраняю подготовленный товар…';
  try {
    await stagingApi(data);
    const status = await stagingApi({action: 'status'});
    renderStagedProducts(status.records);
    stagingStatus.textContent = 'Товар сохранён в подготовленный каталог.';
  } catch (error) { stagingStatus.textContent = error.message || 'Не удалось подтвердить сохранение. Обновите список.'; }
});
document.querySelector('#экспорт-импорта').addEventListener('click', async () => {
  try {
    const data = await stagingApi({action: 'export'});
    stagingStatus.textContent = 'Снимок сохранён · ' + data.path + ' · товаров ' + data.count
      + (data.metadata_path ? ' · сведения ' + data.metadata_path : '');
  } catch (error) { stagingStatus.textContent = error.message || 'Не удалось создать снимок.'; }
});
function renderSupplierComparison(value) {
  comparison.replaceChildren();
  const lines = typeof value === 'string' ? value.split(/\\r?\\n/) : [];
  const firstLine = lines[0]?.trim() || '';
  const hasTitle = firstLine.startsWith('📦 Сравнение поставщиков')
    || firstLine.startsWith('Сравнение поставщиков');
  const heading = document.createElement('h3');
  heading.className = 'сравнение-заголовок';
  heading.textContent = hasTitle ? lines.shift().trim() : 'Сравнение поставщиков';
  comparison.append(heading);

  let candidates = null;
  let lastCandidate = null;
  let hasContent = false;
  const contentLines = hasTitle ? lines : [...lines];
  for (const rawLine of contentLines) {
    const line = rawLine.trim();
    if (!line) continue;
    if (line.startsWith('• ')) {
      if (!candidates) {
        candidates = document.createElement('ul');
        candidates.className = 'сравнение-кандидаты';
        candidates.setAttribute('aria-label', 'Кандидаты поставщиков');
        comparison.append(candidates);
      }
      const item = document.createElement('li');
      item.className = 'кандидат-поставщика';
      item.textContent = line.slice(2);
      candidates.append(item);
      lastCandidate = item;
      hasContent = true;
      continue;
    }
    const paragraph = document.createElement('p');
    if (line.startsWith('ℹ️')) {
      paragraph.className = 'сравнение-предупреждение';
      paragraph.textContent = line;
      comparison.append(paragraph);
      candidates = null;
      lastCandidate = null;
    } else if (lastCandidate) {
      lastCandidate.textContent += ` ${line}`;
    } else {
      paragraph.className = 'сравнение-сводка';
      paragraph.textContent = line;
      comparison.append(paragraph);
    }
    hasContent = true;
  }

  if (!hasContent) {
    const empty = document.createElement('p');
    empty.className = 'сравнение-сводка';
    empty.textContent = 'Нет данных для отображения.';
    comparison.append(empty);
  }
}
const logsButton = document.querySelector('#обновить-журналы');
const logsStatus = document.querySelector('#статус-журналов');
const logsList = document.querySelector('#список-журналов');
const settingsStatus = document.querySelector('#статус-настроек');
const settingsList = document.querySelector('#настройки-режима');
const automationDeliveryStatus = document.querySelector('#статус-автовыдачи');
const automationPricingStatus = document.querySelector('#статус-изменения-цен-и-лотов');
const automationQueueStatus = document.querySelector('#очередь-автоматизации');
const automationSettingsStatus = document.querySelector('#пояснение-состояния-автоматизации');
const ordersButton = document.querySelector('#показать-заказы');
const ordersStatus = document.querySelector('#статус-заказов');
const ordersBody = document.querySelector('#строки-заказов');
const orderSearch = document.querySelector('#поиск-заказов');
const orderPrevious = document.querySelector('#предыдущая-страница-заказов');
const orderNext = document.querySelector('#следующая-страница-заказов');
const orderPageLabel = document.querySelector('#страница-заказов');
const catalogButton = document.querySelector('#показать-каталог');
const catalogStatus = document.querySelector('#статус-каталога');
const catalogBody = document.querySelector('#строки-каталога');
const catalogSearch = document.querySelector('#поиск-каталога');
const catalogPrevious = document.querySelector('#предыдущая-страница-каталога');
const catalogNext = document.querySelector('#следующая-страница-каталога');
const catalogPageLabel = document.querySelector('#страница-каталога');
const faqPreviewForm = document.querySelector('#faq-preview-form');
const faqPreviewProduct = document.querySelector('#faq-preview-product');
const faqPreviewQuestion = document.querySelector('#faq-preview-question');
const faqPreviewSubmit = document.querySelector('#faq-preview-submit');
const faqStage = Object.fromEntries(['load','fields','list','id','product','ru-q','ru-a','en-q','en-a',
  'approved','save','delete','rebase','comparison','conflict-details','export','json','status'].map(key => [key, document.querySelector('#faq-stage-' + key)]));
let faqStageDocument = null;
let faqStageRevision = null;
let faqActiveRevision = null;
let faqComparison = null;
let faqStageBusy = false;
function fillFaqStage(id) {
  const entry = faqStageDocument?.entries.find(item => item.id === id);
  faqStage.id.value = entry?.id || '';
  faqStage.product.value = entry?.product_id || faqPreviewProduct.value || '';
  for (const language of ['ru', 'en']) {
    faqStage[language + '-q'].value = (entry?.questions[language] || []).join(String.fromCharCode(10));
    faqStage[language + '-a'].value = entry?.answers[language] || '';
  }
  faqStage.approved.checked = false;
  faqStage.delete.disabled = !entry;
  faqStage.json.value = '';
}
function renderFaqStage(data, selected = '') {
  if (!data?.document || !Array.isArray(data.document.entries) || !/^[a-f0-9]{64}$/.test(data.revision)
    || !/^[a-f0-9]{64}$/.test(data.active_revision) || !['current','changed','conflict','unknown'].includes(data.comparison)
    || !Array.isArray(data.conflicts))
    throw new Error('Некорректный ответ');
  faqStageDocument = data.document;
  faqStageRevision = data.revision;
  faqActiveRevision = data.active_revision;
  faqComparison = data.comparison;
  faqStage.comparison.textContent = {
    current:'Исходная рабочая база совпадает с текущей.',
    changed:'Рабочая база изменилась. Объедините независимые изменения перед экспортом.',
    conflict:'Есть конфликтующие записи. Сверьте их с рабочей базой вручную. ID: ' + data.conflicts.slice(0, 20).join(', '),
    unknown:'Исходная версия черновика неизвестна. Перед экспортом сравните JSON с рабочей базой вручную.'
  }[faqComparison];
  faqStage.rebase.disabled = faqComparison !== 'changed';
  faqStage.export.disabled = faqComparison === 'changed' || faqComparison === 'conflict';
  faqStage['conflict-details'].hidden = faqComparison !== 'conflict';
  faqStage['conflict-details'].textContent = faqComparison === 'conflict'
    ? 'Текущие записи рабочей базы (null означает удаление):' + String.fromCharCode(10) + JSON.stringify(data.conflict_entries, null, 2) : '';
  faqStage.list.replaceChildren(new Option('Новая запись', ''),
    ...data.document.entries.map(item => new Option(item.id + ' · ' + item.product_id, item.id)));
  faqStage.list.value = selected;
  fillFaqStage(faqStage.list.value);
}
async function requestFaqStage(payload, selected = '') {
  if (faqStageBusy) return;
  faqStageBusy = true;
  faqStage.load.disabled = true;
  faqStage.fields.disabled = true;
  try {
    const response = await fetch('/api/catalog/faq-staging', {method:'POST', cache:'no-store',
      headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
      body:JSON.stringify(payload)});
    if (!response.ok) throw new Error(response.status === 409
      ? 'Черновик изменился. Загрузите его заново.'
      : 'Не удалось сохранить или проверить данные. Проверьте поля и загрузите черновик заново.');
    renderFaqStage(await response.json(), selected);
    faqStage.status.textContent = payload.action === 'status' ? 'Черновик загружен.' : 'Черновик обновлён. Рабочая база не изменена.';
    return true;
  } catch (error) {
    faqStageRevision = null;
    faqStage.status.textContent = error.message || 'Черновик недоступен.';
    return false;
  } finally {
    faqStageBusy = false;
    faqStage.load.disabled = false;
    faqStage.fields.disabled = !faqStageRevision;
  }
}
faqStage.load.addEventListener('click', () => requestFaqStage({action:'status'}));
faqStage.list.addEventListener('change', () => fillFaqStage(faqStage.list.value));
faqStage.fields.addEventListener('input', event => {
  if (event.target !== faqStage.approved) faqStage.approved.checked = false;
  faqStage.json.value = '';
});
faqStage.save.addEventListener('click', () => {
  if (!faqStage.approved.checked) { faqStage.status.textContent = 'Подтвердите проверку текста.'; return; }
  const questions = {}, answers = {};
  for (const language of ['ru', 'en']) {
    const lines = faqStage[language + '-q'].value.split(String.fromCharCode(10)).map(s => s.trim()).filter(Boolean);
    const answer = faqStage[language + '-a'].value.trim();
    if (!!lines.length !== !!answer) { faqStage.status.textContent = 'Для каждого языка нужны вопросы и ответ.'; return; }
    if (answer) { questions[language] = lines; answers[language] = answer; }
  }
  const entry = {id:faqStage.id.value.trim(), product_id:faqStage.product.value.trim(), approved:true, questions, answers};
  if (faqStage.list.value && faqStage.list.value !== entry.id) {
    faqStage.status.textContent = 'Для изменения ID создайте новую запись.'; return;
  }
  if (!faqStage.list.value && faqStageDocument.entries.some(item => item.id === entry.id)) {
    faqStage.status.textContent = 'Такой ID уже существует. Выберите запись для изменения.'; return;
  }
  requestFaqStage({action:'upsert', entry, revision:faqStageRevision}, entry.id);
});
faqStage.delete.addEventListener('click', () => {
  const id = faqStage.list.value;
  if (id && window.confirm('Удалить выбранную запись из черновика?'))
    requestFaqStage({action:'delete', id, revision:faqStageRevision});
});
faqStage.rebase.addEventListener('click', () => {
  if (faqComparison === 'changed' && window.confirm('Объединить изменения рабочей базы и черновика?'))
    requestFaqStage({action:'rebase', revision:faqStageRevision, active_revision:faqActiveRevision});
});
faqStage.export.addEventListener('click', async () => {
  const previous = faqStageRevision;
  if (!previous || !await requestFaqStage({action:'status'}, faqStage.list.value)) return;
  if (previous !== faqStageRevision) {
    faqStage.status.textContent = 'Черновик изменился. Проверьте записи перед экспортом.'; return;
  }
  if (faqComparison === 'changed' || faqComparison === 'conflict') return;
  if (faqComparison === 'unknown' && !window.confirm('Исходная версия неизвестна. Продолжить ручную сверку?')) return;
  if (faqStageDocument && faqStageRevision) {
    faqStage.json.value = JSON.stringify(faqStageDocument, null, 2);
    faqStage.status.textContent = 'JSON содержит сохранённые записи черновика.';
  }
});
const faqPreviewStatus = document.querySelector('#faq-preview-status');
const faqPreviewAnswer = document.querySelector('#faq-preview-answer');
const listingForm = document.querySelector('#форма-черновиков-лотов');
const batchListingPlatform = document.querySelector('#площадки-черновиков');
const listingFp = document.querySelector('#категория-фп-черновика');
const listingPo = document.querySelector('#категория-по-черновика');
function updateListingCategories() {
  if (document.querySelector('#ручные-категории-лотов').hidden) {
    listingFp.disabled = true; listingPo.disabled = true;
    return;
  }
  listingFp.disabled = batchListingPlatform.value === 'Playerok';
  listingPo.disabled = batchListingPlatform.value === 'FunPay';
  listingFp.required = !listingFp.disabled;
  listingPo.required = !listingPo.disabled;
}
batchListingPlatform.addEventListener('change', updateListingCategories);
updateListingCategories();
let listingPrimaryLanguage = 'ru';
document.querySelector('#язык-черновика').addEventListener('change', event => {
  if (event.target.value === listingPrimaryLanguage) return;
  for (const [primary, other] of [['название-черновика', 'название-другого-черновика'],
    ['описание-черновика', 'описание-другого-черновика']]) {
    const first = document.getElementById(primary), second = document.getElementById(other);
    [first.value, second.value] = [second.value, first.value];
  }
  listingPrimaryLanguage = event.target.value;
  const primaryLabel = listingPrimaryLanguage === 'ru' ? 'на русском' : 'на английском';
  const otherLabel = listingPrimaryLanguage === 'ru' ? 'на английском' : 'на русском';
  document.querySelector('#метка-названия-черновика').textContent = 'Название ' + primaryLabel;
  document.querySelector('#метка-описания-черновика').textContent = 'Описание ' + primaryLabel;
  document.querySelector('#метка-названия-другого-черновика').textContent = 'Название ' + otherLabel;
  document.querySelector('#метка-описания-другого-черновика').textContent = 'Описание ' + otherLabel;
});
const readPlayerokListings = document.querySelector('#сверить-лоты-playerok');
const readFunpayListings = document.querySelector('#сверить-лоты-funpay');
const draftActions = document.querySelector('#действия-журнала-лотов');
const saveDraft = document.querySelector('#сохранить-черновик-лотов');
const draftStatus = document.querySelector('#статус-журнала-лотов');
const draftHistory = document.querySelector('#журнал-черновиков');
let listingGeneration = 0, listingPreviewRequest = 0, pendingListingDraft = null, activeMappedItems = null, mappedListingMode = false;
function setMappedListingMode(enabled) {
  mappedListingMode = enabled;
  for (const id of ['ручные-категории-лотов', 'ручные-шаблоны-лотов']) {
    const section = document.getElementById(id);
    section.hidden = enabled;
    for (const field of section.querySelectorAll('input, textarea')) field.disabled = enabled;
  }
  updateListingCategories();
  document.querySelector('#подготовить-по-правилам').hidden = enabled;
  document.querySelector('#ручной-режим-лотов').hidden = !enabled;
}
function invalidateListingDraft() {
  listingGeneration++;
  pendingListingDraft = null;
  activeMappedItems = null;
  saveDraft.disabled = true;
  document.querySelector('#результат-черновиков').replaceChildren();
  document.querySelector('#статус-черновиков').textContent = 'Параметры изменены. Проверьте пакет заново.';
}
listingForm.addEventListener('input', invalidateListingDraft);
listingForm.addEventListener('change', invalidateListingDraft);
const rulePanel = document.querySelector('#панель-правил-лотов');
const ruleSelect = document.querySelector('#список-правил-лотов');
const ruleStatus = document.querySelector('#статус-правил-лотов');
const deleteRule = document.querySelector('#удалить-правило-лотов');
const ruleValue = id => document.getElementById(id).value.trim();
let listingRules = [];
async function listingRuleRequest(path, data = null) {
  const response = await fetch('/api/listings/' + path, {method:data === null ? 'GET' : 'POST',
    headers:{Authorization:`Bearer ${tokenInput.value.trim()}`, ...(data === null ? {} : {'Content-Type':'application/json'})},
    cache:'no-store', ...(data === null ? {} : {body:JSON.stringify(data)})});
  if (response.status === 409 && path === 'prepare') {
    const result = await response.json();
    const error = new Error('missing'); error.missing = result.missing; throw error;
  }
  if (!response.ok) throw new Error(response.status === 409 ? 'conflict' : 'unavailable');
  return response.json();
}
function populateRuleForm() {
  const selected = ruleSelect.value === '' ? null : listingRules[Number(ruleSelect.value)];
  deleteRule.disabled = !selected;
  if (!selected) return;
  const rule = selected.rule;
  document.querySelector('#категория-источника-правила').value = rule.source_category;
  document.querySelector('#площадка-правила').value = rule.platform;
  document.querySelector('#категория-площадки-правила').value = rule.category;
  for (const language of ['ru', 'en']) {
    document.getElementById('заголовок-' + language + '-правила').value = rule.templates[language].title;
    document.getElementById('описание-' + language + '-правила').value = rule.templates[language].description;
  }
}
async function loadListingRules() {
  try {
    const data = await listingRuleRequest('rules');
    listingRules = data.rules;
    ruleSelect.replaceChildren(new Option('Новое правило', ''));
    listingRules.forEach((entry, index) => ruleSelect.add(new Option(
      entry.rule.source_category + ' · ' + entry.rule.platform + ' → ' + entry.rule.category, String(index))));
    deleteRule.disabled = true;
    ruleStatus.textContent = `Правил загружено: ${listingRules.length}.`;
  } catch { ruleStatus.textContent = 'Не удалось прочитать правила.'; }
}
rulePanel.addEventListener('toggle', () => { if (rulePanel.open) loadListingRules(); });
document.querySelector('#загрузить-правила-лотов').addEventListener('click', loadListingRules);
ruleSelect.addEventListener('change', populateRuleForm);
document.querySelector('#сохранить-правило-лотов').addEventListener('click', async () => {
  const rule = {source_category:ruleValue('категория-источника-правила'), platform:ruleValue('площадка-правила'),
    category:ruleValue('категория-площадки-правила'), templates:{}};
  for (const language of ['ru', 'en']) rule.templates[language] = {
    title:ruleValue('заголовок-' + language + '-правила'), description:ruleValue('описание-' + language + '-правила')};
  const selected = ruleSelect.value === '' ? null : listingRules[Number(ruleSelect.value)];
  const sameKey = selected && selected.rule.source_category === rule.source_category && selected.rule.platform === rule.platform;
  try {
    await listingRuleRequest('rules', {operation:'save', rule, revision:sameKey ? selected.revision : null});
    invalidateListingDraft();
    await loadListingRules();
    ruleStatus.textContent = 'Правило сохранено в проекте.';
  } catch (error) { ruleStatus.textContent = error.message === 'conflict'
    ? 'Правило уже существует или изменилось. Обновите список и выберите его.' : 'Проверьте категории и поля шаблонов.'; }
});
deleteRule.addEventListener('click', async () => {
  const selected = ruleSelect.value === '' ? null : listingRules[Number(ruleSelect.value)];
  if (!selected || !window.confirm('Удалить выбранное локальное правило?')) return;
  try {
    await listingRuleRequest('rules', {operation:'delete', rule:selected.rule, revision:selected.revision});
    invalidateListingDraft();
    await loadListingRules();
    ruleStatus.textContent = 'Правило удалено.';
  } catch { ruleStatus.textContent = 'Не удалось удалить правило. Обновите список.'; }
});
document.querySelector('#подготовить-по-правилам').addEventListener('click', async () => {
  const ids = ruleValue('товары-черновиков').split(',').map(x => x.trim()).filter(Boolean);
  const platforms = batchListingPlatform.value === 'both' ? ['FunPay', 'Playerok'] : [batchListingPlatform.value];
  const units = document.querySelector('#единиц-черновика'), lots = document.querySelector('#лотов-черновика');
  const status = document.querySelector('#статус-черновиков');
  if (!ids.length || !units.reportValidity() || !lots.reportValidity()) {
    status.textContent = 'Укажите товары и допустимые количества.'; return;
  }
  invalidateListingDraft();
  const generation = listingGeneration;
  status.textContent = 'Подготавливаю пакет по правилам категорий…';
  try {
    const data = await listingRuleRequest('prepare', {product_ids:ids, platforms,
      units_per_lot:Number(units.value), lots:Number(lots.value), language:ruleValue('язык-черновика')});
    if (generation !== listingGeneration) return;
    activeMappedItems = data.items;
    setMappedListingMode(true);
    await previewListings(false, false, activeMappedItems);
  } catch (error) {
    status.textContent = Array.isArray(error.missing)
      ? 'Нет правил для категорий · ' + error.missing.map(item => item.source_category + ' / ' + item.platform).join(', ')
      : 'Не удалось подготовить пакет. Проверьте товары и правила категорий.';
  }
});
document.querySelector('#ручной-режим-лотов').addEventListener('click', () => {
  invalidateListingDraft();
  setMappedListingMode(false);
});
async function previewListings(readPlayerok = false, readFunpay = false, mappedItems = null) {
  if (!mappedItems && !listingForm.reportValidity()) return;
  const generation = listingGeneration;
  const request = ++listingPreviewRequest;
  pendingListingDraft = null;
  saveDraft.disabled = true;
  const status = document.querySelector('#статус-черновиков');
  const list = document.querySelector('#результат-черновиков');
  const button = listingForm.querySelector('button');
  const value = id => document.getElementById(id).value.trim();
  list.replaceChildren();
  const ids = value('товары-черновиков').split(',').map(x => x.trim()).filter(Boolean);
  const platforms = batchListingPlatform.value === 'both' ? ['FunPay', 'Playerok'] : [batchListingPlatform.value];
  let items = mappedItems || ids.flatMap(product_id => platforms.map(platform => ({product_id, platform,
    category: platform === 'FunPay' ? listingFp.value.trim() : listingPo.value.trim(),
    source_category: value('исходная-категория-черновика'),
    units_per_lot: Number(value('единиц-черновика')), lots: Number(value('лотов-черновика')),
    language: value('язык-черновика'), title: value('название-черновика'), description: value('описание-черновика'),
    translations: {
      [value('язык-черновика')]: {title:value('название-черновика'), description:value('описание-черновика')},
      [value('язык-черновика') === 'ru' ? 'en' : 'ru']: {
        title:value('название-другого-черновика'), description:value('описание-другого-черновика')}
    }
  })));
  const prices = {FunPay:value('цена-funpay-черновика'), Playerok:value('цена-playerok-черновика')};
  if (Object.values(prices).some(Boolean)) {
    if (Object.entries(prices).some(([platform, price]) => price && !platforms.includes(platform))) {
      status.textContent = 'Очистите цену невыбранной площадки.'; return;
    }
    if (new Set(items.map(item => item.product_id)).size !== 1) {
      status.textContent = 'Отдельные цены задаются для одного товара. Очистите поля для массового пакета.'; return;
    }
    items = items.map(item => prices[item.platform] ? {...item, price:prices[item.platform].replace(',', '.')} : item);
  }
  if (!items.length || items.length > 100) { status.textContent = 'Укажите от 1 до 100 строк пакета.'; return; }
  button.disabled = true;
  readPlayerokListings.disabled = true;
  readFunpayListings.disabled = true;
  status.textContent = readPlayerok ? 'Читаю привязанные лоты Playerok…' : readFunpay
    ? 'Читаю привязанные лоты FunPay…' : 'Проверяю локальный пакет…';
  try {
    const response = await fetch('/api/listings/preview', {method:'POST', cache:'no-store',
      headers:{Authorization:`Bearer ${tokenInput.value.trim()}`, 'Content-Type':'application/json'},
      body:JSON.stringify({items, read_playerok:readPlayerok, read_funpay:readFunpay,
        save_observations: (readPlayerok || readFunpay) && document.querySelector('#сохранить-наблюдения').checked})});
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    if (generation !== listingGeneration || request !== listingPreviewRequest) return;
    if (data.dry_run !== true || !Array.isArray(data.rows) || data.rows.length > 100) throw new Error('invalid');
    document.querySelector('#метка-сохранения-наблюдений').hidden = !data['можно_сохранить_наблюдения'];
    if (readPlayerok || readFunpay) document.querySelector('#сохранить-наблюдения').checked = false;
    draftActions.hidden = typeof data.plan_revision !== 'string';
    if (!draftActions.hidden && generation === listingGeneration && data.rows.every(row => row.ready)) {
      pendingListingDraft = {items, revision:data.plan_revision};
      saveDraft.disabled = false;
    }
    for (const row of data.rows) {
      const item = document.createElement('li');
      item.textContent = `${row.platform} · ${row.product_id} · ${row.action || 'без действия'} · ${row.title || '—'} · ` +
        `${row.price || '—'} ${row.currency || ''} · ${row.ready ? 'локальная проверка пройдена' : row.issues.join(' ')}`;
      if (row.description || row.translations) {
        const detail = document.createElement('details');
        const summary = document.createElement('summary');
        summary.textContent = 'Описание и параметры';
        const body = document.createElement('p');
        body.textContent = `Категория · ${row.category}. Продаж · ${row.lots}. Единиц на продажу · ${row.units_per_lot}.`;
        detail.append(summary, body);
        if (row.translations) {
          for (const [language, label] of [['ru', 'Русский'], ['en', 'Английский']]) {
            const translation = row.translations[language];
            if (!translation) continue;
            const text = document.createElement('p');
            text.textContent = `${label} · ${translation.title} · ${translation.description}`;
            detail.append(text);
          }
        } else {
          const text = document.createElement('p');
          text.textContent = row.description;
          detail.append(text);
        }
        item.append(detail);
      }
      if (row.snapshot_check && typeof row.snapshot_check.state === 'string') {
        const check = document.createElement('p');
        const labels = {title:'название', category:'категория', description:'описание', price:'цена', currency:'валюта', quantity:'количество'};
        const differences = Array.isArray(row.snapshot_check.differences)
          ? row.snapshot_check.differences.map(key => labels[key] || key).join(', ') : '';
        const unverified = Array.isArray(row.snapshot_check.unverified)
          ? row.snapshot_check.unverified.map(key => labels[key] || key).join(', ') : '';
        check.textContent = `Сверка снимка · ${row.snapshot_check.state}` +
          (row.snapshot_check.playerok_status ? ` · Статус Playerok: ${row.snapshot_check.playerok_status}` : '') +
          (differences ? ` · Отличия: ${differences}` : '') +
          (unverified ? ` · Не проверено: ${unverified}` : '') +
          (row.snapshot_check.captured_at ? ` · ${row.snapshot_check.captured_at}` : '');
        item.append(check);
        if (row.snapshot_check.playerok_attention) {
          const attention = document.createElement('p');
          attention.className = 'сравнение-предупреждение';
          attention.textContent = `Playerok · ${row.snapshot_check.playerok_attention}`;
          item.append(attention);
        }
      }
      list.append(item);
    }
    status.textContent = `Предпросмотр ${data.revision.slice(0, 12)}. ${data.notice}`;
  } catch { if (generation !== listingGeneration || request !== listingPreviewRequest) return;
    list.replaceChildren(); status.textContent = readFunpay
    ? 'Сверка FunPay недоступна. Проверьте привязки, конфигурацию и доступность площадки.' : readPlayerok
    ? 'Сверка Playerok недоступна. Проверьте привязки, настройку SDK и доступность площадки.'
    : 'Проверка недоступна. Проверьте данные, шаблоны и состояние склада.'; }
  finally { if (request === listingPreviewRequest) {
    button.disabled = false; readPlayerokListings.disabled = false; readFunpayListings.disabled = false;
  } }
}
saveDraft.addEventListener('click', async () => {
  if (!pendingListingDraft) return;
  const pending = pendingListingDraft;
  saveDraft.disabled = true;
  try {
    const response = await fetch('/api/listings/preview', {method:'POST', cache:'no-store',
      headers:{Authorization:`Bearer ${tokenInput.value.trim()}`, 'Content-Type':'application/json'},
      body:JSON.stringify({items:pending.items, save_draft_revision:pending.revision})});
    if (response.status === 409) {
      pendingListingDraft = null;
      draftStatus.textContent = 'Пакет изменился или больше не проходит проверку. Проверьте его заново.';
      return;
    }
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    draftStatus.textContent = data.saved_draft.created
      ? `Пакет сохранён в журнале, запись №${data.saved_draft.id}.`
      : `Пакет уже сохранён, запись №${data.saved_draft.id}.`;
  } catch { draftStatus.textContent = 'Не удалось сохранить пакет. Проверьте журнал и повторите проверку.'; }
  finally { if (pendingListingDraft === pending) saveDraft.disabled = false; }
});
async function fetchListingDraft(id = null) {
  const response = await fetch('/api/listings/drafts' + (id === null ? '' : '/' + id), {
    headers:{Authorization:`Bearer ${tokenInput.value.trim()}`}, cache:'no-store'});
  if (!response.ok) throw new Error('unavailable');
  return (await response.json()).entries;
}
document.querySelector('#показать-журнал-лотов').addEventListener('click', async () => {
  draftHistory.replaceChildren();
  try {
    const entries = await fetchListingDraft();
    draftStatus.textContent = entries.length ? 'Последние записи журнала.' : 'Журнал пока пуст.';
    for (const entry of entries) {
      const details = document.createElement('details');
      const summary = document.createElement('summary');
      summary.textContent = `№${entry.id} · ${entry.created_at} · ${entry.revision.slice(0, 12)}`;
      const body = document.createElement('pre');
      details.append(summary, body);
      details.addEventListener('toggle', async () => {
        if (!details.open || body.textContent) return;
        try {
          const [record] = await fetchListingDraft(entry.id);
          const newline = String.fromCharCode(10);
          const labels = {title:'название', description:'описание', category:'категория', price:'цена',
            currency:'валюта', lots:'число продаж', units_per_lot:'единиц на продажу', binding:'привязка',
            language:'язык', action:'действие', issues:'замечания', ready:'готовность'};
          const changes = record.changes.map(change =>
            `${change.platform} · ${change.product_id} · ${change.action}` +
            (change.fields.length ? ': ' + change.fields.map(field => labels[field] || field).join(', ') : '')
          ).join(newline);
          const rows = record.rows.map(row =>
            [`${row.platform} · ${row.product_id} · ${row.action}`, row.title, row.description,
             ...(['ru', 'en'].filter(language => row.translations?.[language]).map(language =>
               `${language === 'ru' ? 'Русский' : 'Английский'} · ${row.translations[language].title} · ${row.translations[language].description}`)),
             `Категория: ${row.category} · ${row.price} ${row.currency} · продаж: ${row.lots} · единиц: ${row.units_per_lot}`].join(newline)
          ).join(newline + newline);
          body.textContent = 'Изменения относительно предыдущей записи' + newline + changes + newline + newline + rows;
        } catch { body.textContent = 'Не удалось прочитать запись.'; }
      });
      draftHistory.append(details);
    }
  } catch { draftStatus.textContent = 'Журнал недоступен.'; }
});
listingForm.addEventListener('submit', event => {
  event.preventDefault();
  invalidateListingDraft();
  if (mappedListingMode) document.querySelector('#подготовить-по-правилам').click();
  else previewListings();
});
function readListingBindings(playerok) {
  if (mappedListingMode && !activeMappedItems) {
    document.querySelector('#статус-черновиков').textContent = 'Сначала проверьте пакет по правилам категорий.';
    return;
  }
  previewListings(playerok, !playerok, activeMappedItems);
}
readPlayerokListings.addEventListener('click', () => readListingBindings(true));
readFunpayListings.addEventListener('click', () => readListingBindings(false));
document.querySelector('#форма-подбора').addEventListener('submit', async event => {
  event.preventDefault();
  const status = document.querySelector('#статус-подбора');
  const button = event.currentTarget.querySelector('button');
  button.disabled = true;
  status.textContent = 'Подбираю товар…';
  try {
    const response = await fetch('/api/catalog/ai-recommend', {
      method: 'POST', headers: {Authorization: `Bearer ${tokenInput.value.trim()}`, 'Content-Type': 'application/json'},
      body: JSON.stringify({вопрос: document.querySelector('#запрос-подбора').value}), cache: 'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    status.textContent = typeof data.название === 'string' && data.название.length <= 512
      ? `Предложение из каталога · ${data.название}. ${data.активен === true ? '' : 'Активность не подтверждена. '}Проверьте наличие и соответствие запросу.`
      : 'Подтверждённый вариант не найден. Передайте запрос оператору.';
  } catch { status.textContent = 'Локальная модель или каталог недоступны. Передайте запрос оператору.'; }
  finally { button.disabled = false; }
});
const funpaySalesFirst = document.querySelector('#funpay-sales-first');
const funpaySalesNext = document.querySelector('#funpay-sales-next');
const funpaySalesStatus = document.querySelector('#funpay-sales-status');
const funpaySalesRows = document.querySelector('#funpay-sales-rows');
let funpaySalesCursor = null;
let funpaySalesLoading = false;
async function loadFunpaySales(cursor) {
  if (funpaySalesLoading) return;
  funpaySalesLoading = true;
  funpaySalesFirst.disabled = true;
  funpaySalesNext.disabled = true;
  funpaySalesStatus.textContent = 'Загружаю страницу истории FunPay…';
  const params = new URLSearchParams();
  if (cursor !== null) params.set('cursor', cursor);
  try {
    const response = await fetch('/api/funpay/sales-history?' + params, {
      headers: {Authorization: 'Bearer ' + tokenInput.value.trim()}, cache: 'no-store'
    });
    if (!response.ok) {
      funpaySalesStatus.textContent = response.status === 401
        ? 'Токен панели не принят.' : response.status === 400
        ? 'Параметры страницы некорректны. Загрузите первую страницу.'
        : 'История FunPay временно недоступна.';
      return;
    }
    const data = await response.json();
    if (!Array.isArray(data.заказы) || data.заказы.length > 100 || typeof data.есть_ещё !== 'boolean'
        || (data.есть_ещё && typeof data.следующий_курсор !== 'string')) throw new Error('Некорректная страница');
    const fragment = document.createDocumentFragment();
    for (const sale of data.заказы) {
      const row = document.createElement('tr');
      const amount = new Intl.NumberFormat('ru-RU', {style:'currency', currency:sale.валюта}).format(Number(sale.сумма));
      for (const value of [sale.заказ_id, sale.название_статуса, sale.дата, amount]) {
        const cell = document.createElement('td');
        cell.textContent = value == null ? 'Нет данных' : String(value);
        row.append(cell);
      }
      fragment.append(row);
    }
    funpaySalesRows.replaceChildren(fragment);
    funpaySalesCursor = data.есть_ещё ? data.следующий_курсор : null;
    funpaySalesStatus.textContent = 'Заказов на странице: ' + data.заказы.length
      + (data.есть_ещё ? '. Есть следующая страница.' : '. Конец истории.');
  } catch {
    funpaySalesStatus.textContent = 'Не удалось прочитать историю FunPay.';
  } finally {
    funpaySalesLoading = false;
    funpaySalesFirst.disabled = false;
    funpaySalesNext.disabled = funpaySalesCursor === null;
  }
}
funpaySalesFirst.addEventListener('click', () => loadFunpaySales(null));
funpaySalesNext.addEventListener('click', () => {
  if (funpaySalesCursor !== null) loadFunpaySales(funpaySalesCursor);
});

const playerokSalesFirst = document.querySelector('#playerok-sales-first');
const playerokSalesNext = document.querySelector('#playerok-sales-next');
const playerokSalesStatus = document.querySelector('#playerok-sales-status');
const playerokSalesRows = document.querySelector('#playerok-sales-rows');
let playerokSalesCursor = null;
let playerokSalesLoading = false;
function formatPlayerokSaleDate(value) {
  if (!value) return 'Нет данных';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? 'Нет данных' : date.toLocaleString('ru-RU', {
    dateStyle: 'short', timeStyle: 'short'
  });
}
async function loadPlayerokSales(cursor) {
  if (playerokSalesLoading) return;
  playerokSalesLoading = true;
  playerokSalesFirst.disabled = true;
  playerokSalesNext.disabled = true;
  playerokSalesStatus.textContent = 'Загружаю страницу истории Playerok…';
  const params = new URLSearchParams({limit: '24'});
  if (cursor !== null) params.set('cursor', cursor);
  try {
    const response = await fetch('/api/playerok/sales-history?' + params, {
      headers: {Authorization: 'Bearer ' + tokenInput.value.trim()}, cache: 'no-store'
    });
    if (!response.ok) {
      playerokSalesStatus.textContent = response.status === 401
        ? 'Токен панели не принят.' : response.status === 400
        ? 'Параметры страницы некорректны. Загрузите первую страницу.'
        : 'История Playerok временно недоступна.';
      return;
    }
    const data = await response.json();
    if (!Array.isArray(data.сделки) || data.сделки.length > 24 ||
        typeof data.есть_ещё !== 'boolean' ||
        (data.есть_ещё && typeof data.следующий_курсор !== 'string')) {
      throw new Error('Некорректная страница');
    }
    const fragment = document.createDocumentFragment();
    for (const sale of data.сделки) {
      const row = document.createElement('tr');
      for (const value of [sale.сделка_id, sale.лот_id, sale.название_статуса,
        sale.спор === true ? 'Да' : sale.спор === false ? 'Нет' : 'Нет данных',
        formatPlayerokSaleDate(sale.создана)]) {
        const cell = document.createElement('td');
        cell.textContent = value == null ? 'Нет данных' : String(value);
        row.append(cell);
      }
      fragment.append(row);
    }
    playerokSalesRows.replaceChildren(fragment);
    playerokSalesCursor = data.есть_ещё ? data.следующий_курсор : null;
    playerokSalesStatus.textContent = 'Продаж на странице: ' + data.сделки.length +
      (data.есть_ещё ? '. Есть следующая страница.' : '. Конец истории.');
  } catch {
    playerokSalesStatus.textContent = 'Не удалось прочитать историю Playerok.';
  } finally {
    playerokSalesLoading = false;
    playerokSalesFirst.disabled = false;
    playerokSalesNext.disabled = playerokSalesCursor === null;
  }
}
playerokSalesFirst.addEventListener('click', () => loadPlayerokSales(null));
playerokSalesNext.addEventListener('click', () => {
  if (playerokSalesCursor !== null) loadPlayerokSales(playerokSalesCursor);
});

const playerokInboxButton = document.querySelector('#обновить-чаты-playerok');
const playerokInboxList = document.querySelector('#список-чатов-playerok');
const playerokInboxMessages = document.querySelector('#сообщения-чата-playerok');
const playerokInboxStatus = document.querySelector('#статус-чатов-playerok');
const inventoryButton = document.querySelector('#показать-остатки-склада');
const inventoryStatus = document.querySelector('#статус-остатков-склада');
const inventoryBody = document.querySelector('#строки-остатков-склада');
const inventoryFilter = document.querySelector('#поиск-остатков-склада');
const inventoryPrevious = document.querySelector('#предыдущая-страница-склада');
const inventoryNext = document.querySelector('#следующая-страница-склада');
const inventoryPageLabel = document.querySelector('#страница-склада');
const warehouseHistoryButton = document.querySelector('#загрузить-историю-склада');
const warehouseHistoryStatus = document.querySelector('#статус-истории-склада');
const warehouseHistoryBody = document.querySelector('#строки-истории-склада');
const warehouseHistoryTable = document.querySelector('.таблица-истории-склада');
const formatTimeUtc = (value) => {
  if (typeof value !== 'string') return String(value);
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return value;
  return new Intl.DateTimeFormat('ru-RU', {
    timeZone: 'UTC',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hourCycle: 'h23'
  }).format(date);
};
const marketButton = document.querySelector('#показать-рынок');
const marketStatus = document.querySelector('#статус-рынка');
const marketBody = document.querySelector('#строки-рынка');
const pricingButton = document.querySelector('#рассчитать-цену');
const pricingStatus = document.querySelector('#статус-цен');
const pricingBody = document.querySelector('#строки-цен');
const formatPricingDecimal = value => {
  if (value === null || value === undefined) return '—';
  const match = /^(-?)([0-9]+)(?:[.]([0-9]*))?$/.exec(String(value).trim());
  if (!match) return '—';
  const fraction = match[3] || '';
  let minorUnits = BigInt(match[2]) * 100n + BigInt(fraction.padEnd(2, '0').slice(0, 2) || '0');
  if (fraction.length > 2 && fraction[2] >= '5') minorUnits += 1n;
  const whole = (minorUnits / 100n).toString().replace(/\\B(?=(?:[0-9]{3})+$)/g, '\u202f');
  const cents = (minorUnits % 100n).toString().padStart(2, '0');
  const sign = match[1] === '-' && minorUnits > 0n ? '-' : '';
  return `${sign}${whole},${cents}`;
};
const formatPricingCurrencySymbol = currency => {
  if (!currency) return '';
  try {
    return new Intl.NumberFormat('ru-RU', {style: 'currency', currency})
      .formatToParts(0).find(part => part.type === 'currency')?.value || currency;
  } catch {
    // Unknown currency codes remain visible instead of hiding the unit.
    return currency;
  }
};
const formatPricingCurrencyLabel = currency => {
  if (!currency) return '';
  try {
    const name = new Intl.DisplayNames('ru-RU', {type: 'currency'}).of(currency);
    if (name && name !== currency) {
      return `${name[0].toLocaleUpperCase('ru-RU')}${name.slice(1)} (${formatPricingCurrencySymbol(currency)})`;
    }
  } catch {
    // Unknown currency codes remain visible instead of hiding the unit.
  }
  return currency;
};
const formatPricingAmount = (value, currency) => {
  const amount = formatPricingDecimal(value);
  if (amount === '—' || !currency) return amount;
  const currencyLabel = formatPricingCurrencySymbol(currency);
  return `${amount}\u00a0${currencyLabel}`;
};
const formatPricingMinorAmount = (value, currency) => {
  if (!Number.isSafeInteger(value)) return '—';
  const minor = BigInt(value);
  const absolute = minor < 0n ? -minor : minor;
  const sign = minor < 0n ? '-' : '';
  const amount = `${sign}${absolute / 100n}.${(absolute % 100n).toString().padStart(2, '0')}`;
  return formatPricingAmount(amount, currency);
};
const pricingProductPlural = new Intl.PluralRules('ru-RU');
const formatPricingProductCount = count => {
  const nouns = { one: 'товар', few: 'товара', many: 'товаров', other: 'товара' };
  return `${count} ${nouns[pricingProductPlural.select(count)] || nouns.many}`;
};
const formatPricingPercent = value => {
  const percentage = formatPricingDecimal(value);
  if (percentage === '—') return percentage;
  return `${percentage.replace(/,00$/, '').replace(/,([0-9])0$/, ',$1')}%`;
};
const steamAccountsButton = document.querySelector('#загрузить-профили-steam');
const steamInventoryLoadProfilesButton = document.querySelector('#загрузить-профили-инвентаря-steam');
const asfPluginsLoadProfilesButton = document.querySelector('#загрузить-профили-asf');
const asfPluginsProfile = document.querySelector('#выбор-профиля-плагинов-asf');
const asfPluginsButton = document.querySelector('#загрузить-плагины-asf');
const asfPluginsStatus = document.querySelector('#статус-плагинов-asf');
const asfPluginsBody = document.querySelector('#строки-плагинов-asf');
const pluginPlanForm = document.querySelector('#форма-плана-плагина-asf');
const pluginPlanSelect = document.querySelector('#плагин-плана-asf');
const pluginPlanVersion = document.querySelector('#версия-плана-asf');
const pluginPlanCandidates = document.querySelector('#кандидаты-плана-asf');
const pluginPlanButton = document.querySelector('#проверить-план-плагина-asf');
const pluginPlanOutput = document.querySelector('#результат-плана-плагина-asf');
let pluginPlanSnapshot = null, pluginPlanGeneration = 0;
const pluginArchiveInput = document.querySelector('#архив-плагина-asf');
const pluginArchiveButton = document.querySelector('#проверить-архив-плагина-asf');
const pluginArchiveOutput = document.querySelector('#результат-архива-плагина-asf');
let pluginArchiveGeneration = 0;
function resetPluginArchive(clearFile = false) {
  pluginArchiveGeneration++;
  if (clearFile) pluginArchiveInput.value = '';
  pluginArchiveOutput.textContent = '';
  const plugin = pluginPlanSnapshot?.plugins.find(p => p.название === pluginPlanSelect.value);
  const known = plugin?.кандидаты?.some(c => c.версия === pluginPlanVersion.value.trim());
  const file = pluginArchiveInput.files[0];
  pluginArchiveButton.disabled = !known || !file || file.size < 1 || file.size > 32 * 1024 * 1024;
  if (file && file.size > 32 * 1024 * 1024) pluginArchiveOutput.textContent = 'Архив превышает 32 МиБ.';
}
pluginArchiveInput.addEventListener('change', () => resetPluginArchive());
pluginArchiveButton.addEventListener('click', async () => {
  const file = pluginArchiveInput.files[0], name = pluginPlanSelect.value, version = pluginPlanVersion.value.trim();
  if (!file || pluginArchiveButton.disabled) return;
  const generation = ++pluginArchiveGeneration;
  pluginArchiveButton.disabled = true;
  pluginArchiveOutput.textContent = 'Проверяю локальный архив…';
  try {
    const response = await fetch('/api/steam/asf-plugin-archive-review', {
      method:'POST', headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/zip',
        'X-ASF-Plugin-Name':name, 'X-ASF-Plugin-Version':version}, body:file, cache:'no-store'
    });
    if (!response.ok) throw new Error('invalid');
    const result = await response.json();
    if (generation !== pluginArchiveGeneration) return;
    if (result.разрешено_исполнение !== false || typeof result.sha256 !== 'string') throw new Error('invalid');
    pluginArchiveOutput.textContent = [result.название + ' · ' + result.версия,
      'SHA-256 · ' + result.sha256, 'Файлов · ' + result.файлов + ' · каталогов · ' + result.каталогов,
      'Распакованный размер · ' + result.распаковано_байт + ' байт',
      'Хеш издателя · ' + (result.хеш_издателя ? 'зафиксирован' : 'не подтверждён'),
      'Источник · ' + result.источник, 'Лицензия · ' + result.лицензия,
      'Установка и извлечение отключены.'].join(String.fromCharCode(10));
  } catch {
    if (generation === pluginArchiveGeneration) pluginArchiveOutput.textContent = 'Архив не подтверждён. Проверьте кандидата, SHA-256 и структуру ZIP.';
  } finally { if (generation === pluginArchiveGeneration) pluginArchiveButton.disabled = false; }
});
const currentPluginDll = document.querySelector('#текущая-dll-asf');
const backupPluginDll = document.querySelector('#резервная-dll-asf');
const comparePluginDllButton = document.querySelector('#сверить-dll-asf');
const comparePluginDllOutput = document.querySelector('#результат-сверки-dll-asf');
let pluginDllGeneration = 0;
function resetPluginDllReview(clearFiles = false) {
  pluginDllGeneration++;
  if (clearFiles) { currentPluginDll.value = ''; backupPluginDll.value = ''; }
  comparePluginDllOutput.textContent = '';
  const expected = pluginPlanSelect.value.toLowerCase() + '.dll';
  const files = [currentPluginDll.files[0], backupPluginDll.files[0]];
  comparePluginDllButton.disabled = !pluginPlanSelect.value || files.some(file =>
    !file || file.name.toLowerCase() !== expected || file.size < 1 || file.size > 64 * 1024 * 1024);
  if (files.some(file => file && (file.name.toLowerCase() !== expected || file.size < 1 || file.size > 64 * 1024 * 1024))) {
    comparePluginDllOutput.textContent = 'Выберите DLL указанного плагина размером до 64 МиБ.';
  }
}
currentPluginDll.addEventListener('change', () => resetPluginDllReview());
backupPluginDll.addEventListener('change', () => resetPluginDllReview());
comparePluginDllButton.addEventListener('click', async () => {
  const files = [currentPluginDll.files[0], backupPluginDll.files[0]];
  if (comparePluginDllButton.disabled || files.some(file => !file)) return;
  const generation = ++pluginDllGeneration;
  comparePluginDllButton.disabled = true;
  comparePluginDllOutput.textContent = 'Вычисляю SHA-256 локально…';
  try {
    const hashes = await Promise.all(files.map(async file => {
      const digest = await crypto.subtle.digest('SHA-256', await file.arrayBuffer());
      return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
    }));
    if (generation !== pluginDllGeneration) return;
    comparePluginDllOutput.textContent = [
      hashes[0] === hashes[1] && files[0].size === files[1].size
        ? 'Выбранные DLL совпадают по размеру и SHA-256.'
        : 'Выбранные DLL различаются. Копия не подтверждена.',
      'Текущая · ' + hashes[0], 'Резервная · ' + hashes[1],
      'Связь файлов с работающим ASF и полнота копии не проверены.'
    ].join(String.fromCharCode(10));
  } catch {
    if (generation === pluginDllGeneration) comparePluginDllOutput.textContent = 'Не удалось вычислить SHA-256 в этом окне.';
  } finally { if (generation === pluginDllGeneration) comparePluginDllButton.disabled = false; }
});
const pluginReleaseButton = document.querySelector('#релиз-плагина-asf');
const pluginReleaseStatus = document.querySelector('#статус-релиза-плагина-asf');
let pluginReleaseGeneration = 0;
pluginReleaseButton.addEventListener('click', async () => {
  const name = pluginPlanSelect.value;
  const generation = ++pluginReleaseGeneration;
  pluginReleaseButton.disabled = true;
  pluginReleaseStatus.textContent = 'Читаю метаданные официального релиза…';
  try {
    const response = await fetch('/api/steam/asf-plugin-release', {
      method:'POST', headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
      body:JSON.stringify({name}), cache:'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const release = await response.json();
    if (generation !== pluginReleaseGeneration) return;
    pluginReleaseStatus.textContent = release.состояние === 'найден'
      ? [release.режим === 'demo' ? 'Демо · синтетический релиз: ' + release.тег : 'Тег: ' + release.тег, release.источник || '',
          ...release.архивы.map(a => a.имя + ' · SHA-256 издателя: ' + (a.sha256_издателя || 'нет данных')),
          'Версия сборки DLL и совместимость требуют отдельной проверки. Архивы не скачивались.'].join(String.fromCharCode(10))
      : 'Метаданные релиза недоступны.';
  } catch {
    if (generation === pluginReleaseGeneration) pluginReleaseStatus.textContent = 'Не удалось прочитать официальный релиз.';
  } finally { if (generation === pluginReleaseGeneration) pluginReleaseButton.disabled = false; }
});

function resetPluginPlan() {
  resetPluginDllReview(true);
  resetPluginArchive(true);
  pluginReleaseGeneration++;
  pluginReleaseButton.disabled = true;
  pluginReleaseStatus.textContent = "";
  pluginPlanGeneration++;
  pluginPlanSnapshot = null;
  pluginPlanForm.hidden = true;
  pluginPlanSelect.replaceChildren();
  pluginPlanCandidates.replaceChildren();
  pluginPlanVersion.value = '';
  pluginPlanButton.disabled = true;
  pluginPlanOutput.textContent = '';
}
function selectPluginPlan() {
  resetPluginDllReview(true);
  resetPluginArchive(true);
  pluginReleaseGeneration++;
  pluginReleaseStatus.textContent = "";
  pluginPlanGeneration++;
  const item = pluginPlanSnapshot?.plugins.find(p => p.название === pluginPlanSelect.value);
  pluginReleaseButton.disabled = !item?.кандидаты?.length;
  pluginPlanCandidates.replaceChildren();
  for (const candidate of item?.кандидаты || []) {
    const option = document.createElement('option');
    option.value = candidate.версия;
    pluginPlanCandidates.append(option);
  }
  pluginPlanVersion.value = '';
  pluginPlanButton.disabled = true;
  pluginPlanOutput.textContent = '';
}
function setPluginPlan(data) {
  resetPluginPlan();
  if (!data.плагины.length) return;
  pluginPlanSnapshot = {profile: asfPluginsProfile.value, version: data.версия_asf, plugins: data.плагины};
  for (const plugin of data.плагины) pluginPlanSelect.add(new Option(plugin.название + ' · ' + plugin.версия, plugin.название));
  pluginPlanForm.hidden = false;
  selectPluginPlan();
}
pluginPlanSelect.addEventListener('change', selectPluginPlan);
pluginPlanVersion.addEventListener('input', () => {
  resetPluginArchive();
  pluginPlanGeneration++;
  pluginPlanButton.disabled = !pluginPlanVersion.value.trim();
  pluginPlanOutput.textContent = '';
});
pluginPlanButton.addEventListener('click', async () => {
  const snapshot = pluginPlanSnapshot;
  const item = snapshot?.plugins.find(p => p.название === pluginPlanSelect.value);
  if (!item || snapshot.profile !== asfPluginsProfile.value || !pluginPlanVersion.value.trim()) return;
  const generation = ++pluginPlanGeneration;
  pluginPlanButton.disabled = true;
  pluginPlanOutput.textContent = 'Проверяю локальные протоколы…';
  try {
    const response = await fetch('/api/steam/asf-plugin-update-plan', {
      method:'POST', headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
      body:JSON.stringify({name:item.название, installed:item.версия, candidate:pluginPlanVersion.value.trim(), asf_version:snapshot.version}),
      cache:'no-store'
    });
    if (!response.ok) throw new Error('invalid');
    const plan = await response.json();
    if (generation !== pluginPlanGeneration) return;
    if (plan.разрешено_исполнение !== false || !Array.isArray(plan.проверки) || !Array.isArray(plan.план_отката)) throw new Error('invalid');
    pluginPlanOutput.textContent = [plan.состояние, ...plan.проверки.map(check =>
      check.проверка + ' · ' + check.состояние + ' · ' + check.описание), 'План отката',
      ...plan.план_отката, 'Исполнение отключено.'].join(String.fromCharCode(10));
  } catch {
    if (generation === pluginPlanGeneration) pluginPlanOutput.textContent = 'План недоступен. Проверьте формат версии.';
  } finally { if (generation === pluginPlanGeneration) pluginPlanButton.disabled = false; }
});

const asfEvidenceButton = document.querySelector('#проверить-совместимость-asf');
const asfEvidencePanel = document.querySelector('#результат-совместимости-asf');
const asfEvidenceStatus = document.querySelector('#статус-совместимости-asf');
const asfEvidenceBody = document.querySelector('#строки-совместимости-asf');
let asfEvidenceGeneration = 0;
function resetAsfEvidence() {
  resetPluginPlan();
  asfEvidenceGeneration += 1;
  asfEvidencePanel.hidden = true;
  asfEvidenceBody.replaceChildren();
  asfEvidenceStatus.textContent = '';
  asfEvidenceButton.disabled = asfPluginsProfile.disabled || !asfPluginsProfile.value;
}
let steamAccountsLoadGeneration = 0;
let asfPluginsRequestGeneration = 0;
let steamAsfStatusRequestGeneration = 0;
let steamProfileGeneration = 0;
const steamAccountsStatus = document.querySelector('#статус-профилей-steam');
const steamInventoryProfilesStatus = document.querySelector('#статус-загрузки-профилей-инвентаря');
const setSteamAccountsStatus = (message) => {
  steamAccountsStatus.textContent = message;
  steamInventoryProfilesStatus.textContent = message;
};
const steamAccountsBody = document.querySelector('#строки-профилей-steam');
const steamProfileViews = new Map();
const steamAccountMetadataForm = document.querySelector('#форма-меток-профиля-steam');
const steamAccountMetadataProfile = document.querySelector('#профиль-меток-steam');
const steamAccountMetadataGroup = document.querySelector('#группа-профиля-steam');
const steamAccountMetadataRole = document.querySelector('#роль-профиля-steam');
const steamAccountMetadataSubmit = document.querySelector('#сохранить-метки-профиля-steam');
const steamAccountMetadataStatus = document.querySelector('#статус-меток-профиля-steam');
const steamAccountLegacyPanel = document.querySelector('#подтверждение-старых-меток-steam');
const steamAccountLegacyText = document.querySelector('#текст-старых-меток-steam');
const steamAccountLegacyButton = document.querySelector('#подготовить-старые-метки-steam');
let acceptingLegacyProfile = null;
const steamAccountEmptyState = document.querySelector('#пустое-состояние-профилей-steam');
const steamAccountList = document.querySelector('#список-профилей-steam');
const steamAccountMetadataCells = new Map();
const steamAccountMetadataRecords = new Map();
const selectedSteamProfiles = new Set();
let selectedSteamCommandProfiles = [];
const steamSelectionStatus = document.querySelector('#статус-выбора-профилей-steam');
const steamSelectionClear = document.querySelector('#снять-выбор-профилей-steam');
const steamSelectionCommands = document.querySelector('#команды-выбранных-профилей-steam');
function invalidateSelectedSteamCommandTarget() {
  selectedSteamCommandProfiles = [];
  const option = document.querySelector('#команды-asf-профиль option[value="selected"]');
  if (option) {
    option.remove();
    resetCommandPreview();
  }
}
function renderSteamSelection(message) {
  steamSelectionStatus.textContent = message || `Выбрано профилей: ${selectedSteamProfiles.size}; максимум — 16.`;
  steamSelectionClear.disabled = selectedSteamProfiles.size === 0;
  steamSelectionCommands.disabled = selectedSteamProfiles.size === 0;
}
steamSelectionClear.addEventListener('click', () => {
  selectedSteamProfiles.clear();
  invalidateSelectedSteamCommandTarget();
  for (const checkbox of steamAccountsBody.querySelectorAll('input[type="checkbox"]')) checkbox.checked = false;
  renderSteamSelection();
});
steamSelectionCommands.addEventListener('click', () => {
  selectedSteamCommandProfiles = [...steamAccountsBody.querySelectorAll('tr')]
    .sort((a, b) => Number(a.dataset.originalIndex) - Number(b.dataset.originalIndex))
    .map(row => row.dataset.profileKey).filter(profile => selectedSteamProfiles.has(profile));
  window.location.hash = '#раздел-steam-команды-asf';
});
let loadedTrialRevision = null;
const trialLabelActions = document.querySelector('#действия-пробных-меток');
const trialLabelClear = document.querySelector('#очистить-пробные-метки');
const trialLabelReset = document.querySelector('#вернуть-пробные-метки');
const editableTrial = () => demoAutoLoad && loadedTrialRevision !== null &&
  steamAccountMetadataProfile.selectedOptions[0]?.dataset.trial === 'true';
function updateTrialFields(busy = false) {
  const editable = editableTrial();
  steamAccountMetadataForm.toggleAttribute('data-trial', editable);
  trialLabelActions.hidden = !editable;
  if (!demoAutoLoad) return;
  steamAccountMetadataProfile.disabled = busy;
  steamAccountMetadataSubmit.textContent = editable ? 'Сохранить в демо' : 'Сохранить группу и роль';
  if (editable) steamAccountMetadataGroup.setAttribute('list', 'варианты-групп-демо');
  else steamAccountMetadataGroup.removeAttribute('list');
  for (const control of [steamAccountMetadataGroup, steamAccountMetadataRole, steamAccountMetadataSubmit,
                          trialLabelClear, trialLabelReset]) control.disabled = !editable || busy;
  steamAccountMetadataStatus.textContent = editable
    ? 'Метки действуют до отмены пробного импорта или закрытия демо.'
    : 'В демо можно менять метки только добавленных пробных профилей.';
}
trialLabelClear.addEventListener('click', () => {
  if (!editableTrial()) return;
  steamAccountMetadataGroup.value = '';
  steamAccountMetadataRole.value = '';
  steamAccountMetadataStatus.textContent = 'Поля очищены. Нажмите «Сохранить в демо», чтобы убрать обе метки.';
});
trialLabelReset.addEventListener('click', () => saveTrialLabels(true));
let steamAccountMetadataEditable = false;
const renderSteamAccountMetadata = (accountName) => {
  const metadata = steamAccountMetadataRecords.get(accountName) || {группа: '', роль: ''};
  steamAccountMetadataGroup.value = metadata.группа;
  steamAccountMetadataRole.value = metadata.роль;
  acceptingLegacyProfile = null;
  const legacy = metadata.старые_метки;
  const hasLegacy = Boolean(legacy && (legacy.группа || legacy.роль));
  steamAccountLegacyPanel.hidden = !hasLegacy;
  steamAccountLegacyButton.disabled = !hasLegacy || !steamAccountMetadataEditable || demoAutoLoad;
  if (hasLegacy) {
    steamAccountLegacyText.textContent = `В файле сохранены неподтверждённые метки «${legacy.группа || 'без группы'}» и «${legacy.роль || 'без роли'}». Они не применены к текущему профилю.`;
  }
};
steamAccountLegacyButton.addEventListener('click', () => {
  const profile = steamAccountMetadataProfile.value;
  const legacy = steamAccountMetadataRecords.get(profile)?.старые_метки;
  if (!steamAccountMetadataEditable || demoAutoLoad || !legacy) return;
  steamAccountMetadataGroup.value = legacy.группа;
  steamAccountMetadataRole.value = legacy.роль;
  acceptingLegacyProfile = profile;
  steamAccountMetadataStatus.textContent = 'Проверьте перенесённые старые метки и нажмите «Сохранить группу и роль», чтобы подтвердить привязку.';
});
steamAccountMetadataProfile.addEventListener('change', () => {
  renderSteamAccountMetadata(steamAccountMetadataProfile.value);
  if (demoAutoLoad) return updateTrialFields();
  steamAccountMetadataStatus.textContent = steamAccountMetadataSubmit.disabled && steamAccountMetadataEditable
    ? 'Показаны метки выбранного профиля. Сохранение прежнего профиля ещё выполняется.'
    : 'Показаны метки выбранного профиля.';
});
const metadataRevisions = new Map();
async function reconcileLocalLabels(messageText) {
  const selected = steamAccountMetadataProfile.value;
  const filter = steamAccountGroupFilter.value;
  const refresh = loadSteamAccounts();
  const generation = steamAccountsLoadGeneration;
  await refresh;
  if (generation !== steamAccountsLoadGeneration || !steamAccountsBody.children.length) return;
  if (steamAccountMetadataRecords.has(selected)) {
    steamAccountMetadataProfile.value = selected;
    renderSteamAccountMetadata(selected);
  }
  if ([...steamAccountGroupFilter.options].some(o => o.value === filter)) steamAccountGroupFilter.value = filter;
  renderSteamAccountFilters();
  steamAccountMetadataStatus.textContent = messageText + ' Список обновлён. Проверьте профиль и текущие значения.';
}
steamAccountMetadataForm.addEventListener('submit', async (event) => {
  event.preventDefault();
  const profile = steamAccountMetadataProfile.value;
  if (demoAutoLoad) return saveTrialLabels(false);
  if (!steamAccountMetadataEditable || !profile || steamAccountMetadataSubmit.disabled) return;
  const version = metadataRevisions.get(profile);
  if (!version) return reconcileLocalLabels('Версия меток не подтверждена.');
  const fields = {профиль:profile, группа:steamAccountMetadataGroup.value, роль:steamAccountMetadataRole.value};
  if (acceptingLegacyProfile === profile) fields.подтвердить_старые_метки = true;
  const accountsGeneration = steamAccountsLoadGeneration;
  steamAccountMetadataSubmit.disabled = true;
  steamAccountMetadataStatus.textContent = 'Сохраняю локальные метки профиля…';
  try {
    const response = await fetch('/api/steam/account-metadata', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${tokenInput.value.trim()}`,
        'If-Match': '"' + version + '"',
        'Content-Type': 'application/json'
      },
      body: JSON.stringify(fields),
      cache: 'no-store', mode:'same-origin', redirect:'error'
    });
    if (accountsGeneration !== steamAccountsLoadGeneration) return;
    if (response.status === 401) return revokeSteamProfiles();
    if ([404, 412, 428].includes(response.status)) {
      return reconcileLocalLabels('Профиль или метки изменились. Правка отклонена.');
    }
    if (!response.ok) {
      steamAccountMetadataStatus.textContent = profile !== steamAccountMetadataProfile.value
        ? 'Не удалось сохранить метки ранее выбранного профиля. Метки текущего профиля не менялись.'
        : 'Не удалось сохранить метки профиля.';
      return;
    }
    const data = await response.json();
    if (accountsGeneration !== steamAccountsLoadGeneration) return;
    const nextVersion = response.headers.get('ETag');
    if (!nextVersion || !/^"[a-f0-9]{64}"$/.test(nextVersion)
        || data?.группа !== fields.группа.trim() || data?.роль !== fields.роль.trim()) {
      return reconcileLocalLabels('Ответ сохранения не прошёл проверку.');
    }
    metadataRevisions.set(profile, nextVersion.slice(1,-1));
    const acceptedLegacy = acceptingLegacyProfile === profile;
    const previousMetadata = steamAccountMetadataRecords.get(profile);
    const metadata = {группа: data.группа, роль: data.роль};
    if (!acceptedLegacy && previousMetadata?.старые_метки) metadata.старые_метки = previousMetadata.старые_метки;
    acceptingLegacyProfile = null;
    steamAccountMetadataRecords.set(profile, metadata);
    renderSteamAccountMetadata(steamAccountMetadataProfile.value);
    const cell = steamAccountMetadataCells.get(profile);
    if (cell) cell.textContent = metadata.группа || metadata.роль
      ? [metadata.группа, metadata.роль].filter(Boolean).join(' · ')
      : 'Группа и роль не заданы';
    if (cell) cell.closest('tr').dataset.groupName = metadata.группа;
    if (openedSteamProfile?.key === profile) renderSteamDialog();
    steamAccountMetadataStatus.textContent = profile === steamAccountMetadataProfile.value
      ? 'Группа и роль сохранены локально.'
      : 'Метки ранее выбранного профиля сохранены локально. Метки текущего профиля не менялись.';
    refreshSteamAccountGroups();
    renderSteamAccountFilters();
  } catch {
    if (accountsGeneration === steamAccountsLoadGeneration) {
      return reconcileLocalLabels('Подтверждение записи не получено.');
    }
  } finally {
    if (accountsGeneration === steamAccountsLoadGeneration) {
      steamAccountMetadataSubmit.disabled = !steamAccountMetadataEditable;
    }
  }
});
const steamAccountSearch = document.querySelector('#поиск-профилей-steam');
const steamAccountIdentityFilter = document.querySelector('#фильтр-статуса-профилей-steam');
const steamAccountGroupFilter = document.querySelector('#фильтр-группы-профилей-steam');
const steamAccountSort = document.querySelector('#сортировка-профилей-steam');
const steamAccountCount = document.querySelector('#количество-профилей-steam');
const steamIdentityOverview = document.querySelector('#состояние-привязки-профилей-steam');
const steamInventoryOverview = document.querySelector('#состояние-инвентаря-профилей-steam');
const steamInventoryProfile = document.querySelector('#выбор-профиля-инвентаря-steam');
const steamInventoryButton = document.querySelector('#снять-снимок-инвентаря-steam');
const steamInventoryStatus = document.querySelector('#статус-инвентаря-steam');
const steamInventoryBody = document.querySelector('#строки-инвентаря-steam');
const steamGameFilter = document.querySelector('#игра-снимка-steam');
const steamExchangeFilter = document.querySelector('#обмен-снимка-steam');
const steamExchangeCounts = document.querySelectorAll('#метки-обмена-steam strong');
const steamGameSummary = document.querySelector('#итог-фильтра-снимка-steam');
const steamComparison = document.querySelector('#сверка-резервов-steam');
const steamHistory = document.querySelector('#история-профиля-steam');
const steamHistoryButton = document.querySelector('#загрузить-историю-steam');
const steamHistoryModes = steamHistory.querySelectorAll('#вид-истории-steam button');
const steamHistorySource = steamHistory.querySelector('#источник-журнала-steam');
let steamHistoryMode = 'events';
const steamHistoryNav = document.querySelector('#страницы-истории-steam');
const steamHistoryNewer = document.querySelector('#история-новее-steam');
const steamHistoryOlder = document.querySelector('#история-старее-steam');
const steamHistoryFilter = steamHistory.querySelector('select');
const steamHistoryStatus = steamHistory.querySelector('[role="status"]');
const steamHistoryBody = steamHistory.querySelector('tbody');
let steamHistoryGeneration = 0;
let steamHistoryTrail = [];
let steamHistoryNext;
const steamMove = document.querySelector('#перемещение-steam');
const steamSender = document.querySelector('#отправитель-перемещения-steam');
const steamRecipient = document.querySelector('#получатель-перемещения-steam');
const steamMoveButton = steamMove.querySelector('button');
const steamMoveStatus = steamMove.querySelector('[role="status"]');
const steamMoveMetrics = Array.from(steamMove.querySelectorAll('[data-move]'));
let steamMoveGeneration = 0;
const steamCompareButton = document.querySelector('#сверить-резервы-steam');
const steamDiagnostics = document.querySelector('.диагностика-инвентаря');
let steamComparisonGeneration = 0;
const resetSteamCards = () => {
  steamInventoryBody.replaceChildren();
  steamGameFilter.replaceChildren(new Option('Все игры', ''));
  steamGameFilter.disabled = true;
  steamExchangeFilter.value = '';
  steamExchangeFilter.disabled = true;
  steamExchangeCounts.forEach(field => { field.textContent = '—'; });
  steamGameSummary.textContent = '';
};
function filterSteamCards() {
  let count = 0;
  for (const row of steamInventoryBody.rows) {
    row.hidden = Boolean((steamGameFilter.value && row.cells[0].textContent !== steamGameFilter.value)
      || (steamExchangeFilter.value && row.dataset.exchange !== steamExchangeFilter.value));
    if (!row.hidden) count += Number(row.cells[2].textContent);
  }
  steamGameSummary.textContent = 'Карт в таблице: ' + count
    + (steamGameFilter.dataset.limited === 'true' ? ' · Список сокращён, фильтр действует на показанные строки.' : '');
}
steamGameFilter.addEventListener('change', filterSteamCards);
steamExchangeFilter.addEventListener('change', filterSteamCards);
steamProfileControls.querySelector('.профили-кнопки').addEventListener('click', () => {
  steamDiagnostics.open = true;
});
const steamAsfSetStatus = document.querySelector('#статус-наборов-asf');
const steamAsfSetRows = document.querySelector('#строки-наборов-asf');
const steamAsfStatusButton = document.querySelector('#проверить-статус-asf');
const steamAsfStatus = document.querySelector('#статус-asf');
const steamIdentityCheckButton = document.querySelector('#проверить-привязку-steamid-asf');
const steamIdentityCheckStatus = document.querySelector('#статус-привязки-steam-asf');
const steamFarmingButton = document.querySelector('#проверить-фарм-asf');
const steamFarmingStatus = document.querySelector('#состояние-фарма-asf');
const steamInstanceButton = document.querySelector('#проверить-экземпляр-asf');
const steamInstanceStatus = document.querySelector('#состояние-экземпляра-asf');
let steamInstanceRequestGeneration = 0;
const steamDotnetButton = document.querySelector('#проверить-dotnet-asf');
const steamDotnetStatus = document.querySelector('#состояние-dotnet-asf');
const steamAsfLogButton = document.querySelector('#проверить-журнал-asf');
const steamAsfLogStatus = document.querySelector('#сводка-журнала-asf');
const clearSteamProfileSnapshots = () => {
  resetSteamHistory();
  resetSteamComparison();
  steamDiagnostics.open = false;
  for (const view of steamProfileViews.values()) {
    for (const [kind, result] of Object.entries(view.checks)) {
      if (result.phase === 'pending') {
        updateSteamCheck(view, kind, {phase: 'empty', detail: 'Выбран другой профиль. Повторите проверку.'});
      }
    }
  }
  steamProfileGeneration += 1;
  steamAsfStatusRequestGeneration += 1;
  steamAsfStatus.textContent = 'Статус ASF ещё не запрашивался. Связь со SteamID64 не подтверждается этим запросом.';
  steamIdentityCheckStatus.textContent = 'Привязка SteamID64 ещё не проверялась.';
  steamFarmingStatus.textContent = 'Состояние фарма ещё не запрашивалось. Запрос выполняется отдельно для выбранного профиля.';
  steamInstanceStatus.textContent = 'Экземпляр ASF ещё не проверялся.';
  steamInventoryStatus.textContent = 'Снимок ещё не запрашивался. Нажмите кнопку для разового запроса только для чтения.';
  resetSteamCards();
  steamAsfSetRows.replaceChildren();
  steamAsfSetStatus.textContent = 'Наборы по правилам ещё не рассчитаны.';
  steamIdentityOverview.textContent = 'Не проверена';
  steamInventoryOverview.textContent = 'Не загружен';
  document.querySelector('#связь-профилей-steam').textContent = 'Связь со Steam и ASF не проверена.';
};
const demoAutoLoad = tokenInput.dataset.demoAutoload === 'true';
const demoModuleManagementEnabled = tokenInput.dataset.demoModuleManagement === 'true';
const demoModuleActionsDisabled = demoAutoLoad && !demoModuleManagementEnabled;
if (demoAutoLoad) document.querySelector('.режим-просмотра').id = 'метка-синтетических-данных';
document.querySelector('#режим-режима').textContent = demoAutoLoad
  ? 'Демо режим'
  : 'Локально · только чтение';
document.querySelector('.режим-просмотра').textContent = demoAutoLoad
  ? 'Демонстрационная панель. Все данные синтетические, торговые операции отключены.'
  : 'Локальная панель только для просмотра. Заказы, цены, склад и выдача не изменяются.';
tokenInput.value = demoAutoLoad ? tokenInput.value : sessionStorage.getItem('dashboard-token') || '';
const renderCount = (value) => Number.isInteger(value) ? String(value) : 'не подтверждено';
const renderPlatformStatus = (targetId, component, facts) => {
  const state = document.querySelector(`#состояние-${targetId}`);
  const details = document.querySelector(`#подробности-${targetId}`);
  const summaryLine = document.querySelector(`#сводка-${targetId}`);
  state.textContent = component ? component.состояние : 'Состояние не подтверждено.';
  state.className = component && ['ок', 'предупреждение', 'ошибка', 'неизвестно'].includes(
    component.состояние
  ) ? component.состояние : 'неизвестно';
  details.textContent = component?.подробности || '';
  summaryLine.textContent = facts;
};
const overviewFinance = document.querySelector('#обзор-выручка');
const overviewProfit = document.querySelector('#обзор-прибыль');
const overviewNet = document.querySelector('#обзор-чистая-прибыль');
const overviewNetDetails = document.querySelector('#обзор-чистая-прибыль-детали');
const overviewOrderTotal = document.querySelector('#обзор-заказы-всего');
const overviewActivity = document.querySelector('#обзор-история-склада');
const overviewQueue = document.querySelector('#обзор-очередь');
const overviewWarehouse = document.querySelector('#обзор-склад-доступно');
const overviewServices = document.querySelector('#обзор-площадки');
const overviewWarnings = document.querySelector('#обзор-предупреждения');
const overviewOrders = document.querySelector('#обзор-заказы-строки');
const overviewOrdersStatus = document.querySelector('#обзор-заказы-статус');
const overviewCoreOrders = document.querySelector('#обзор-сводка-заказов-ядра');
const overviewCoreOrderMetrics = [
  document.querySelector('#обзор-заказы-в-работе'),
  document.querySelector('#обзор-заказы-ручная-проверка'),
  document.querySelector('#обзор-выдача-не-подтверждена'),
];
const overviewCoreOrderMetricDetails = [
  document.querySelector('#обзор-заказы-в-работе-детали'),
  document.querySelector('#обзор-заказы-ручная-проверка-детали'),
  document.querySelector('#обзор-выдача-не-подтверждена-детали'),
];
const overviewFinanceDetails = document.querySelector('#обзор-выручка-детали');
const overviewProfitDetails = document.querySelector('#обзор-прибыль-детали');
const overviewQueueDetails = document.querySelector('#обзор-очередь-детали');
const overviewWarehouseDetails = document.querySelector('#обзор-склад-детали');
const overviewSnapshot = document.querySelector('#обзор-снимок');
const overviewPeriod = document.querySelector('#период-обзора');
const overviewPeriodStatus = document.querySelector('#обзор-период-статус');
const overviewTrend = document.querySelector('#обзор-динамика');
let currentOverview = null;
let overviewRequest = 0;
let snapshotRequest = 0;
const обзорСтатусов = {
  ок: ['ok', 'Есть в снимке'],
  предупреждение: ['предупреждение', 'Предупреждение'],
  ошибка: ['ошибка', 'Ошибка'],
  неизвестно: ['неизвестно', 'Не проверено'],
};
function renderServicesStatus(snapshot) {
  const components = Array.isArray(snapshot?.компоненты) ? snapshot.компоненты : [];
  const services = components.filter(component =>
    component && typeof component.имя === 'string' &&
    /^(FunPay|Playerok|Steam( |$)|API поставщик)/.test(component.имя)
  );
  const states = services.map(component => component.состояние);
  let state = 'unknown';
  let label = 'Снимок сервисов: нет данных';
  if (states.some(value => value === 'ошибка')) {
    state = 'error';
    label = 'Снимок сервисов: ошибка';
  } else if (states.some(value => value === 'предупреждение')) {
    state = 'warning';
    label = 'Снимок сервисов: предупреждение';
  } else if (states.length > 0 && states.every(value => value === 'ок')) {
    state = 'ok';
    label = 'Снимок сервисов: без ошибок';
  } else if (states.some(value => value === 'ок')) {
    state = 'partial';
    label = 'Снимок сервисов: частичный';
  }
  servicesStatus.dataset.state = state;
  servicesStatus.textContent = label;
  servicesStatus.setAttribute('aria-label', `Состояние сервисов по снимку: ${label.slice('Снимок сервисов: '.length).toLocaleLowerCase('ru-RU')}`);
}
const получитьJsonТолькоЧтение = async (path, token) => {
  try {
    const response = await fetch(path, {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
};
function renderOverviewServices(snapshot) {
  overviewServices.replaceChildren();
  const components = Array.isArray(snapshot.компоненты) ? snapshot.компоненты : [];
  const selected = components.filter(component =>
    component && typeof component.имя === 'string' &&
    /^(FunPay|Playerok|Steam|API поставщик)/.test(component.имя)
  );
  if (selected.length === 0) {
    const empty = document.createElement('p');
    empty.textContent = 'Состояния сервисов не подтверждены.';
    overviewServices.append(empty);
    return;
  }
  for (const component of selected.slice(0, 8)) {
    const tile = document.createElement('div');
    tile.className = 'обзор-сервис';
    const name = document.createElement('span');
    const state = document.createElement('strong');
    const [className, label] = обзорСтатусов[component.состояние] || обзорСтатусов.неизвестно;
    name.textContent = component.имя;
    state.textContent = label;
    state.className = className;
    tile.title = 'Последний локальный снимок; сетевое соединение не проверялось.';
    tile.append(name, state);
    overviewServices.append(tile);
  }
  if (selected.length > 8) {
    const more = document.createElement('p');
    more.textContent = `Других компонентов в снимке: ${selected.length - 8}.`;
    overviewServices.append(more);
  }
}
function renderOverviewWarnings(snapshot, finance, ordersAvailable, uncertainDeliveries) {
  overviewWarnings.replaceChildren();
  const warnings = [];
  const deliveryWarning = uncertainDeliveries > 0
    ? `Есть выдачи без подтверждения: ${uncertainDeliveries}.` : null;
  if (deliveryWarning) warnings.push(deliveryWarning);
  if (uncertainDeliveries === null) warnings.push('Число выдач без подтверждения неизвестно.');
  if (Number.isInteger(snapshot.ошибки) && snapshot.ошибки > 0) {
    warnings.push(`Ошибок в локальном снимке: ${snapshot.ошибки}.`);
  }
  const queue = snapshot.сводка_очереди;
  if (queue && Number.isInteger(queue.ручная_проверка) && queue.ручная_проверка > 0) {
    warnings.push(`В очереди Playerok ручная проверка: ${queue.ручная_проверка}.`);
  }
  if (Array.isArray(snapshot.компоненты)) {
    for (const component of snapshot.компоненты) {
      if (component?.состояние === 'ошибка' && typeof component.имя === 'string') {
        warnings.push(`${component.имя}: ошибка в локальном снимке.`);
      } else if (component?.состояние === 'предупреждение' && typeof component.имя === 'string') {
        warnings.push(`${component.имя}: состояние требует внимания.`);
      }
    }
  }
  if (finance === null) warnings.push('Финансовая сводка временно недоступна.');
  else if (finance.статус === 'нужна_проверка') warnings.push('Финансовые итоги требуют сверки.');
  if (!ordersAvailable) warnings.push('Снимки заказов временно недоступны.');
  if (warnings.length === 0) warnings.push('Критических проблем в доступном локальном снимке нет.');
  for (const warning of warnings.slice(0, 8)) {
    const item = document.createElement('li');
    item.textContent = warning;
    overviewWarnings.append(item);
  }
  renderNotificationCenter(warnings, deliveryWarning);
}
function renderNotificationCenter(warnings, deliveryWarning) {
  const actionable = warnings.filter((warning) =>
    warning !== 'Критических проблем в доступном локальном снимке нет.'
  ).slice(0, 8);
  notificationList.replaceChildren();
  for (const warning of actionable) {
    const item = document.createElement('li');
    if (warning === deliveryWarning) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = warning;
      button.setAttribute('aria-label', 'Открыть неподтверждённые выдачи');
      button.addEventListener('click', () => {
        setNotificationCenterOpen(false);
        openFilteredOrders('', 'delivery_uncertain');
        document.querySelector('#фильтр-состояния-заказов').focus();
      });
      item.append(button);
    } else {
      item.textContent = warning;
    }
    notificationList.append(item);
  }
  if (actionable.length === 0) {
    const empty = document.createElement('li');
    empty.textContent = 'Сейчас нет уведомлений, требующих внимания.';
    notificationList.append(empty);
  }
  notificationCount.textContent = String(actionable.length);
  notificationCount.hidden = actionable.length === 0;
  notificationButton.setAttribute('aria-label', actionable.length
    ? `Открыть уведомления, количество: ${actionable.length}`
    : 'Открыть уведомления');
}
function renderOverviewOrders(data) {
  overviewOrders.replaceChildren();
  const orders = Array.isArray(data?.заказы) ? data.заказы : [];
  for (const order of orders.slice(0, 5)) {
    if (!order || typeof order.площадка !== 'string' || typeof order.заказ_id !== 'string') continue;
    const row = document.createElement('tr');
    const fullStateLabel = orderStates[order.состояние] || 'Состояние не подтверждено';
    const overviewStateLabel = order.состояние === 'delivery_uncertain'
      ? 'Выдача не подтверждена'
      : fullStateLabel;
    const values = [
      order.площадка,
      order.заказ_id,
      overviewStateLabel,
      Number.isInteger(order.количество) ? String(order.количество) : '—',
    ];
    for (const [index, value] of values.entries()) {
      const cell = document.createElement('td');
      cell.textContent = value;
      if (index === 2 && value !== fullStateLabel) cell.title = fullStateLabel;
      row.append(cell);
    }
    overviewOrders.append(row);
  }
  overviewOrdersStatus.textContent = orders.length
    ? `Реестр и журналы площадок · показано заказов: ${overviewOrders.children.length}`
    : 'В доступных локальных снимках заказов нет.';
  return true;
}
function renderFinancialTrend(finance, period, container = overviewTrend) {
  container.replaceChildren();
  const status = document.createElement('p');
  status.className = 'обзор-не-live';
  if (period === 'all') {
    status.textContent = 'За период «Всё время» показаны сводные итоги. Чтобы увидеть динамику по дням, выберите 7, 30 или 90 дней и загрузите отчёт.';
    container.append(status);
    return;
  }
  if (finance?.статус === 'нужна_проверка') {
    status.textContent = finance.причина || 'Даты финансовых записей не подтверждены.';
    container.append(status);
    return;
  }
  const points = Array.isArray(finance?.динамика) ? finance.динамика : [];
  if (points.length === 0) {
    status.textContent = finance?.статус === 'пусто'
      ? 'За выбранный период подтверждённых финансовых записей нет.'
      : 'История по дням недоступна для этих данных.';
    container.append(status);
    return;
  }
  const isCalendarDate = value => {
    if (typeof value !== 'string' || !/^\\d{4}-\\d{2}-\\d{2}$/.test(value)) return false;
    const parsed = new Date(`${value}T00:00:00Z`);
    return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
  };
  const chartRows = points.map(point => {
    const revenueText = typeof point?.выручка === 'string' ? point.выручка : '';
    const profitText = typeof point?.прибыль === 'string' ? point.прибыль : '';
    const numberPattern = /^-?(?:0|[1-9]\\d*)(?:\\.\\d+)?$/;
    return {
      point,
      revenueText,
      profitText,
      revenue: numberPattern.test(revenueText) ? Number(revenueText) : NaN,
      profit: numberPattern.test(profitText) ? Number(profitText) : NaN
    };
  });
  const chartIsValid = chartRows.every(({ point, revenue, profit }) =>
    isCalendarDate(point?.дата)
    && Number.isFinite(revenue) && Number.isFinite(profit)
    && revenue >= 0
    && Math.abs(revenue) <= Number.MAX_SAFE_INTEGER
    && Math.abs(profit) <= Number.MAX_SAFE_INTEGER
  );
  if (!chartIsValid) {
    status.textContent = 'Дневная диаграмма недоступна: значения периода требуют сверки.';
    container.append(status);
    return;
  }

  const chartWidth = 760;
  const chartHeight = 170;
  const plot = { left: 58, right: 16, top: 18, bottom: 42 };
  const plotWidth = chartWidth - plot.left - plot.right;
  const plotHeight = chartHeight - plot.top - plot.bottom;
  const minimum = Math.min(0, ...chartRows.map(row => row.profit));
  const maximum = Math.max(0, ...chartRows.flatMap(row => [row.revenue, row.profit]));
  const span = maximum - minimum;
  if (!Number.isFinite(span)) {
    status.textContent = 'Дневная диаграмма недоступна: значения периода требуют сверки.';
    container.append(status);
    return;
  }
  const safeSpan = span || 1;
  const yFor = value => plot.top + ((maximum - value) / safeSpan) * plotHeight;
  const zeroY = yFor(0);
  const svgNamespace = 'http://www.w3.org/2000/svg';
  const createSvgElement = name => document.createElementNS(svgNamespace, name);
  const chartWrapper = document.createElement('div');
  chartWrapper.className = 'обзор-график';
  const svg = createSvgElement('svg');
  svg.setAttribute('viewBox', `0 0 ${chartWidth} ${chartHeight}`);
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', `Выручка и прибыль по дням (${formatFinanceCurrencySymbol(finance.валюта)})`);
  const title = createSvgElement('title');
  title.textContent = 'Подтверждённая выручка и прибыль по дням';
  const description = createSvgElement('desc');
  description.textContent = 'Оранжевые столбцы — выручка; зелёные и красные — прибыль и убыток.';
  svg.append(title, description);

  const formatter = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 0 });
  const dateFormatter = new Intl.DateTimeFormat('ru-RU', {
    day: 'numeric', month: 'short', timeZone: 'UTC'
  });
  const tickCount = span === 0 ? 0 : 4;
  for (let index = 0; index <= tickCount; index += 1) {
    const value = tickCount === 0 ? 0 : maximum - (span * index / tickCount);
    const y = yFor(value);
    const line = createSvgElement('line');
    line.setAttribute('class', value === 0 ? 'сетка ноль' : 'сетка');
    line.setAttribute('x1', String(plot.left));
    line.setAttribute('x2', String(chartWidth - plot.right));
    line.setAttribute('y1', String(y));
    line.setAttribute('y2', String(y));
    const label = createSvgElement('text');
    label.setAttribute('x', String(plot.left - 8));
    label.setAttribute('y', String(y + 4));
    label.setAttribute('text-anchor', 'end');
    label.textContent = formatter.format(value);
    svg.append(line, label);
  }

  const labelStep = Math.max(1, Math.ceil(chartRows.length / 7));
  const bucketWidth = plotWidth / chartRows.length;
  const barWidth = Math.min(14, Math.max(2, bucketWidth * 0.3));
  chartRows.forEach((row, index) => {
    const center = plot.left + bucketWidth * (index + 0.5);
    const group = createSvgElement('g');
    group.setAttribute('role', 'listitem');
    group.setAttribute('aria-label', `${row.point.дата}: выручка ${formatFinanceAmount(row.revenueText, finance.валюта)}, прибыль ${formatFinanceAmount(row.profitText, finance.валюта)}`);
    for (const [kind, value] of [['выручка', row.revenue], ['прибыль', row.profit]]) {
      const rect = createSvgElement('rect');
      const top = Math.min(zeroY, yFor(value));
      const height = Math.max(1, Math.abs(yFor(value) - zeroY));
      const profitClass = value > 0 ? 'положительная-прибыль'
        : value < 0 ? 'отрицательная-прибыль' : 'нулевая-прибыль';
      rect.setAttribute('class', kind === 'выручка' ? 'столбец-выручки' : `столбец-прибыли ${profitClass}`);
      rect.setAttribute('x', String(center + (kind === 'выручка' ? -barWidth - 1 : 1)));
      rect.setAttribute('y', String(top));
      rect.setAttribute('width', String(barWidth));
      rect.setAttribute('height', String(height));
      rect.setAttribute('rx', '2');
      const barTitle = createSvgElement('title');
      barTitle.textContent = `${row.point.дата}: ${kind} ${formatFinanceAmount(kind === 'выручка' ? row.revenueText : row.profitText, finance.валюта)}`;
      rect.append(barTitle);
      group.append(rect);
    }
    if (index % labelStep === 0 || index === chartRows.length - 1) {
      const dateLabel = createSvgElement('text');
      dateLabel.setAttribute('x', String(center));
      dateLabel.setAttribute('y', String(chartHeight - 14));
      dateLabel.setAttribute('text-anchor', 'middle');
      dateLabel.textContent = dateFormatter.format(new Date(`${row.point.дата}T00:00:00Z`));
      const dateTitle = createSvgElement('title');
      dateTitle.textContent = row.point.дата;
      dateLabel.append(dateTitle);
      group.append(dateLabel);
    }
    svg.append(group);
  });

  const legend = document.createElement('div');
  legend.className = 'обзор-график-легенда';
  for (const [label, markerClass] of [['Выручка', ''], ['Прибыль', 'легенда-прибыли']]) {
    const entry = document.createElement('span');
    const marker = document.createElement('i');
    if (markerClass) marker.className = markerClass;
    entry.append(marker, document.createTextNode(label));
    legend.append(entry);
  }
  chartWrapper.append(svg, legend);
  container.append(chartWrapper);

  const scroller = document.createElement('div');
  scroller.className = 'таблица-прокрутка таблица-прокрутка--динамика';
  const table = document.createElement('table');
  const head = document.createElement('thead');
  const headerRow = document.createElement('tr');
  for (const label of ['День (UTC)', 'Заказов', 'Выручка', 'Прибыль']) {
    const cell = document.createElement('th');
    cell.scope = 'col';
    cell.textContent = label;
    headerRow.append(cell);
  }
  head.append(headerRow);
  const body = document.createElement('tbody');
  for (const point of points) {
    if (typeof point?.дата !== 'string' || !/^\\d{4}-\\d{2}-\\d{2}$/.test(point.дата)) continue;
    const row = document.createElement('tr');
    for (const value of [point.дата, renderCount(point.заказов),
      formatFinanceAmount(point.выручка, finance.валюта), formatFinanceAmount(point.прибыль, finance.валюта)]) {
      const cell = document.createElement('td');
      cell.textContent = String(value);
      row.append(cell);
    }
    body.append(row);
  }
  table.append(head, body);
  scroller.append(table);
  const dailyDetails = document.createElement('details');
  dailyDetails.className = 'обзор-таблица-подробности';
  const dailySummary = document.createElement('summary');
  dailySummary.textContent = 'Подробности по дням';
  dailyDetails.append(dailySummary, scroller);
  container.append(dailyDetails);
}
function renderOverviewActivity(history) {
  const rows = history?.операции;
  overviewActivity.replaceChildren();
  if (!Array.isArray(rows) || rows.length > 3 || rows.some(row =>
    typeof row?.действие !== 'string' || !row.действие.trim()
    || typeof row.дата_время !== 'string' || !Number.isFinite(Date.parse(row.дата_время))
    || (row.количество != null && !Number.isSafeInteger(row.количество))
  )) {
    const unavailable = document.createElement('li');
    unavailable.textContent = 'История склада временно недоступна.';
    overviewActivity.append(unavailable);
    return;
  }
  if (!rows.length) {
    const empty = document.createElement('li');
    empty.textContent = 'В журнале пока нет операций склада.';
    overviewActivity.append(empty);
  }
  for (const row of rows.slice().reverse()) {
    const item = document.createElement('li');
    const action = document.createElement('strong');
    const time = document.createElement('time');
    action.textContent = row.действие;
    time.dateTime = row.дата_время;
    time.textContent = formatTimeUtc(row.дата_время) + ' UTC';
    item.append(action);
    if (row.количество != null) item.append(row.количество + ' шт.');
    item.append(time);
    overviewActivity.append(item);
  }
}
function renderOverviewNet(finance) {
  const expenses = finance?.расходы_магазина;
  const net = expenses?.чистая_прибыль_магазина;
  const confirmed = finance?.статус === 'готово' && expenses?.статус === 'готово'
    && typeof finance.валюта === 'string' && finance.валюта === expenses.валюта
    && typeof net === 'string' && /^-?[0-9]+(?:[.][0-9]+)?$/.test(net);
  overviewNet.textContent = confirmed ? formatFinanceAmount(net, finance.валюта) : 'Нет данных';
  overviewNetDetails.textContent = confirmed
    ? 'После возвратов и всех расходов'
    : 'Для расчёта нужны подтверждённые доходы и расходы в одной валюте.';
}
async function loadHomeOverview(context) {
  const {token, snapshot, orders} = context;
  const request = ++overviewRequest;
  renderAutomationQueue(snapshot);
  const period = overviewPeriod.value;
  const periodLabels = {
    all: 'всё время',
    '7d': 'последние 7 дней',
    '30d': 'последние 30 дней',
    '90d': 'последние 90 дней'
  };
  overviewPeriodStatus.textContent = `Период: ${periodLabels[period] || 'неизвестен'}.`;
  const queue = snapshot.сводка_очереди;
  overviewQueue.textContent = queue ? renderCount(queue.ручная_проверка) : '—';
  overviewQueue.parentElement.dataset.attention = String(queue?.ручная_проверка > 0);
  overviewQueueDetails.textContent = queue
    ? `Всего в очереди Playerok: ${renderCount(
      [queue.готово, queue.отложено, queue.обрабатывается, queue.ручная_проверка].every(Number.isInteger)
        ? queue.готово + queue.отложено + queue.обрабатывается + queue.ручная_проверка
        : null
    )}.`
    : 'Сводка очереди Playerok не подтверждена.';
  const warehouse = snapshot.сводка_склада_ядра;
  overviewWarehouse.textContent = warehouse ? renderCount(warehouse.доступно) : '—';
  overviewWarehouseDetails.textContent = warehouse
    ? `В резерве ${renderCount(warehouse.зарезервировано)} · на проверке ${renderCount(warehouse.ручная_проверка)}`
    : 'Остаток склада не подтверждён.';
  renderOverviewServices(snapshot);
  if (typeof snapshot.обновлено === 'string') {
    const formattedSnapshotTime = formatTimeUtc(snapshot.обновлено);
    const parsedSnapshotTime = new Date(snapshot.обновлено);
    const hasValidSnapshotTime = Number.isFinite(parsedSnapshotTime.getTime());
    overviewSnapshot.textContent = hasValidSnapshotTime
      ? `Снимок: ${formattedSnapshotTime} UTC`
      : `Снимок: ${snapshot.обновлено}`;
    overviewSnapshot.title = `Исходная дата снимка: ${snapshot.обновлено}`;
  } else {
    overviewSnapshot.textContent = 'Последний локальный снимок';
    overviewSnapshot.removeAttribute('title');
  }

  overviewFinance.textContent = overviewProfit.textContent = overviewNet.textContent = 'Загрузка…';
  overviewFinanceDetails.textContent = overviewProfitDetails.textContent = overviewNetDetails.textContent = '';
  overviewTrend.replaceChildren();
  const [finance, [orderSnapshot, coreOrderSummary]] = await Promise.all([
    получитьJsonТолькоЧтение(`/api/finance?period=${encodeURIComponent(period)}`, token),
    orders,
  ]);
  if (currentOverview !== context || request !== overviewRequest) return;
  renderOverviewNet(finance);
  const summaryKeys = ['в_работе', 'ручная_проверка', 'выдача_не_подтверждена'];
  const coreOrderSummaryAvailable = coreOrderSummary?.доступна === true && coreOrderSummary.источник === 'ядро'
    && summaryKeys.every((key) => Number.isSafeInteger(coreOrderSummary[key]) && coreOrderSummary[key] >= 0);
  overviewOrderTotal.textContent = coreOrderSummaryAvailable && Number.isSafeInteger(coreOrderSummary.всего)
    && coreOrderSummary.всего >= summaryKeys.reduce((sum, key) => sum + coreOrderSummary[key], 0)
    ? renderCount(coreOrderSummary.всего) : 'Неизвестно';
  for (const [index, key] of summaryKeys.entries()) {
    overviewCoreOrderMetrics[index].parentElement.dataset.attention = String(
      index !== 0 && coreOrderSummaryAvailable && coreOrderSummary[key] > 0
    );
  }
  if (coreOrderSummaryAvailable) {
    for (const [index, key] of summaryKeys.entries()) {
      overviewCoreOrderMetrics[index].textContent = renderCount(coreOrderSummary[key]);
      overviewCoreOrderMetricDetails[index].textContent = 'Только локальные заказы.';
    }
    overviewCoreOrders.textContent = 'Счётчики охватывают локально учтённые заказы. Журналы FunPay и Playerok показываются отдельно.';
  } else {
    for (let index = 0; index < overviewCoreOrderMetrics.length; index += 1) {
      overviewCoreOrderMetrics[index].textContent = 'Неизвестно';
      overviewCoreOrderMetricDetails[index].textContent = 'Данные временно недоступны; ноль не подтверждён.';
    }
    overviewCoreOrders.textContent = 'Сводка заказов временно недоступна; ноль не подтверждён. '
      + 'Заказы из площадок пока не включены.';
  }
  if (finance === null) {
    overviewFinance.textContent = 'Недоступно';
    overviewProfit.textContent = 'Недоступно';
    overviewFinanceDetails.textContent = 'Финансовая сводка не получена.';
    overviewProfitDetails.textContent = 'Попробуйте обновить панель позже.';
  } else if (finance.статус === 'готово' && typeof finance.валюта === 'string') {
    overviewFinance.textContent = formatFinanceAmount(finance.выручка, finance.валюта);
    overviewProfit.textContent = formatFinanceAmount(finance.прибыль, finance.валюта);
    overviewFinanceDetails.textContent = `Подтверждённых записей: ${renderCount(finance.заказов)}.`;
    overviewProfitDetails.textContent = `После себестоимости и комиссий · маржа ${formatPricingPercent(finance.маржа_процентов)}.`;
  } else if (finance.статус === 'пусто') {
    overviewFinance.textContent = 'Нет данных';
    overviewProfit.textContent = 'Нет данных';
    overviewFinanceDetails.textContent = 'Подтверждённых финансовых записей нет.';
    overviewProfitDetails.textContent = 'Итог не рассчитывался.';
  } else {
    overviewFinance.textContent = 'Нужна сверка';
    overviewProfit.textContent = 'Нужна сверка';
    overviewFinanceDetails.textContent = finance?.причина || 'Подтверждённые суммы недоступны.';
    overviewProfitDetails.textContent = 'Панель не показывает неподтверждённый итог.';
  }
  const ordersAvailable = orderSnapshot !== null && Array.isArray(orderSnapshot.заказы);
  if (ordersAvailable) renderOverviewOrders(orderSnapshot);
  else {
    overviewOrders.replaceChildren();
    overviewOrdersStatus.textContent = 'Снимки заказов временно недоступны.';
  }
  renderFinancialTrend(finance, period);
  renderOverviewWarnings(
    snapshot, finance, ordersAvailable,
    coreOrderSummaryAvailable ? coreOrderSummary.выдача_не_подтверждена : null
  );
}
overviewPeriod.addEventListener('change', () => {
  if (currentOverview) void loadHomeOverview(currentOverview);
});
const inventoryPageSize = 10;
let inventoryRows = [];
let inventoryPage = 1;
let inventoryLimitReached = false;
const orderPageSize = 10;
let orderRows = [];
let ordersRequestGeneration = 0;
let orderPage = 1;
let orderLimitReached = false;
const catalogPageSize = 10;
const catalogBatchSize = 100;
const catalogFilters = document.querySelector('#фильтры-каталога');
const catalogOverview = document.querySelector('#обзор-каталог .каталог-счётчики');
const catalogOverviewNote = document.querySelector('#обзор-каталог-пояснение');
let catalogActivity = 'all';
let catalogRequest = 0;
let catalogSearchTimer;
let catalogRows = [];
let catalogPage = 1;
let catalogTotal = 0;
let catalogOffset = 0;
const orderStates = {
  new: 'Новый', awaiting_payment: 'Ожидает оплаты', paid: 'Оплачен',
  processing: 'В обработке', reserved: 'Зарезервирован', sending: 'Выдаётся',
  delivered: 'Выдан', completed: 'Завершён', cancelled: 'Отменён',
  refunded: 'Возврат', manual_review: 'Ручная проверка',
  delivery_uncertain: 'Результат выдачи не подтверждён'
};
const orderSources = {
  sqlite_core: 'Локальный реестр',
  funpay_ledger: 'Журнал FunPay',
  playerok_ledger: 'Журнал Playerok',
  'sqlite_core+funpay_ledger': 'Локальный реестр + журнал FunPay',
  'sqlite_core+playerok_ledger': 'Локальный реестр + журнал Playerok'
};
const platformOrderStates = {
  unknown: 'Не подтверждено', paid: 'Оплачен', pending: 'Ожидает', sent: 'Отправлен',
  confirmed: 'Подтверждён', rolled_back: 'Отменён на площадке', problem: 'Проблема',
  problem_resolved: 'Проблема разрешена'
};
const fulfillmentOrderStates = {
  unknown: 'Не подтверждено', awaiting_input: 'Ожидает данные заказа',
  awaiting_trade_url: 'Ожидает ссылку обмена', manual_review: 'Ручная проверка',
  needs_review: 'Нужна сверка', awaiting_payment: 'Ожидает оплаты', sent: 'Отправлено',
  confirmed: 'Подтверждено', rolled_back: 'Откат выдачи', problem: 'Проблема',
  problem_resolved: 'Проблема разрешена', reserved: 'Зарезервировано', sending: 'Выдаётся',
  delivery_uncertain: 'Результат выдачи не подтверждён', completed: 'Завершён',
  delivered: 'Выдан', cancelled: 'Отменён', refunded: 'Возврат', refund_review: 'Сверка возврата',
  review: 'Ручная проверка', retry_required: 'Нужна повторная сверка',
  completion_review: 'Сверка завершения'
};
const recipientVerificationStates = {
  operator_attested: 'Ожидаемый профиль отмечен оператором',
  unverified: 'Ожидаемый профиль не подтверждён',
  mismatch_recorded: 'В журнале записано несовпадение получателя'
};

function renderOrdersPage() {
  const query = orderSearch.value.trim().toLocaleLowerCase('ru');
  const filtered = orderRows.filter(order => [
    orderSources[order.источник] || '', order.площадка, order.заказ_id, order.товар_id,
    orderStates[order.состояние] || order.состояние,
    platformOrderStates[order.состояние_площадки] || '',
    fulfillmentOrderStates[order.состояние_выдачи] || '', order.причина || '',
    recipientVerificationStates[order.проверка_получателя] || ''
  ].join(' ').toLocaleLowerCase('ru').includes(query));
  const pageCount = Math.max(1, Math.ceil(filtered.length / orderPageSize));
  orderPage = Math.min(orderPage, pageCount);
  const first = (orderPage - 1) * orderPageSize;
  ordersBody.replaceChildren();
  for (const order of filtered.slice(first, first + orderPageSize)) {
    const row = document.createElement('tr');
    const orderCell = document.createElement('td');
    orderCell.dataset.label = 'Заказ';
    const orderSummary = document.createElement('div');
    orderSummary.className = 'ячейка-заказа';
    const source = document.createElement('small');
    source.textContent = `${orderSources[order.источник] || 'Источник не подтверждён'} · ${order.площадка}`;
    const orderId = document.createElement('strong');
    orderId.textContent = order.заказ_id;
    orderSummary.append(source, orderId);
    if (Number.isSafeInteger(order.обновлено) && order.обновлено > 0) {
      const date = new Date(order.обновлено * 1000);
      if (Number.isFinite(date.getTime())) {
        const updated = document.createElement('small');
        const time = document.createElement('time');
        time.dateTime = date.toISOString();
        time.textContent = `${formatTimeUtc(time.dateTime)} UTC`;
        updated.append('Обновлено: ', time);
        orderSummary.append(updated);
      }
    }
    orderCell.append(orderSummary);

    const productCell = document.createElement('td');
    productCell.dataset.label = 'Товар';
    const productSummary = document.createElement('div');
    productSummary.className = 'ячейка-товара';
    const productId = document.createElement('strong');
    productId.textContent = order.товар_id || 'Товар не сопоставлен';
    const quantity = document.createElement('small');
    quantity.textContent = Number.isInteger(order.количество)
      ? `${order.количество} шт.`
      : 'Количество не подтверждено';
    productSummary.append(productId, quantity);
    productCell.append(productSummary);

    const stateCell = document.createElement('td');
    stateCell.dataset.label = 'Состояние';
    const stateSummary = document.createElement('div');
    stateSummary.className = 'ячейка-состояния';
    const state = document.createElement('span');
    state.className = 'метка-состояния-заказа';
    state.textContent = orderStates[order.состояние] || 'Состояние неизвестно';
    const platformState = document.createElement('small');
    platformState.textContent = `Площадка: ${platformOrderStates[order.состояние_площадки] || 'не подтверждено'}`;
    const deliveryState = document.createElement('small');
    deliveryState.textContent = `Выдача: ${fulfillmentOrderStates[order.состояние_выдачи] || 'не подтверждена'}`;
    stateSummary.append(state, platformState, deliveryState);
    stateCell.append(stateSummary);

    const reviewCell = document.createElement('td');
    reviewCell.dataset.label = 'Проверка';
    const reviewSummary = document.createElement('div');
    reviewSummary.className = 'ячейка-проверки';
    const reason = document.createElement('span');
    reason.textContent = order.причина || (order.состояние === 'manual_review' || order.состояние === 'delivery_uncertain'
      ? 'Причина ручной проверки в журнале не сохранена' : 'Причина не указана');
    reviewSummary.append(reason);
    const recipientStatus = recipientVerificationStates[order.проверка_получателя];
    if (recipientStatus) {
      const recipientNote = document.createElement('small');
      recipientNote.className = 'проверка-получателя-заказа';
      recipientNote.textContent = recipientStatus;
      reviewSummary.append(recipientNote);
    }
    const historyButton = document.createElement('button');
    historyButton.type = 'button';
    historyButton.textContent = 'История заказа';
    historyButton.setAttribute('aria-label', `История заказа ${order.заказ_id}`);
    historyButton.setAttribute('aria-expanded', 'false');
    historyButton.addEventListener('click', async () => {
      const currentDetails = row.nextElementSibling;
      if (currentDetails?.classList.contains('строка-истории-заказа')) {
        const same = currentDetails.dataset.detail === 'history';
        currentDetails.remove();
        historyButton.setAttribute('aria-expanded', 'false');
        planButton.setAttribute('aria-expanded', 'false');
        if (same) return;
      }
      const detailRow = document.createElement('tr');
      detailRow.className = 'строка-истории-заказа';
      detailRow.dataset.detail = 'history';
      const detailCell = document.createElement('td');
      detailCell.colSpan = 4;
      const content = document.createElement('div');
      content.textContent = 'Загружаю историю операций…';
      detailCell.append(content);
      detailRow.append(detailCell);
      row.after(detailRow);
      historyButton.setAttribute('aria-expanded', 'true');
      const params = new URLSearchParams({
        platform: order.площадка, order_id: order.заказ_id, limit: '50'
      });
      try {
        const response = await fetch(`/api/orders/history?${params}`, {
          headers: { Authorization: `Bearer ${tokenInput.value.trim()}` },
          cache: 'no-store'
        });
        if (!response.ok) {
          content.textContent = 'История операций временно недоступна.';
          return;
        }
        const data = await response.json();
        if (!data.доступна) {
          content.textContent = 'Локальная история торгового ядра недоступна.';
          return;
        }
        if (!Array.isArray(data.история) || data.история.length === 0) {
          content.textContent = 'Сохранённых событий торгового ядра для этого заказа нет.';
          return;
        }
        const list = document.createElement('ul');
        for (const event of data.история) {
          const item = document.createElement('li');
          const action = document.createElement('span');
          action.textContent = event.действие;
          const timestamp = document.createElement('small');
          const parsed = new Date(event.дата_время);
          timestamp.textContent = Number.isNaN(parsed.getTime())
            ? 'Время не подтверждено'
            : parsed.toLocaleString('ru-RU');
          item.append(action, timestamp);
          list.append(item);
        }
        content.replaceChildren(list);
      } catch (_error) {
        content.textContent = 'История операций временно недоступна.';
      }
    });
    reviewSummary.append(historyButton);
    const planButton = document.createElement('button');
    planButton.type = 'button';
    planButton.textContent = 'План выдачи';
    planButton.setAttribute('aria-label', `План выдачи заказа ${order.заказ_id}`);
    planButton.setAttribute('aria-expanded', 'false');
    planButton.addEventListener('click', async () => {
      const current = row.nextElementSibling;
      if (current?.classList.contains('строка-истории-заказа')) {
        const same = current.dataset.detail === 'plan';
        current.remove();
        historyButton.setAttribute('aria-expanded', 'false');
        planButton.setAttribute('aria-expanded', 'false');
        if (same) return;
      }
      const detail = document.createElement('tr');
      detail.className = 'строка-истории-заказа';
      detail.dataset.detail = 'plan';
      const cell = document.createElement('td');
      cell.colSpan = 4;
      cell.textContent = 'Проверяю локальный план выдачи…';
      detail.append(cell);
      row.after(detail);
      planButton.setAttribute('aria-expanded', 'true');
      const params = new URLSearchParams({platform: order.площадка, order_id: order.заказ_id});
      try {
        const response = await fetch(`/api/orders/delivery-plan?${params}`, {
          headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache: 'no-store'
        });
        if (!response.ok) throw new Error('unavailable');
        const data = await response.json();
        if (!data.доступен) {
          cell.textContent = data.причина || 'План выдачи недоступен.';
          return;
        }
        const labels = {steam_trade: 'Обмен Steam', key: 'Цифровой ключ',
          digital_material: 'Цифровой материал', instructions: 'Инструкции',
          supplier_api: 'API поставщика', manual: 'Вручную'};
        const card = document.createElement('div');
        card.className = 'карточка-плана-выдачи';
        const title = document.createElement('strong');
        title.textContent = 'План выдачи';
        const metrics = document.createElement('dl');
        for (const [label, value] of [
          ['Способ', labels[data.способ] || 'Неизвестен'],
          ['Количество', data.количество],
          ['Единиц на товар', data.единиц_на_товар],
          ['Ревизия оплаты', data.ревизия_снимка]
        ]) {
          const group = document.createElement('div');
          const term = document.createElement('dt');
          const description = document.createElement('dd');
          term.textContent = label;
          description.textContent = String(value);
          group.append(term, description);
          metrics.append(group);
        }
        const note = document.createElement('small');
        note.textContent = data.требует_оператора ? 'Требуется оператор. Выдача не запускается.' : 'Только просмотр. Выдача не запускается.';
        card.append(title, metrics, note);
        cell.replaceChildren(card);
      } catch (_error) {
        cell.textContent = 'План выдачи временно недоступен.';
      }
    });
    reviewSummary.append(planButton);

    if (['funpay', 'funpay (демо)'].includes(order.площадка.toLocaleLowerCase('ru-RU')) && /^[A-Z0-9]{4,24}$/.test(order.заказ_id)) {
      const candidateButton = document.createElement('button');
      candidateButton.type = 'button';
      candidateButton.textContent = 'Кандидат FunPay';
      candidateButton.setAttribute('aria-label', `Проверить кандидата для заказа ${order.заказ_id}`);
      candidateButton.addEventListener('click', () => {
        activateDashboardPage('раздел-funpay', true);
        const input = document.querySelector('#номер-кандидата-funpay');
        input.value = order.заказ_id;
        resetFunPayCandidate('Номер выбран. Запустите проверку локальных источников.');
        input.focus({preventScroll: true});
        input.scrollIntoView({block: 'nearest'});
      });
      reviewSummary.append(candidateButton);
    }
    const digitalPlatform = ['funpay', 'funpay (демо)'].includes(order.площадка.toLocaleLowerCase('ru-RU'))
      && /^[A-Z0-9]{4,24}$/.test(order.заказ_id) ? 'FunPay'
      : ['playerok', 'playerok (демо)'].includes(order.площадка.toLocaleLowerCase('ru-RU'))
        && /^[A-Za-z0-9._-]{1,128}$/.test(order.заказ_id) ? 'Playerok' : null;
    if (digitalPlatform) {
      const digitalButton = document.createElement('button');
      digitalButton.type = 'button';
      digitalButton.textContent = 'Цифровая проверка';
      digitalButton.setAttribute('aria-label', 'Открыть цифровую проверку заказа ' + order.заказ_id);
      digitalButton.addEventListener('click', () => selectDigitalOrder(digitalPlatform, order.заказ_id));
      reviewSummary.append(digitalButton);
    }
    reviewCell.append(reviewSummary);
    row.append(orderCell, productCell, stateCell, reviewCell);
    ordersBody.append(row);
  }
  orderPageLabel.textContent = `Страница ${orderPage} из ${pageCount}`;
  orderPrevious.disabled = orderPage <= 1;
  orderNext.disabled = orderPage >= pageCount;
  const limitNote = orderLimitReached ? ' Поиск действует среди первых 100 загруженных снимков.' : '';
  ordersStatus.textContent = filtered.length
    ? `Найдено заказов: ${filtered.length}; страница ${orderPage} из ${pageCount}.${limitNote}`
    : query ? `Совпадений по запросу нет.${limitNote}` : 'Заказы по заданным фильтрам не найдены.';
}

async function loadOrders(exactOrderId = '') {
  const generation = ++ordersRequestGeneration;
  const token = tokenInput.value.trim();
  const params = new URLSearchParams({ limit: '100' });
  const platform = document.querySelector('#фильтр-площадки-заказов').value.trim();
  const state = document.querySelector('#фильтр-состояния-заказов').value;
  if (platform) params.set('platform', platform);
  if (state) params.set('state', state);
  if (exactOrderId) params.set('order_id', exactOrderId);
  ordersStatus.textContent = 'Загружаю заказы из локальных источников…';
  try {
    const response = await fetch(`/api/orders?${params}`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (generation !== ordersRequestGeneration) return;
    if (!response.ok) {
      orderRows = [];
      orderLimitReached = false;
      ordersBody.replaceChildren();
      orderPrevious.disabled = true;
      orderNext.disabled = true;
      orderPageLabel.textContent = 'Страница 1 из 1';
      ordersStatus.textContent = response.status === 401
        ? 'Токен не принят. Проверьте значение и повторите запрос.'
        : 'Список заказов временно недоступен.';
      return;
    }
    const data = await response.json();
    if (generation !== ordersRequestGeneration) return;
    orderRows = data.заказы;
    orderLimitReached = data.заказы.length === data.лимит;
    orderPage = 1;
    renderOrdersPage();
  } catch {
    if (generation !== ordersRequestGeneration) return;
    orderRows = [];
    orderLimitReached = false;
    ordersBody.replaceChildren();
    orderPrevious.disabled = true;
    orderNext.disabled = true;
    orderPageLabel.textContent = 'Страница 1 из 1';
    ordersStatus.textContent = 'Не удалось получить список заказов.';
  }
}
ordersButton.addEventListener('click', () => loadOrders());
document.querySelector('#найти-заказ-по-номеру').addEventListener('click', () => {
  const exactOrderId = orderSearch.value.trim();
  if (exactOrderId) {
    loadOrders(exactOrderId);
  } else {
    ordersStatus.textContent = 'Введите точный ID заказа.';
    orderSearch.focus();
  }
});

function openFilteredOrders(platform, state) {
  document.querySelector('#фильтр-площадки-заказов').value = platform;
  document.querySelector('#фильтр-состояния-заказов').value = state;
  orderSearch.value = '';
  activateDashboardPage('раздел-заказы', true);
  ordersButton.click();
}
document.querySelector('#показать-заказы-funpay').addEventListener('click', () => openFilteredOrders('FunPay', ''));
document.querySelector('#показать-проверку-funpay').addEventListener('click', () => openFilteredOrders('FunPay', 'manual_review'));
document.querySelector('#показать-проверку-playerok').addEventListener('click', () => openFilteredOrders('Playerok', 'manual_review'));
for (const shortcut of document.querySelectorAll('.обзор-переход')) {
  shortcut.addEventListener('click', () => {
    openFilteredOrders('', shortcut.dataset.orderState);
    document.querySelector('#фильтр-состояния-заказов').focus();
  });
}
document.querySelector('#проверить-остановку').addEventListener('click', async () => {
  const status = document.querySelector('#статус-остановки');
  try {
    const response = await fetch('/api/automation/stop-status', {
      headers: {Authorization:'Bearer ' + tokenInput.value.trim()}, cache:'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    if (typeof data.активна !== 'boolean') throw new Error('invalid');
    status.textContent = data.активна ? 'Остановка активна или источник недоступен. Отправки заблокированы.' :
      'Предохранитель не активен. Остальные проверки выдачи сохраняются.';
  } catch (_) {
    status.textContent = 'Состояние предохранителя не подтверждено.';
  }
});
let candidateRequest = 0;
function resetFunPayCandidate(message) {
  candidateRequest += 1;
  document.querySelector('#проверить-кандидата-funpay').disabled = false;
  document.querySelector('#статус-кандидата-funpay').textContent = message;
}
document.querySelector('#номер-кандидата-funpay').addEventListener('input', () => {
  resetFunPayCandidate('Номер изменён. Запустите проверку локальных источников.');
});
const funPayCandidateReasons = {
  ledger_missing: 'Заказ отсутствует в локальном журнале или найден неоднозначно.',
  event_missing: 'В журнале Cardinal нет события для заказа.',
  source_invalid: 'Данные события не прошли проверку.',
  order_mismatch: 'Номер события не совпадает с заказом.',
  lot_ambiguous: 'Лот не определён однозначно.',
  order_not_pending: 'Состояние заказа не допускает предпросмотр.',
  order_requires_review: 'Заказ требует отдельной ручной проверки.',
  delivery_exists: 'У заказа уже есть резерв или попытка выдачи.',
  quantity_invalid: 'Количество наборов в заказе некорректно.',
  product_missing: 'В каталоге нет товара с этим лотом.',
  product_conflict: 'Один лот указан у нескольких товаров.',
  quantity_mismatch: 'Количество наборов не совпадает с каталогом.',
  product_invalid: 'У товара отсутствует корректный идентификатор.'
};
document.querySelector('#проверить-кандидата-funpay').addEventListener('click', async () => {
  const input = document.querySelector('#номер-кандидата-funpay');
  const status = document.querySelector('#статус-кандидата-funpay');
  const button = document.querySelector('#проверить-кандидата-funpay');
  const number = input.value.trim().toUpperCase();
  const request = ++candidateRequest;
  if (!/^[A-Z0-9]{4,24}$/.test(number)) {
    status.textContent = 'Введите от 4 до 24 латинских букв или цифр.';
    return;
  }
  button.disabled = true;
  status.textContent = 'Проверяю локальные источники…';
  try {
    const response = await fetch('/api/funpay/candidate/' + number, {
      headers: {Authorization:'Bearer ' + tokenInput.value.trim()}, cache:'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    if (request !== candidateRequest) return;
    if (data.статус === 'кандидат' && typeof data.товар_id === 'string' &&
        data.товар_id.length <= 256 && [1, 5].includes(data.наборов)) {
      status.textContent = 'Кандидат: ' + data.товар_id + ', наборов: ' + data.наборов +
        '. Привязка не подтверждена. Требуется ручная сверка.';
    } else {
      const reason = typeof data.причина === 'string' &&
        Object.prototype.hasOwnProperty.call(funPayCandidateReasons, data.причина)
        ? funPayCandidateReasons[data.причина] : '';
      status.textContent = 'Уникальный кандидат не подтверждён.' + (reason ? ' ' + reason : '');
    }
  } catch (_) {
    if (request === candidateRequest) status.textContent = 'Локальные источники недоступны. Проверьте журнал и каталог.';
  } finally {
    if (request === candidateRequest) button.disabled = false;
  }
});
document.querySelectorAll('[data-неподтверждённая-выдача]').forEach(button => {
  button.addEventListener('click', () => {
    openFilteredOrders(button.getAttribute('data-неподтверждённая-выдача'), 'delivery_uncertain');
  });
});

orderSearch.addEventListener('input', () => {
  orderPage = 1;
  renderOrdersPage();
});

orderPrevious.addEventListener('click', () => {
  orderPage = Math.max(1, orderPage - 1);
  renderOrdersPage();
});

orderNext.addEventListener('click', () => {
  orderPage += 1;
  renderOrdersPage();
});

const listingButton = document.querySelector('#загрузить-лоты');
const listingStatus = document.querySelector('#статус-лотов');
const listingPlatform = document.querySelector('#площадка-лота');
const listingSearch = document.querySelector('#поиск-лотов');
const listingBody = document.querySelector('#строки-лотов');
const listingPrevious = document.querySelector('#лоты-назад');
const listingNext = document.querySelector('#лоты-вперёд');
const listingPageLabel = document.querySelector('#страница-лотов');
const listingPageSize = 25;
let listingRequest = 0;
let listingOffset = 0;
let listingQuery = '';

function renderListingBindings(snapshot) {
  const rows = snapshot.привязки;
  listingBody.replaceChildren();
  for (const binding of rows) {
    const row = listingBody.insertRow();
    for (const value of [
      binding.площадка, binding.лот_id, `${binding.название} (${binding.товар_id})`,
      binding.единиц != null ? `${binding.единиц} ед.` : `${binding.комплектов} наборов`
    ]) {
      row.insertCell().textContent = String(value);
    }
  }
  listingStatus.textContent = rows.length
    ? `Привязки ${listingOffset + 1}–${listingOffset + rows.length} из ${snapshot.всего}.`
    : 'На этой странице привязок нет.';
  listingPageLabel.textContent = `Страница ${Math.floor(listingOffset / listingPageSize) + 1}`;
  listingPrevious.disabled = listingOffset === 0;
  listingNext.disabled = !snapshot.обрезано;
}

async function loadListingBindings(offset = 0) {
  const request = ++listingRequest;
  listingButton.disabled = true;
  listingPrevious.disabled = true;
  listingNext.disabled = true;
  listingBody.replaceChildren();
  listingStatus.textContent = 'Загружаю привязки…';
  const params = new URLSearchParams({limit: String(listingPageSize), offset: String(offset)});
  if (listingPlatform.value) params.set('platform', listingPlatform.value);
  if (listingQuery) params.set('q', listingQuery);
  try {
    const response = await fetch(`/api/catalog/bindings?${params}`, {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`},
      cache: 'no-store'
    });
    if (request !== listingRequest) return;
    if (!response.ok) {
      listingStatus.textContent = response.status === 401
        ? 'Для загрузки привязок требуется вход в панель.'
        : 'Локальные привязки временно недоступны.';
      return;
    }
    const snapshot = await response.json();
    if (request === listingRequest) {
      listingOffset = offset;
      renderListingBindings(snapshot);
    }
  } catch {
    if (request === listingRequest) listingStatus.textContent = 'Не удалось загрузить локальные привязки.';
  } finally {
    if (request === listingRequest) listingButton.disabled = false;
  }
}
listingPlatform.addEventListener('change', () => {
  if (listingRequest > 0) loadListingBindings();
});
document.querySelector('#форма-фильтров-лотов').addEventListener('submit', event => {
  event.preventDefault();
  listingQuery = listingSearch.value.trim();
  loadListingBindings();
});
listingPrevious.addEventListener('click', () => loadListingBindings(listingOffset - listingPageSize));
listingNext.addEventListener('click', () => loadListingBindings(listingOffset + listingPageSize));

const activityForm = document.querySelector('#форма-активности-товара');
const activityProduct = document.querySelector('#активность-товар');
const activitySelect = document.querySelector('#активность-статус');
const activityConfirm = document.querySelector('#активность-подтверждение');
const activitySave = document.querySelector('#активность-сохранить');
const activityLoad = document.querySelector('#активность-загрузить');
const activityStatus = document.querySelector('#активность-результат');
let activitySnapshot = null;
let activityPending = false;
function activityControls() {
  const ready = Boolean(activitySnapshot) && !activityPending;
  activitySelect.disabled = activityConfirm.disabled = !ready;
  activitySave.disabled = !ready || !activitySelect.value || !activityConfirm.checked ||
    (activitySelect.value === 'active') === activitySnapshot?.активен;
  activityProduct.disabled = activityPending;
  activityLoad.disabled = activityPending || !activityProduct.value.trim();
}
function resetActivity() {
  activitySnapshot = null;
  activitySelect.value = '';
  activityConfirm.checked = false;
  activityControls();
}
async function activityApi(data) {
  const response = await fetch('/api/catalog/activity-editor', {
    method:'POST', cache:'no-store',
    headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
    body:JSON.stringify(data)
  });
  if (!response.ok) {
    const messages = {400:'Проверьте ID товара и выбранный статус.', 401:'Требуется вход в панель.',
      409:'Каталог изменился. Загрузите товар заново.', 423:'Хранилище занято. Остановите торговый сервис штатным способом.',
      503:'Каталог временно недоступен.'};
    throw new Error(messages[response.status] || 'Не удалось обработать запрос.');
  }
  return response.json();
}
function applyActivity(result) {
  if (typeof result.версия !== 'string' || typeof result.товар_id !== 'string' ||
      ![true, false, null].includes(result.активен)) throw new Error('Некорректный ответ редактора.');
  activitySnapshot = result;
  activitySelect.value = result.активен === true ? 'active' : result.активен === false ? 'inactive' : '';
  activityConfirm.checked = false;
  activityStatus.textContent = result.название + ' · ' +
    (result.активен === true ? 'Активен.' : result.активен === false ? 'Неактивен.' : 'Отметка отсутствует.');
}
activityProduct.addEventListener('input', () => {
  resetActivity();
  activityStatus.textContent = 'Загрузите выбранный товар.';
});
activitySelect.addEventListener('change', () => { activityConfirm.checked = false; activityControls(); });
activityConfirm.addEventListener('change', activityControls);
activityForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (activityPending || !activityProduct.value.trim()) return;
  resetActivity();
  activityPending = true; activityControls();
  activityStatus.textContent = 'Проверяю товар…';
  try {
    applyActivity(await activityApi({действие:'read', товар_id:activityProduct.value.trim()}));
  } catch (error) { activityStatus.textContent = error.message; }
  finally { activityPending = false; activityControls(); }
});
activitySave.addEventListener('click', async () => {
  if (!activitySnapshot || activityPending || !activityConfirm.checked || !activitySelect.value) return;
  const data = {действие:'save', товар_id:activitySnapshot.товар_id, версия:activitySnapshot.версия,
    активен:activitySelect.value === 'active', подтверждение:true};
  activityPending = true; activityControls();
  try {
    applyActivity(await activityApi(data));
    activityStatus.textContent += ' Локальная отметка сохранена.';
    void loadCatalog(catalogPage);
  } catch (error) {
    resetActivity();
    activityStatus.textContent = error.message + ' Загрузите товар заново.';
  } finally { activityPending = false; activityControls(); }
});
activityControls();

const bindingEditor = document.querySelector('#редактор-привязок');
const bindingProduct = document.querySelector('#редактор-товар');
const bindingPlatform = document.querySelector('#редактор-площадка');
const bindingListing = document.querySelector('#редактор-лот');
const bindingUnits = document.querySelector('#редактор-единиц');
const bindingConfirm = document.querySelector('#редактор-подтверждение');
const bindingSave = document.querySelector('#редактор-сохранить');
const bindingRemove = document.querySelector('#редактор-удалить');
const bindingLoad = document.querySelector('#редактор-загрузить');
const bindingStatus = document.querySelector('#редактор-статус');
let bindingSnapshot = null;
let bindingRequest = 0;
let bindingSearchRequest = 0;
let bindingSearchTimer;
let bindingPending = false;
function bindingControls() {
  const ready = Boolean(bindingSnapshot) && !bindingPending;
  bindingListing.disabled = bindingUnits.disabled = bindingConfirm.disabled = !ready;
  bindingSave.disabled = !ready || !bindingConfirm.checked || !bindingListing.value.trim() ||
    !bindingUnits.value || !bindingUnits.validity.valid;
  bindingRemove.disabled = !ready || !bindingConfirm.checked || !bindingSnapshot?.лот_id;
  bindingLoad.disabled = bindingProduct.value.trim() === '' || bindingPending;
  bindingProduct.disabled = bindingPlatform.disabled = bindingPending;
}
function resetBinding() {
  ++bindingRequest;
  bindingSnapshot = null;
  bindingConfirm.checked = false;
  bindingListing.value = bindingUnits.value = '';
  bindingControls();
}
async function bindingApi(data) {
  const response = await fetch('/api/catalog/digital-binding-editor', {
    method:'POST', cache:'no-store',
    headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
    body:JSON.stringify(data)
  });
  if (!response.ok) {
    const messages = {400:'Проверьте товар, ID лота и количество. Товар должен быть активным цифровым товаром.',
      401:'Для работы с привязками требуется вход в панель.',
      409:'Каталог изменился. Загрузите привязку заново.',
      423:'Хранилище занято. Остановите торговый сервис штатным способом.',
      503:'Редактор или каталог временно недоступен.'};
    throw new Error(messages[response.status] || 'Не удалось обработать запрос.');
  }
  return response.json();
}
function applyBinding(result) {
  if (typeof result.версия !== 'string' || typeof result.товар_id !== 'string') throw new Error('Некорректный ответ редактора.');
  bindingSnapshot = result;
  bindingListing.value = result.лот_id || '';
  bindingUnits.value = result.единиц || (result.наборов ? '' : 1);
  bindingConfirm.checked = false;
  bindingStatus.textContent = result.название + ' · ' + (result.лот_id ? 'Локальная привязка загружена.' : 'Привязка отсутствует.');
  if (result.наборов) bindingStatus.textContent += ' Прежняя привязка задаёт число наборов. Для замены укажите число цифровых единиц.';
}
async function searchBindingProducts() {
  const request = ++bindingSearchRequest;
  const query = bindingProduct.value.trim();
  try {
    const params = new URLSearchParams({limit:'100', activity:'active'});
    if (query) params.set('q', query);
    const response = await fetch('/api/catalog?' + params, {
      headers:{Authorization:'Bearer ' + tokenInput.value.trim()}, cache:'no-store'
    });
    if (!response.ok) return;
    const result = await response.json();
    if (request !== bindingSearchRequest || !Array.isArray(result.товары)) return;
    const list = document.querySelector('#редактор-товары');
    list.replaceChildren();
    for (const product of result.товары) {
      const option = document.createElement('option');
      option.value = product.товар_id;
      option.label = product.название;
      list.append(option);
    }
  } catch { /* Поиск необязателен, точный ID можно ввести вручную. */ }
}
bindingProduct.addEventListener('focus', () => void searchBindingProducts());
bindingProduct.addEventListener('input', () => {
  resetBinding();
  bindingStatus.textContent = 'Загрузите привязку выбранного товара.';
  ++bindingSearchRequest;
  clearTimeout(bindingSearchTimer);
  bindingSearchTimer = setTimeout(searchBindingProducts, 200);
});
bindingPlatform.addEventListener('change', () => {
  resetBinding();
  bindingStatus.textContent = 'Загрузите привязку выбранной площадки.';
});
for (const field of [bindingListing, bindingUnits]) field.addEventListener('input', () => {
  bindingConfirm.checked = false;
  bindingControls();
});
bindingConfirm.addEventListener('change', bindingControls);
bindingEditor.addEventListener('submit', async event => {
  event.preventDefault();
  if (bindingPending || !bindingProduct.value.trim()) return;
  const request = ++bindingRequest;
  bindingSnapshot = null;
  bindingPending = true;
  bindingControls();
  bindingStatus.textContent = 'Загружаю привязку…';
  try {
    const result = await bindingApi({действие:'read', площадка:bindingPlatform.value, товар_id:bindingProduct.value.trim()});
    if (request === bindingRequest) applyBinding(result);
  } catch (error) {
    if (request === bindingRequest) bindingStatus.textContent = error.message;
  } finally { bindingPending = false; bindingControls(); }
});
async function changeBinding(action) {
  if (!bindingSnapshot || !bindingConfirm.checked || bindingPending) return;
  const data = {действие:action, площадка:bindingPlatform.value, товар_id:bindingSnapshot.товар_id,
    версия:bindingSnapshot.версия, подтверждение:true};
  if (action === 'save') {
    data.лот_id = bindingListing.value.trim();
    data.единиц = Number(bindingUnits.value);
  }
  bindingPending = true;
  bindingControls();
  try {
    const result = await bindingApi(data);
    applyBinding(result);
    bindingStatus.textContent += action === 'save' ? ' Локальная привязка сохранена.' : ' Локальная привязка удалена.';
  } catch (error) {
    resetBinding();
    bindingStatus.textContent = error.message + ' Загрузите привязку заново.';
  } finally { bindingPending = false; bindingControls(); }
}
bindingSave.addEventListener('click', () => void changeBinding('save'));
bindingRemove.addEventListener('click', () => void changeBinding('remove'));
bindingControls();

const digitalOrderForm = document.querySelector('#цифровая-проверка-заказа');
const digitalOrderStatus = document.querySelector('#цифровой-заказ-статус');
let digitalOrderRequest = 0;
const funpayOrderButton = document.querySelector('#сверить-заказ-funpay');
const playerokDealButton = document.querySelector('#сверить-сделку-playerok');
function updatePlayerokDealButton() {
  funpayOrderButton.disabled = document.querySelector('#цифровой-заказ-площадка').value !== 'FunPay'
    || !/^[A-Z0-9]{4,24}$/.test(document.querySelector('#цифровой-заказ-id').value.trim());
  playerokDealButton.disabled = document.querySelector('#цифровой-заказ-площадка').value !== 'Playerok'
    || !/^[A-Za-z0-9._-]{1,128}$/.test(document.querySelector('#цифровой-заказ-id').value.trim());
}
funpayOrderButton.addEventListener('click', async () => {
  const orderId = document.querySelector('#цифровой-заказ-id').value.trim();
  if (document.querySelector('#цифровой-заказ-площадка').value !== 'FunPay' || !/^[A-Z0-9]{4,24}$/.test(orderId)) return;
  const request = ++digitalOrderRequest;
  funpayOrderButton.disabled = true;
  digitalOrderStatus.textContent = 'Сверяю заказ с FunPay в режиме чтения…';
  try {
    const response = await fetch('/api/funpay/order-review?' + new URLSearchParams({order_id:orderId}), {
      headers:{Authorization:'Bearer ' + tokenInput.value.trim()}, cache:'no-store'
    });
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (request === digitalOrderRequest) digitalOrderStatus.textContent = data.статус || 'Сверка недоступна.';
  } catch {
    if (request === digitalOrderRequest) digitalOrderStatus.textContent = 'Сверка FunPay недоступна. Проверьте подключение.';
  } finally {
    if (request === digitalOrderRequest) updatePlayerokDealButton();
  }
});
playerokDealButton.addEventListener('click', async () => {
  const orderId = document.querySelector('#цифровой-заказ-id').value.trim();
  if (document.querySelector('#цифровой-заказ-площадка').value !== 'Playerok' || !/^[A-Za-z0-9._-]{1,128}$/.test(orderId)) return;
  const request = ++digitalOrderRequest;
  playerokDealButton.disabled = true;
  digitalOrderStatus.textContent = 'Сверяю сделку с Playerok в режиме чтения…';
  try {
    const response = await fetch('/api/playerok/deal-review?' + new URLSearchParams({order_id:orderId}), {
      headers:{Authorization:'Bearer ' + tokenInput.value.trim()}, cache:'no-store'
    });
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (request === digitalOrderRequest) digitalOrderStatus.textContent = data.статус || 'Сверка недоступна.';
  } catch {
    if (request === digitalOrderRequest) digitalOrderStatus.textContent = 'Сверка Playerok недоступна. Проверьте настройку SDK и подключения.';
  } finally {
    if (request === digitalOrderRequest) updatePlayerokDealButton();
  }
});
function selectDigitalOrder(platform, orderId) {
  resetManualReview();
  ++digitalOrderRequest;
  document.querySelector('#цифровой-заказ-площадка').value = platform;
  const input = document.querySelector('#цифровой-заказ-id');
  input.value = orderId;
  updatePlayerokDealButton();
  digitalOrderStatus.textContent = 'Заказ выбран. Запустите проверку отдельно.';
  input.focus({preventScroll:true});
  input.scrollIntoView({block:'nearest'});
}
digitalOrderForm.addEventListener('input', () => {
  ++digitalOrderRequest;
  updatePlayerokDealButton();
  digitalOrderStatus.textContent = 'Параметры изменены. Повторите проверку.';
});
digitalOrderForm.addEventListener('submit', async event => {
  event.preventDefault();
  const request = ++digitalOrderRequest;
  const platform = document.querySelector('#цифровой-заказ-площадка').value;
  const orderId = document.querySelector('#цифровой-заказ-id').value.trim();
  const valid = platform === 'FunPay' ? /^[A-Z0-9]{4,24}$/.test(orderId) : /^[A-Za-z0-9._-]{1,128}$/.test(orderId);
  if (!valid) { digitalOrderStatus.textContent = 'Проверьте точный номер заказа.'; return; }
  digitalOrderStatus.textContent = 'Проверяю доступные сведения…';
  try {
    const params = new URLSearchParams({platform, order_id:orderId});
    const response = await fetch('/api/orders/digital-review?' + params, {
      headers:{Authorization:'Bearer ' + tokenInput.value.trim()}, cache:'no-store'
    });
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (request !== digitalOrderRequest) return;
    if (data.готово === true && typeof data.товар_id === 'string' && Number.isSafeInteger(data.количество)) {
      digitalOrderStatus.textContent = 'Товар: ' + data.товар_id + ' · единиц: ' + data.количество + '. Резерв и выдача не запускались.';
    } else {
      digitalOrderStatus.textContent = data.причина || 'Нужна ручная проверка.';
    }
  } catch {
    if (request === digitalOrderRequest) digitalOrderStatus.textContent = 'Цифровая проверка временно недоступна.';
  }
});

const manualForm = document.querySelector('#ручная-сверка');
const manualLoad = document.querySelector('#загрузить-ручную-сверку');
const manualSave = document.querySelector('#сохранить-ручную-сверку');
const manualLot = document.querySelector('#лот-ручной-сверки');
const manualQuantity = document.querySelector('#продажи-ручной-сверки');
const manualAck = document.querySelector('#подтверждение-ручной-сверки');
const manualStatus = document.querySelector('#статус-ручной-сверки');
const manualMarketplace = document.querySelector('#сверить-площадку-отметки');
const manualMarketplaceStatus = document.querySelector('#статус-площадки-отметки');
const manualStock = document.querySelector('#проверить-остаток-отметки');
let manualVersion = null, manualRequest = 0, manualMarketplaceRequest = 0;
function resetManualReview() {
  ++manualRequest; ++manualMarketplaceRequest;
  manualVersion = null;
  manualMarketplace.disabled = true;
  manualMarketplaceStatus.textContent = '';
  manualStock.disabled = true;
  manualLot.value = ''; manualQuantity.value = ''; manualAck.checked = false;
  manualLot.disabled = manualQuantity.disabled = manualAck.disabled = manualSave.disabled = true;
  manualStatus.textContent = 'Загрузите отметку для выбранного заказа.';
}
function manualIdentity() {
  return {площадка:document.querySelector('#цифровой-заказ-площадка').value,
    заказ_id:document.querySelector('#цифровой-заказ-id').value.trim()};
}
async function manualCall(data) {
  const response = await fetch('/api/orders/digital-review-staging', {method:'POST',
    headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
    body:JSON.stringify(data), cache:'no-store'});
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}
manualLoad.addEventListener('click', async () => {
  resetManualReview();
  const request = ++manualRequest, identity = manualIdentity();
  manualStatus.textContent = 'Загружаю отметку…';
  try {
    const data = await manualCall({action:'status', ...identity});
    if (request !== manualRequest) return;
    if (typeof data.версия !== 'string') throw new Error();
    manualVersion = data.версия;
    manualStock.disabled = manualMarketplace.disabled = !data.отметка;
    manualLot.value = data.отметка?.лот_id || '';
    manualQuantity.value = data.отметка?.продаж || '';
    manualLot.disabled = manualQuantity.disabled = manualAck.disabled = false;
    manualStatus.textContent = data.отметка ? 'Загружена ручная отметка. Для изменения подтвердите сверку заново.' : 'Отметки нет. Введите проверенные сведения.';
  } catch {
    if (request === manualRequest) manualStatus.textContent = 'Отметка недоступна. Проверьте состояние заказа и подключение.';
  }
});
manualAck.addEventListener('change', () => { manualSave.disabled = !manualVersion || !manualAck.checked; });
manualForm.addEventListener('input', event => {
  if (event.target !== manualAck) { ++manualRequest; ++manualMarketplaceRequest; manualAck.checked = false; manualSave.disabled = manualStock.disabled = manualMarketplace.disabled = true; manualMarketplaceStatus.textContent = ''; }
});
manualForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (!manualVersion || !manualAck.checked) return;
  ++manualMarketplaceRequest;
  const request = ++manualRequest, identity = manualIdentity();
  manualSave.disabled = manualStock.disabled = manualMarketplace.disabled = true;
  manualLot.disabled = manualQuantity.disabled = manualAck.disabled = true;
  try {
    const data = await manualCall({action:'save', ...identity, лот_id:manualLot.value.trim(),
      продаж:Number(manualQuantity.value), версия:manualVersion, подтверждение:true});
    if (request !== manualRequest) return;
    if (typeof data.версия !== 'string') throw new Error();
    manualVersion = data.версия; manualAck.checked = false;
    manualLot.disabled = manualQuantity.disabled = manualAck.disabled = false;
    manualStock.disabled = manualMarketplace.disabled = false;
    manualMarketplaceStatus.textContent = '';
    manualStatus.textContent = 'Ручная отметка сохранена. Товар: ' + data.отметка.товар_id + ' · единиц: ' + data.отметка.количество + '. Выдача не разрешена.';
  } catch (error) {
    if (request === manualRequest) {
      resetManualReview();
      manualStatus.textContent = error.message === '409' ? 'Отметка изменилась. Загрузите её заново.' : 'Отметка не сохранена. Проверьте сведения и загрузите её заново.';
    }
  }
});
manualMarketplace.addEventListener('click', async () => {
  if (!manualVersion) return;
  const request = ++manualMarketplaceRequest, identity = manualIdentity();
  manualMarketplace.disabled = true;
  manualMarketplaceStatus.textContent = 'Сверяю оплату с площадкой…';
  try {
    const data = await manualCall({action:'marketplace', ...identity, версия:manualVersion});
    if (request !== manualMarketplaceRequest) return;
    if (typeof data.оплата_подтверждена !== 'boolean' || data.выдача_разрешена !== false) throw new Error();
    if (!data.оплата_подтверждена) {
      manualMarketplaceStatus.textContent = 'Оплата или принадлежность заказа не подтверждена площадкой.';
    } else if (identity.площадка === 'FunPay') {
      if (!Number.isSafeInteger(data.продаж_площадки) || typeof data.число_совпало !== 'boolean') throw new Error();
      manualMarketplaceStatus.textContent = 'Оплата подтверждена. Продаж на FunPay: ' + data.продаж_площадки
        + (data.число_совпало ? ' · число совпадает.' : ' · число отличается от отметки.')
        + ' Лот остаётся ручной отметкой.';
    } else {
      if (data.лот_подтвержден !== true) throw new Error();
      manualMarketplaceStatus.textContent = 'Оплата и лот подтверждены Playerok. Число продаж остаётся ручной отметкой.';
    }
    manualMarketplaceStatus.textContent += ' Выдача не разрешена.';
    manualMarketplace.disabled = false;
  } catch (error) {
    if (request !== manualMarketplaceRequest) return;
    manualMarketplaceStatus.textContent = error.message === '409'
      ? 'Отметка устарела. Загрузите её заново.' : 'Сверка с площадкой недоступна.';
    manualMarketplace.disabled = error.message === '409';
  }
});
manualStock.addEventListener('click', async () => {
  if (!manualVersion) return;
  const request = ++manualRequest, identity = manualIdentity();
  manualStock.disabled = true;
  manualStatus.textContent = 'Сравниваю с локальным складом…';
  try {
    const data = await manualCall({action:'preview', ...identity, версия:manualVersion});
    if (request !== manualRequest) return;
    if (!Number.isSafeInteger(data.требуется) || !Number.isSafeInteger(data.доступно)
      || typeof data.достаточно !== 'boolean') throw new Error();
    manualStatus.textContent = 'Товар: ' + data.товар_id + ' · требуется: ' + data.требуется
      + ' · доступно: ' + data.доступно + ' · в резерве: ' + data.зарезервировано
      + (data.достаточно ? '. Остатка достаточно на момент проверки.' : '. Доступных единиц недостаточно.')
      + ' Резерв и выдача не запускались.';
    manualStock.disabled = false;
  } catch (error) {
    if (request !== manualRequest) return;
    manualStatus.textContent = error.message === '409'
      ? 'Отметка устарела. Проверьте заказ и сохраните её заново.'
      : 'Остаток недоступен. Проверьте отметку и локальный склад.';
    manualStock.disabled = error.message === '409';
  }
});
digitalOrderForm.addEventListener('input', resetManualReview);

const digitalBindingForm = document.querySelector('#форма-цифровой-привязки');
const digitalBindingStatus = document.querySelector('#статус-цифровой-привязки');
let digitalBindingRequest = 0;
digitalBindingForm.addEventListener('input', () => {
  ++digitalBindingRequest;
  digitalBindingStatus.textContent = 'Параметры изменены. Рассчитайте снова.';
});
digitalBindingForm.addEventListener('submit', async event => {
  event.preventDefault();
  const request = ++digitalBindingRequest;
  const data = {
    площадка: document.querySelector('#цифровая-площадка').value,
    лот_id: document.querySelector('#цифровой-лот').value.trim(),
    продаж: Number(document.querySelector('#цифровые-продажи').value)
  };
  digitalBindingStatus.textContent = 'Проверяю локальную привязку…';
  try {
    const response = await fetch('/api/catalog/digital-binding-preview', {
      method: 'POST', cache: 'no-store',
      headers: {Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
      body: JSON.stringify(data)
    });
    if (request !== digitalBindingRequest) return;
    if (!response.ok) {
      digitalBindingStatus.textContent = response.status === 401
        ? 'Для расчёта требуется вход в панель.'
        : 'Расчёт отклонён. Проверьте ID, число продаж и активную универсальную привязку.';
      return;
    }
    const result = await response.json();
    if (request !== digitalBindingRequest) return;
    if (typeof result.товар_id !== 'string' || !Number.isSafeInteger(result.единиц) || result.единиц < 1)
      throw new Error('invalid');
    digitalBindingStatus.textContent = 'Товар: ' + result.товар_id + ' · единиц: ' + result.единиц +
      '. Резерв и выдача не выполнялись.';
  } catch {
    if (request === digitalBindingRequest) digitalBindingStatus.textContent = 'Расчёт временно недоступен.';
  }
});
const catalogChoices = [
  ['all', 'Все товары', 'всего'], ['active', 'Активные', 'активны'],
  ['inactive', 'Неактивные', 'неактивны'], ['unknown', 'Без статуса', 'без_статуса'],
];
for (const group of [catalogFilters, catalogOverview]) {
  for (const [key, label] of catalogChoices) {
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.activity = key;
    button.append(label, document.createElement('strong'));
    if (group === catalogFilters) button.setAttribute('aria-pressed', String(key === 'all'));
    button.addEventListener('click', () => {
      if (group === catalogOverview) {
        catalogSearch.value = '';
        activateDashboardPage('раздел-каталог', true);
      }
      catalogActivity = key;
      for (const filter of catalogFilters.children) {
        filter.setAttribute('aria-pressed', String(filter.dataset.activity === key));
      }
      if (group === catalogOverview) catalogFilters.querySelector('[aria-pressed="true"]').focus();
      void loadCatalog();
    });
    group.append(button);
  }
}
function renderCatalogCounts(group, counts) {
  const valid = catalogChoices.every(([, , field]) =>
    Number.isSafeInteger(counts?.[field]) && counts[field] >= 0
  ) && counts.всего === counts.активны + counts.неактивны + counts.без_статуса;
  for (const [index, [, , field]] of catalogChoices.entries()) {
    group.children[index].querySelector('strong').textContent = valid ? renderCount(counts[field]) : '—';
  }
  if (group === catalogOverview) {
    catalogOverviewNote.textContent = !valid ? 'Сводка каталога недоступна.'
      : !counts.всего ? 'Каталог пока пуст.'
      : counts.без_статуса ? `Статус известен у ${counts.всего - counts.без_статуса} из ${counts.всего} товаров.`
      : 'По данным каталога. Публикация на площадках проверяется отдельно.';
  }
}
function renderCatalogPage() {
  const pageCount = Math.max(1, Math.ceil(catalogTotal / catalogPageSize));
  const first = (catalogPage - 1) * catalogPageSize - catalogOffset;
  catalogBody.replaceChildren();
  const headers = catalogBody.closest('table').tHead.rows[0].cells;
  const activityList = document.querySelector('#активность-товары');
  activityList.replaceChildren();
  for (const product of catalogRows) {
    const option = document.createElement('option');
    option.value = product.товар_id;
    option.label = product.название;
    activityList.append(option);
  }
  for (const product of catalogRows.slice(first, first + catalogPageSize)) {
    const row = document.createElement('tr');
    const values = [
      product.товар_id, product.категория, product.название,
      formatPricingAmount(product.цена_продажи, product.валюта),
      String(product.количество_каталога), ({steam_trade:'Обмен Steam', key:'Цифровой ключ', digital_material:'Цифровой материал', instructions:'Инструкции', supplier_api:'API поставщика', manual:'Вручную'}[product.способ_выдачи] || product.способ_выдачи)
    ];
    for (const value of values) {
      const catalogCell = document.createElement('td');
      catalogCell.textContent = value;
      row.append(catalogCell);
    }
    const label = document.createElement('span');
    label.className = 'каталог-статус';
    label.dataset.activity = product.активен === true ? 'active' : product.активен === false ? 'inactive' : 'unknown';
    label.textContent = {active:'Активен', inactive:'Неактивен', unknown:'Без статуса'}[label.dataset.activity];
    row.insertCell().append(label);
    for (const cell of row.cells) cell.dataset.label = headers[cell.cellIndex].textContent;
    catalogBody.append(row);
  }
  catalogPageLabel.textContent = `Страница ${catalogPage} из ${pageCount}`;
  catalogPrevious.disabled = catalogPage <= 1;
  catalogNext.disabled = catalogPage >= pageCount;
  catalogStatus.textContent = catalogTotal
    ? `Найдено товаров: ${catalogTotal}`
    : catalogSearch.value.trim() || catalogActivity !== 'all' ? 'Совпадений по фильтрам нет.' : 'Каталог пока пуст.';
}

function resetCatalogResults() {
  catalogRows = [];
  catalogTotal = 0;
  catalogOffset = 0;
  catalogPage = 1;
  catalogBody.replaceChildren();
  document.querySelector('#активность-товары').replaceChildren();
  catalogPrevious.disabled = true;
  catalogNext.disabled = true;
  catalogPageLabel.textContent = 'Страница 1 из 1';
  faqPreviewProduct.replaceChildren(new Option('Сначала загрузите каталог', ''));
  faqPreviewProduct.disabled = true;
  faqPreviewSubmit.disabled = true;
  invalidateFaqPreview();
}

async function loadCatalog(page = 1) {
  clearTimeout(catalogSearchTimer);
  const request = ++catalogRequest;
  const token = tokenInput.value.trim();
  const offset = Math.floor((page - 1) * catalogPageSize / catalogBatchSize) * catalogBatchSize;
  const params = new URLSearchParams({
    limit: String(catalogBatchSize), offset: String(offset), activity: catalogActivity
  });
  const query = catalogSearch.value.trim();
  if (query) params.set('q', query);
  resetCatalogResults();
  catalogStatus.textContent = 'Загружаю каталог…';
  try {
    const response = await fetch(`/api/catalog?${params}`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (request !== catalogRequest) return;
    if (!response.ok) {
      renderCatalogCounts(catalogFilters, null);
      catalogStatus.textContent = response.status === 401
        ? 'Токен не принят. Проверьте значение и повторите запрос.'
        : 'Каталог временно недоступен.';
      return;
    }
    const data = await response.json();
    if (request !== catalogRequest) return;
    if (!Array.isArray(data.товары) || data.товары.length > catalogBatchSize) throw new Error();
    const total = data.всего ?? (data.обрезано === false && !offset ? data.товары.length : null);
    if (!Number.isSafeInteger(total) || total < 0 ||
        data.товары.length !== Math.max(0, Math.min(catalogBatchSize, total - offset))) throw new Error();
    if (page > 1 && (page - 1) * catalogPageSize >= total) return loadCatalog();
    catalogRows = data.товары;
    catalogOffset = offset;
    catalogTotal = total;
    catalogPage = page;
    renderCatalogCounts(catalogFilters, data.активность);
    faqPreviewProduct.replaceChildren();
    for (const product of catalogRows) {
      const option = new Option(`${product.название} (${product.товар_id})`, product.товар_id);
      faqPreviewProduct.append(option);
    }
    faqPreviewProduct.disabled = catalogRows.length === 0;
    faqPreviewSubmit.disabled = catalogRows.length === 0;
    faqPreviewStatus.textContent = catalogRows.length
      ? 'Выберите товар и задайте один вопрос.'
      : 'В загруженном каталоге нет товаров для черновика.';
    renderCatalogPage();
  } catch {
    if (request !== catalogRequest) return;
    resetCatalogResults();
    renderCatalogCounts(catalogFilters, null);
    catalogStatus.textContent = 'Не удалось получить каталог товаров.';
  }
}

function changeCatalogPage(page) {
  const index = (page - 1) * catalogPageSize;
  if (index < catalogOffset || index >= catalogOffset + catalogRows.length) {
    void loadCatalog(page);
  } else {
    catalogPage = page;
    renderCatalogPage();
  }
}
catalogButton.addEventListener('click', () => loadCatalog());
catalogSearch.addEventListener('input', () => {
  ++catalogRequest;
  clearTimeout(catalogSearchTimer);
  catalogPrevious.disabled = true;
  catalogNext.disabled = true;
  catalogStatus.textContent = 'Ищу товары…';
  catalogSearchTimer = setTimeout(() => loadCatalog(), 200);
});
catalogPrevious.addEventListener('click', () => changeCatalogPage(catalogPage - 1));
catalogNext.addEventListener('click', () => changeCatalogPage(catalogPage + 1));

let faqPreviewGeneration = 0;
function invalidateFaqPreview() {
  faqPreviewGeneration += 1;
  faqPreviewAnswer.textContent = '';
  faqPreviewStatus.textContent = 'Проверьте товар и вопрос перед созданием черновика.';
}
faqPreviewForm.addEventListener('input', invalidateFaqPreview);
faqPreviewForm.addEventListener('change', invalidateFaqPreview);
faqPreviewForm.addEventListener('submit', async event => {
  event.preventDefault();
  const generation = ++faqPreviewGeneration;
  const token = tokenInput.value.trim();
  faqPreviewStatus.textContent = 'Проверяю локальный каталог…';
  faqPreviewAnswer.textContent = '';
  try {
    const response = await fetch('/api/catalog/faq-preview', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({
        товар_id: faqPreviewProduct.value,
        вопрос: faqPreviewQuestion.value,
        источник: document.querySelector('#faq-preview-source').value,
        язык: document.querySelector('#faq-preview-language').value
      }),
      cache: 'no-store'
    });
    if (generation !== faqPreviewGeneration) return;
    if (!response.ok) {
      faqPreviewStatus.textContent = response.status === 401
        ? 'Токен не принят. Повторно запросите черновик.'
        : response.status === 404
          ? 'Товар больше не найден в каталоге. Загрузите каталог заново.'
          : 'Не удалось подготовить черновик ответа.';
      return;
    }
    const data = await response.json();
    if (generation !== faqPreviewGeneration) return;
    if (!(typeof data.ответ === 'string' || data.ответ === null)
      || (typeof data.ответ === 'string' && data.ответ.length > 1000)
      || typeof data.требуется_оператор !== 'boolean'
      || data.не_отправлено !== true
      || typeof data.сообщение !== 'string'
      || data.сообщение.length > 500) {
      faqPreviewStatus.textContent = 'Ответ не прошёл проверку формата.';
      return;
    }
    faqPreviewAnswer.textContent = data.ответ || '';
    faqPreviewStatus.textContent = data.сообщение;
  } catch {
    if (generation !== faqPreviewGeneration) return;
    faqPreviewStatus.textContent = 'Не удалось связаться с локальным каталогом.';
  }
});

const adminReportButton = document.querySelector('#проверить-помощника');
function добавитьКарточкуСоветаПомощника(list, topic, detail, action = null) {
  const item = document.createElement('li');
  const title = document.createElement('strong');
  title.className = 'карточка-совета-помощника-тема';
  title.textContent = topic;
  const text = document.createElement('p');
  text.className = 'карточка-совета-помощника-текст';
  text.textContent = detail;
  item.append(title, text);
  if (action !== null) {
    const nextStep = document.createElement('p');
    nextStep.className = 'карточка-совета-помощника-действие';
    const label = document.createElement('strong');
    label.textContent = 'Рекомендуемое действие:';
    nextStep.append(label, document.createTextNode(` ${action}`));
    item.append(nextStep);
  }
  list.append(item);
}
document.querySelector('#вопрос-помощнику').addEventListener('submit', async event => {
  event.preventDefault();
  const status = document.querySelector('#статус-вопроса-помощнику');
  const list = document.querySelector('#ответ-помощника');
  const button = event.currentTarget.querySelector('button');
  const question = document.querySelector('#текст-вопроса-помощнику').value.trim();
  if (!question) return;
  button.disabled = true; list.replaceChildren(); status.textContent = 'Проверяю локальные данные…';
  try {
    const response = await fetch('/api/admin/question', {method:'POST', cache:'no-store',
      headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
      body:JSON.stringify({вопрос:question, источник:document.querySelector('#ии-помощник').checked ? 'local_ai' : 'rules'})});
    if (!response.ok) throw new Error();
    const answer = await response.json();
    if (typeof answer.сообщение !== 'string' || answer.сообщение.length > 500
      || !Array.isArray(answer.факты) || answer.факты.length > 12
      || !Array.isArray(answer.советы) || answer.советы.length > 12) throw new Error();
    for (const fact of answer.факты) {
      if (typeof fact?.тема !== 'string' || fact.тема.length > 120
        || typeof fact?.текст !== 'string' || fact.текст.length > 300) throw new Error();
      добавитьКарточкуСоветаПомощника(list, fact.тема, fact.текст);
    }
    for (const advice of answer.советы) {
      if (![advice?.тема, advice?.наблюдение, advice?.действие].every(
        value => typeof value === 'string' && value.length <= 300)) throw new Error();
      добавитьКарточкуСоветаПомощника(list, advice.тема, advice.наблюдение, advice.действие);
    }
    status.textContent = answer.сообщение;
  } catch { list.replaceChildren(); status.textContent = 'Ответ недоступен. Проверьте источники данных и настройки локальной модели.'; }
  finally { button.disabled = false; }
});
adminReportButton.addEventListener('click', async () => {
  const status = document.querySelector('#статус-помощника');
  const list = document.querySelector('#советы-помощника');
  adminReportButton.disabled = true;
  list.replaceChildren();
  status.textContent = 'Анализирую локальные данные…';
  try {
    const mode = document.querySelector('#ии-помощник').checked ? '?mode=local_ai' : '';
    const response = await fetch('/api/admin/diagnostics' + mode, {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const report = await response.json();
    if (typeof report.журналы_доступны !== 'boolean' || !Array.isArray(report.советы) || report.советы.length > 12)
      throw new Error('invalid');
    for (const advice of report.советы) {
      if (![advice.тема, advice.наблюдение, advice.действие].every(x => typeof x === 'string' && x.length <= 300))
        throw new Error('invalid');
      добавитьКарточкуСоветаПомощника(list, advice.тема, advice.наблюдение, advice.действие);
    }
    status.textContent = report.журналы_доступны ? 'Отчёт сформирован. Действия не выполнялись.'
      : 'Отчёт по состоянию сформирован. Журналы доступны не полностью.';
  } catch {
    list.replaceChildren();
    status.textContent = 'Отчёт временно недоступен.';
  } finally { adminReportButton.disabled = false; }
});


function валидныйЧатPlayerok(chat) {
  return chat && typeof chat === 'object'
    && typeof chat.чат_id === 'string' && chat.чат_id.length > 0 && chat.чат_id.length <= 256
    && typeof chat.заголовок === 'string' && chat.заголовок.length <= 128
    && typeof chat.предпросмотр === 'string' && chat.предпросмотр.length <= 300
    && Number.isSafeInteger(chat.непрочитано) && chat.непрочитано >= 0
    && typeof chat.дата === 'string' && chat.дата.length <= 64;
}

function валидноСообщениеPlayerok(message) {
  return message && typeof message === 'object'
    && typeof message.сообщение_id === 'string' && message.сообщение_id.length > 0
    && message.сообщение_id.length <= 256
    && typeof message.отправитель === 'string' && message.отправитель.length <= 128
    && typeof message.текст === 'string' && message.текст.length <= 2000
    && typeof message.дата === 'string' && message.дата.length <= 64;
}

function renderInboxMessage(message, canDraft = true) {
  const article = document.createElement('article');
  article.className = 'playerok-message';
  const sender = document.createElement('strong');
  sender.textContent = message.отправитель;
  const date = document.createElement('time');
  date.className = 'playerok-message-date';
  date.textContent = message.дата;
  const body = document.createElement('p');
  body.textContent = message.текст;
  article.append(sender, date, body);
  if (canDraft && message.текст.trim() && message.текст.length <= 1000) {
    const draft = document.createElement('button');
    draft.type = 'button';
    draft.textContent = 'Перенести текст в черновик';
    const cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.textContent = 'Отменить замену';
    cancel.hidden = true;
    let replaceValue = null;
    cancel.addEventListener('click', () => {
      replaceValue = null;
      draft.textContent = 'Перенести текст в черновик';
      cancel.hidden = true;
    });
    draft.addEventListener('click', () => {
      const current = faqPreviewQuestion.value;
      if (current && current !== message.текст && replaceValue !== current) {
        replaceValue = current;
        draft.textContent = 'Подтвердить замену вопроса';
        cancel.hidden = false;
        return;
      }
      faqPreviewQuestion.value = message.текст;
      replaceValue = null;
      draft.textContent = 'Перенести текст в черновик';
      cancel.hidden = true;
      invalidateFaqPreview();
      faqPreviewStatus.textContent = 'Текст перенесён. Выберите товар и проверьте вопрос. Сообщение не отправлено.';
      faqPreviewQuestion.focus();
    });
    article.append(draft, cancel);
  }
  return article;
}

const funpayInbox = document.querySelector('#funpay-inbox');
const funpayForm = document.querySelector('#funpay-inbox-form');
const funpayId = document.querySelector('#funpay-chat-id');
const funpayLoad = document.querySelector('#funpay-inbox-load');
const funpayStatus = document.querySelector('#funpay-inbox-status');
const funpayMessages = document.querySelector('#funpay-inbox-messages');
const funpayAvailable = funpayInbox.dataset.available === 'true';
document.querySelector('#funpay-demo-hint').hidden = !(demoAutoLoad && funpayAvailable);
if (!funpayAvailable) funpayStatus.textContent = 'Источник переписки FunPay недоступен.';
const funpayIndex = document.querySelector('#funpay-index');
const funpayIndexLoad = document.querySelector('#funpay-index-load');
const funpayIndexStatus = document.querySelector('#funpay-index-status');
const funpayIndexList = document.querySelector('#funpay-index-list');
const funpayIndexAvailable = funpayIndex.dataset.available === 'true';
funpayIndex.hidden = !funpayIndexAvailable;
let funpayIndexGeneration = 0;
function resetFunpayIndex() {
  funpayIndexGeneration++;
  funpayIndexLoad.disabled = false;
  funpayIndexList.replaceChildren();
  funpayIndexStatus.textContent = 'Список ещё не загружен.';
}
function validFunpayIndex(data) {
  if (!data || Object.keys(data).length !== 2 || !['нет_файла', 'локальный_журнал'].includes(data.источник)
      || !Array.isArray(data.чаты) || data.чаты.length > 24 || (data.источник === 'нет_файла' && data.чаты.length)) return false;
  const chats = new Set(), orders = new Set();
  return data.чаты.every(row => {
    if (!row || Object.keys(row).length !== 4 || typeof row.чат_id !== 'string'
        || !/^[1-9][0-9]{0,14}$/.test(row.чат_id) || chats.has(row.чат_id)
        || !Array.isArray(row.заказы) || !row.заказы.length || row.заказы.length > 20
        || !Number.isSafeInteger(row.число_заказов) || row.число_заказов < row.заказы.length || row.число_заказов > 1000000
        || (row.изменено !== null && (!Number.isSafeInteger(row.изменено) || row.изменено < 1 || row.изменено > 9999999999))) return false;
    chats.add(row.чат_id);
    return row.заказы.every(order => {
      if (typeof order !== 'string' || !/^[A-Z0-9]{4,24}$/.test(order) || orders.has(order)) return false;
      orders.add(order);
      return true;
    });
  });
}
function renderFunpayIndex(data) {
  const fragment = document.createDocumentFragment();
  for (const chat of data.чаты) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'playerok-chat-button';
    const title = document.createElement('strong');
    title.textContent = 'Выбрать чат ' + chat.чат_id;
    const details = document.createElement('span');
    details.className = 'playerok-chat-preview';
    details.textContent = 'Заказы ' + chat.заказы.join(', ')
      + (chat.число_заказов > chat.заказы.length ? ' из ' + chat.число_заказов : '');
    button.append(title, details);
    if (chat.изменено !== null) {
      const updated = document.createElement('time');
      updated.className = 'playerok-chat-preview';
      const date = new Date(chat.изменено * 1000);
      updated.dateTime = date.toISOString();
      updated.textContent = 'Последняя дата заказа · ' + new Intl.DateTimeFormat('ru-RU', {
        dateStyle:'short', timeStyle:'short'
      }).format(date);
      button.append(updated);
    }
    button.addEventListener('click', () => {
      funpayId.value = chat.чат_id;
      resetFunpayInbox();
      funpayStatus.textContent = 'ID выбран. Нажмите «Загрузить переписку».';
      funpayLoad.focus();
    });
    fragment.append(button);
  }
  funpayIndexList.replaceChildren(fragment);
  funpayIndexStatus.textContent = data.источник === 'нет_файла' ? 'Локальный журнал FunPay отсутствует.'
    : data.чаты.length ? 'Чатов из локальных заказов — ' + data.чаты.length + '.' : 'В журнале нет подтверждённых чатов.';
}
funpayIndexLoad.addEventListener('click', async () => {
  if (!funpayIndexAvailable) return;
  const token = tokenInput.value.trim();
  if (!token) { funpayIndexStatus.textContent = 'Укажите токен доступа к панели.'; return; }
  const generation = ++funpayIndexGeneration;
  const current = () => generation === funpayIndexGeneration && tokenInput.value.trim() === token;
  funpayIndexLoad.disabled = true;
  funpayIndexList.replaceChildren();
  funpayIndexStatus.textContent = 'Читаю локальный журнал FunPay…';
  let error = 'Не удалось прочитать локальный список чатов FunPay.';
  try {
    const response = await fetch('/api/funpay/inbox/chats', {
      headers:{Authorization:'Bearer ' + token}, cache:'no-store', mode:'same-origin', redirect:'error'
    });
    if (!current()) return;
    if (response.status === 401) error = 'Токен панели не принят. Проверьте доступ.';
    if (!response.ok) throw Error();
    const data = await response.json();
    if (!current()) return;
    if (!validFunpayIndex(data)) throw Error();
    renderFunpayIndex(data);
  } catch {
    if (current()) funpayIndexStatus.textContent = error;
  } finally {
    if (current()) funpayIndexLoad.disabled = false;
  }
});
tokenInput.addEventListener('input', resetFunpayIndex);
let funpayGeneration = 0;
function resetFunpayInbox() {
  funpayGeneration++;
  funpayMessages.replaceChildren();
  funpayLoad.disabled = !funpayAvailable || !/^[1-9][0-9]{0,14}$/.test(funpayId.value);
  funpayStatus.textContent = funpayAvailable ? 'Переписка ещё не загружалась.' : 'Источник переписки FunPay недоступен.';
}
funpayId.addEventListener('input', resetFunpayInbox);
tokenInput.addEventListener('input', resetFunpayInbox);
resetFunpayInbox();
funpayForm.addEventListener('submit', async event => {
  event.preventDefault();
  const chatId = funpayId.value;
  const token = tokenInput.value.trim();
  if (!funpayAvailable || !/^[1-9][0-9]{0,14}$/.test(chatId)) return;
  if (!token) { funpayStatus.textContent = 'Укажите токен доступа к панели.'; return; }
  const generation = ++funpayGeneration;
  const current = () => generation === funpayGeneration && tokenInput.value.trim() === token && funpayId.value === chatId;
  funpayLoad.disabled = true;
  funpayMessages.replaceChildren();
  funpayStatus.textContent = 'Загружаю переписку FunPay…';
  let error = 'Не удалось безопасно прочитать чат FunPay.';
  try {
    const response = await fetch('/api/funpay/inbox/messages?' + new URLSearchParams({chat_id:chatId}), {
      headers:{Authorization:'Bearer ' + token}, cache:'no-store', mode:'same-origin', redirect:'error'
    });
    if (!current()) return;
    if (response.status === 401) error = 'Токен панели не принят. Проверьте доступ.';
    if (!response.ok) throw Error();
    const data = await response.json();
    if (!current()) return;
    if (!data || data.чат_id !== chatId || !Array.isArray(data.сообщения) || data.сообщения.length > 24
        || !data.сообщения.every(валидноСообщениеPlayerok)
        || new Set(data.сообщения.map(row => row.сообщение_id)).size !== data.сообщения.length) throw Error();
    funpayMessages.replaceChildren(...data.сообщения.map(message =>
      renderInboxMessage(message, ['Покупатель', 'ДЕМО: Покупатель'].includes(message.отправитель))));
    if (!data.сообщения.length) funpayMessages.textContent = 'В чате нет сообщений.';
    funpayStatus.textContent = 'Показано сообщений: ' + data.сообщения.length + '.';
  } catch {
    if (!current()) return;
    funpayStatus.textContent = error;
  } finally {
    if (current()) funpayLoad.disabled = false;
  }
});

let playerokMessagesGeneration = 0;
async function loadPlayerokMessages(chatId) {
  const generation = ++playerokMessagesGeneration;
  const token = tokenInput.value.trim();
  const params = new URLSearchParams({chat_id: chatId});
  playerokInboxMessages.textContent = 'Загружаю сообщения по запросу…';
  try {
    const response = await fetch(`/api/playerok/inbox/messages?${params}`, {
      headers: {Authorization: `Bearer ${token}`},
      cache: 'no-store'
    });
    if (generation !== playerokMessagesGeneration) return;
    if (!response.ok) {
      playerokInboxMessages.textContent = '';
      playerokInboxStatus.textContent = response.status === 401
        ? 'Токен панели не принят. Повторно запросите сообщения.'
        : 'Сообщения Playerok временно недоступны.';
      return;
    }
    const data = await response.json();
    if (generation !== playerokMessagesGeneration) return;
    if (!Array.isArray(data.сообщения) || data.сообщения.length > 24
      || !data.сообщения.every(валидноСообщениеPlayerok)) {
      throw new Error('Формат сообщений не подтверждён');
    }
    playerokInboxMessages.replaceChildren();
    for (const message of data.сообщения) {
      playerokInboxMessages.append(renderInboxMessage(message));
    }
    if (!data.сообщения.length) {
      playerokInboxMessages.textContent = 'В чате нет сообщений.';
    }
    playerokInboxStatus.textContent = `Показано сообщений: ${data.сообщения.length}.`;
  } catch {
    if (generation !== playerokMessagesGeneration) return;
    playerokInboxMessages.textContent = '';
    playerokInboxStatus.textContent = 'Не удалось прочитать сообщения Playerok.';
  }
}

playerokInboxButton.addEventListener('click', async () => {
  playerokMessagesGeneration += 1;
  const token = tokenInput.value.trim();
  playerokInboxButton.disabled = true;
  playerokInboxStatus.textContent = 'Запрашиваю список чатов Playerok…';
  playerokInboxList.replaceChildren();
  playerokInboxMessages.textContent = 'Выберите чат из списка.';
  try {
    const response = await fetch('/api/playerok/inbox/chats', {
      headers: {Authorization: `Bearer ${token}`},
      cache: 'no-store'
    });
    if (!response.ok) {
      playerokInboxStatus.textContent = response.status === 401
        ? 'Токен панели не принят. Проверьте доступ и повторите запрос.'
        : 'Чаты недоступны. Проверьте PLAYEROK_TOKEN и установку дополнительного SDK.';
      return;
    }
    const data = await response.json();
    if (!Array.isArray(data.чаты) || data.чаты.length > 24
      || !data.чаты.every(валидныйЧатPlayerok)) {
      throw new Error('Формат списка чатов не подтверждён');
    }
    for (const chat of data.чаты) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'playerok-chat-button';
      button.setAttribute('aria-pressed', 'false');
      button.setAttribute('aria-label', `Открыть чат ${chat.заголовок}`);
      const heading = document.createElement('strong');
      heading.textContent = chat.заголовок;
      const preview = document.createElement('span');
      preview.className = 'playerok-chat-preview';
      preview.textContent = `${chat.предпросмотр} · непрочитано: ${chat.непрочитано}`;
      const date = document.createElement('span');
      date.className = 'playerok-chat-preview';
      date.textContent = chat.дата;
      button.append(heading, preview, date);
      button.addEventListener('click', () => {
        for (const otherButton of playerokInboxList.querySelectorAll('.playerok-chat-button')) {
          otherButton.setAttribute('aria-pressed', String(otherButton === button));
        }
        loadPlayerokMessages(chat.чат_id);
      });
      playerokInboxList.append(button);
    }
    playerokInboxStatus.textContent = `Показано чатов: ${data.чаты.length}.`;
    if (!data.чаты.length) {
      playerokInboxList.textContent = 'Чаты не найдены.';
    }
  } catch {
    playerokInboxStatus.textContent = 'Не удалось получить список чатов Playerok.';
  } finally {
    playerokInboxButton.disabled = false;
  }
});

inventoryButton.addEventListener('click', async () => {
  const token = tokenInput.value.trim();
  const params = new URLSearchParams({ limit: '100' });
  inventoryStatus.textContent = 'Загружаю агрегированные остатки…';
  try {
    const response = await fetch(`/api/inventory?${params}`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (!response.ok) {
      inventoryRows = [];
      inventoryLimitReached = false;
      inventoryBody.replaceChildren();
      inventoryPrevious.disabled = true;
      inventoryNext.disabled = true;
      inventoryPageLabel.textContent = 'Страница 1 из 1';
      inventoryStatus.textContent = response.status === 401
        ? 'Токен не принят. Проверьте значение и повторите запрос.'
        : 'Остатки торгового ядра временно недоступны.';
      return;
    }
    const data = await response.json();
    inventoryRows = data.остатки;
    inventoryLimitReached = data.предел_достигнут;
    inventoryPage = 1;
    renderInventoryPage();
  } catch {
    inventoryRows = [];
    inventoryLimitReached = false;
    inventoryBody.replaceChildren();
    inventoryPrevious.disabled = true;
    inventoryNext.disabled = true;
    inventoryPageLabel.textContent = 'Страница 1 из 1';
    inventoryStatus.textContent = 'Не удалось получить остатки торгового ядра.';
  }
});

function renderInventoryPage() {
  const query = inventoryFilter.value.trim().toLocaleLowerCase('ru');
  const filtered = inventoryRows.filter(item =>
    item.товар_id.toLocaleLowerCase('ru').includes(query)
  );
  const pageCount = Math.max(1, Math.ceil(filtered.length / inventoryPageSize));
  inventoryPage = Math.min(inventoryPage, pageCount);
  const first = (inventoryPage - 1) * inventoryPageSize;
  inventoryBody.replaceChildren();
  for (const item of filtered.slice(first, first + inventoryPageSize)) {
    const row = document.createElement('tr');
    const labels = ['Товар', 'Доступно', 'Зарезервировано', 'Использовано', 'Ручная проверка'];
    for (const [index, value] of [
      item.товар_id, String(item.доступно), String(item.зарезервировано),
      String(item.использовано), String(item.ручная_проверка)
    ].entries()) {
      const cell = document.createElement('td');
      cell.dataset.label = labels[index];
      cell.textContent = value;
      row.append(cell);
    }
    inventoryBody.append(row);
  }
  inventoryPageLabel.textContent = `Страница ${inventoryPage} из ${pageCount}`;
  inventoryPrevious.disabled = inventoryPage <= 1;
  inventoryNext.disabled = inventoryPage >= pageCount;
  const limitNote = inventoryLimitReached ? ' Поиск ограничен загруженными первыми 100 товарами.' : '';
  inventoryStatus.textContent = filtered.length
    ? `Найдено товаров: ${filtered.length}; показана страница ${inventoryPage} из ${pageCount}.${limitNote}`
    : query ? `По этому ID товара ничего не найдено.${limitNote}` : 'В торговом ядре пока нет складских единиц.';
}

inventoryFilter.addEventListener('input', () => {
  inventoryPage = 1;
  renderInventoryPage();
});

inventoryPrevious.addEventListener('click', () => {
  inventoryPage = Math.max(1, inventoryPage - 1);
  renderInventoryPage();
});

inventoryNext.addEventListener('click', () => {
  inventoryPage += 1;
  renderInventoryPage();
});

warehouseHistoryButton.addEventListener('click', async () => {
  const token = tokenInput.value.trim();
  const params = new URLSearchParams({ limit: '50' });
  warehouseHistoryStatus.textContent = 'Загружаю историю складских операций…';
  warehouseHistoryTable.hidden = true;
  warehouseHistoryBody.replaceChildren();
  try {
    const response = await fetch(`/api/inventory/history?${params}`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (!response.ok) {
      warehouseHistoryStatus.textContent = response.status === 401
        ? 'Введите корректный токен доступа.'
        : 'История торгового ядра временно недоступна.';
      return;
    }
    const data = await response.json();
    for (const item of data.операции) {
      const row = document.createElement('tr');
      const labels = ['Время (UTC)', 'Операция', 'Товар', 'Количество'];
      for (const [index, value] of [formatTimeUtc(item.дата_время), item.действие, item.товар_id || '—', item.количество ?? '—'].entries()) {
        const cell = document.createElement('td');
        cell.dataset.label = labels[index];
        cell.textContent = String(value);
        row.append(cell);
      }
      warehouseHistoryBody.append(row);
    }
    warehouseHistoryTable.hidden = false;
    warehouseHistoryStatus.textContent = data.операции.length
      ? `Показано операций: ${data.операции.length}.`
      : 'В журнале пока нет операций склада.';
  } catch {
    warehouseHistoryStatus.textContent = 'Не удалось получить историю складских операций.';
  }
});

marketButton.addEventListener('click', async () => {
  const token = tokenInput.value.trim();
  const params = new URLSearchParams({ limit: '50' });
  marketStatus.textContent = 'Загружаю сохранённые снимки рынка…';
  try {
    const response = await fetch(`/api/market?${params}`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (!response.ok) {
      marketBody.replaceChildren();
      marketStatus.textContent = response.status === 401
        ? 'Токен не принят. Проверьте значение и повторите запрос.'
        : 'Сохранённые снимки рынка временно недоступны.';
      return;
    }
    const data = await response.json();
    marketBody.replaceChildren();
    for (const product of data.товары) {
      const row = document.createElement('tr');
      const values = [
        `${product.название} (${product.товар_id})`,
        `${product.цена_продажи} ${product.валюта_продажи}`,
        product.минимальная_цена === null
          ? '—'
          : `${product.минимальная_цена} ${product.валюта_рынка || ''}`.trim(),
        String(product.предложений), String(product.доступно),
        product.позиция_цены, product.направление, product.снимок_utc || '—'
      ];
      for (const value of values) {
        const cell = document.createElement('td');
        cell.textContent = value;
        row.append(cell);
      }
      marketBody.append(row);
    }
    marketStatus.textContent = data.обрезано
      ? `Показаны первые ${data.товары.length} товаров; список ограничен. Данные могут устареть.`
      : data.товары.length
        ? `Показано товаров: ${data.товары.length}. Данные взяты из локальных снимков.`
        : 'Каталог пока пуст.';
  } catch {
    marketBody.replaceChildren();
    marketStatus.textContent = 'Не удалось получить сохранённые снимки рынка.';
  }
});

pricingButton.addEventListener('click', async () => {
  const token = tokenInput.value.trim();
  const margin = document.querySelector('#целевая-маржа').value.trim();
  const saleFee = document.querySelector('#комиссия-продажи').value.trim();
  const supplierFee = document.querySelector('#комиссия-поставщика').value.trim();
  const maxChange = document.querySelector('#предел-изменения').value.trim();
  pricingBody.replaceChildren();
  if (!margin || !saleFee || !supplierFee || !maxChange) {
    pricingStatus.textContent = 'Укажите маржу, комиссии и предел изменения для сценария.';
    return;
  }
  const params = new URLSearchParams({
    mode: document.querySelector('#режим-цены').value,
    margin, sale_fee: saleFee, supplier_fee: supplierFee,
    max_change: maxChange, limit: '50'
  });
  pricingStatus.textContent = 'Рассчитываю сценарий цены…';
  try {
    const response = await fetch(`/api/pricing-preview?${params}`, {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (!response.ok) {
      pricingStatus.textContent = response.status === 401
        ? 'Токен не принят. Проверьте значение и повторите запрос.'
        : 'Предпросмотр цены временно недоступен; проверьте параметры сценария.';
      return;
    }
    const data = await response.json();
    for (const product of data.товары) {
      const row = document.createElement('tr');
      const values = [
        `${product.название} (${product.товар_id})`,
        formatPricingAmount(product.цена_сейчас, product.валюта),
        formatPricingAmount(product.себестоимость_сценария, product.валюта),
        formatPricingAmount(product.минимальная_цена, product.валюта),
        formatPricingAmount(product.минимум_рынка, product.валюта_рынка),
        product.снимок_utc || '—',
        formatPricingAmount(product.предложенная_цена, product.валюта),
        formatPricingAmount(product.прибыль_после_комиссии, product.валюта),
        formatPricingPercent(product.изменение_процентов),
        product.статус === 'dry_run' ? 'Пробный расчёт — требуется ручное решение' : `Остановлено: ${product.причина}`
      ];
      for (const value of values) {
        const pricingCell = document.createElement('td');
        pricingCell.textContent = value;
        row.append(pricingCell);
      }
      pricingBody.append(row);
    }
    pricingStatus.textContent = data.обрезано
      ? `Рассчитано ${formatPricingProductCount(data.товары.length)}; список ограничен. Результаты не сохранены.`
      : `Сценарий «${data.режим === 'safe' ? 'Безопасный' : 'Конкурентный'}»: ${formatPricingProductCount(data.товары.length)}. Результаты не сохранены.`;
  } catch {
    pricingBody.replaceChildren();
    pricingStatus.textContent = 'Не удалось рассчитать ценовой сценарий.';
  }
});

const financeButton = document.querySelector('#загрузить-финансы');
const financeStatus = document.querySelector('#статус-финансов');
const financeSummary = document.querySelector('#строки-финансов');
const financeChart = document.querySelector('#финансовая-диаграмма');
const financeChartStatus = document.querySelector('#статус-диаграммы');
const financePeriod = document.querySelector('#период-финансов');
const financeTrend = document.querySelector('#финансы-динамика');
const financeExport = document.querySelector('#экспорт-финансов');
const financeExportBlock = document.querySelector('#блок-экспорта-финансов');
const financeExportText = document.querySelector('#json-экспорта-финансов');
const storeExpenseStatus = document.querySelector('#статус-расходов-магазина');
const turnoverPeriod = document.querySelector('#период-оборачиваемости');
const turnoverStatus = document.querySelector('#статус-оборачиваемости');
const turnoverRows = document.querySelector('#строки-оборачиваемости');
let turnoverVersion = 0;
turnoverPeriod.addEventListener('change', () => {
  turnoverVersion += 1; turnoverRows.replaceChildren(); turnoverStatus.textContent = 'Период изменён. Выполните расчёт.';
});
document.querySelector('#загрузить-оборачиваемость').addEventListener('click', async () => {
  const version = ++turnoverVersion;
  turnoverRows.replaceChildren(); turnoverStatus.textContent = 'Рассчитываю…';
  try {
    const response = await fetch('/api/finance/turnover?period=' + encodeURIComponent(turnoverPeriod.value), {
      headers: {Authorization: 'Bearer ' + tokenInput.value.trim()}, cache: 'no-store'
    });
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (version !== turnoverVersion) return;
    if (data.статус !== 'готово') {
      turnoverStatus.textContent = data.статус === 'недоступно' ? 'Журнал оценок или продаж отсутствует.'
        : data.статус === 'неопределено' ? 'Средний остаток равен нулю. Коэффициент не определён.'
          : 'Проверьте полноту дневных оценок, продаж и валюты.';
      return;
    }
    const values = [
      ['Период UTC', data.начало + ' — ' + data.конец],
      ['Себестоимость продаж', data.себестоимость_продаж + ' ' + data.валюта],
      ['Средний остаток', data.средний_остаток + ' ' + data.валюта],
      ['Оборотов за период', data.оборотов],
      ['Дней в запасе при таком темпе', data.дней_в_запасе ?? 'Не определено']
    ];
    for (const [label, value] of values) {
      const row = document.createElement('tr');
      for (const text of [label, value]) {
        const cell = document.createElement('td'); cell.textContent = text; row.append(cell);
      }
      turnoverRows.append(row);
    }
    turnoverStatus.textContent = 'Расчёт завершён по подтверждённым данным.';
  } catch {
    if (version === turnoverVersion) turnoverStatus.textContent = 'Данные оборачиваемости временно недоступны.';
  }
});
let financeExportData = null;
let financeRequestVersion = 0;
financeExport.addEventListener('click', () => {
  if (!financeExportData) return;
  financeExportText.value = JSON.stringify(financeExportData, null, 2);
  financeExportBlock.hidden = false;
});
document.querySelector('#скачать-финансы').addEventListener('click', () => {
  if (!financeExportData) return;
  const blob = new Blob([JSON.stringify(financeExportData, null, 2)], {type: 'application/json;charset=utf-8'});
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = 'steam-cart-finance.json';
  document.body.append(link); link.click(); link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
});
const financeGroups = {
  товары: {
    body: document.querySelector('#финансы-товары'),
    search: document.querySelector('#поиск-финансов-товары'),
    status: document.querySelector('#статус-финансов-товары'),
    pageLabel: document.querySelector('#страница-финансов-товары'),
    previous: document.querySelector('#предыдущая-страница-финансов-товары'),
    next: document.querySelector('#следующая-страница-финансов-товары'),
    rows: [], page: 1
  },
  категории: {
    body: document.querySelector('#финансы-категории'),
    search: document.querySelector('#поиск-финансов-категории'),
    status: document.querySelector('#статус-финансов-категории'),
    pageLabel: document.querySelector('#страница-финансов-категории'),
    previous: document.querySelector('#предыдущая-страница-финансов-категории'),
    next: document.querySelector('#следующая-страница-финансов-категории'),
    rows: [], page: 1
  },
  площадки: {
    body: document.querySelector('#финансы-площадки'),
    search: document.querySelector('#поиск-финансов-площадки'),
    status: document.querySelector('#статус-финансов-площадки'),
    pageLabel: document.querySelector('#страница-финансов-площадки'),
    previous: document.querySelector('#предыдущая-страница-финансов-площадки'),
    next: document.querySelector('#следующая-страница-финансов-площадки'),
    rows: [], page: 1
  },
  поставщики: {
    body: document.querySelector('#финансы-поставщики'),
    search: document.querySelector('#поиск-финансов-поставщики'),
    status: document.querySelector('#статус-финансов-поставщики'),
    pageLabel: document.querySelector('#страница-финансов-поставщики'),
    previous: document.querySelector('#предыдущая-страница-финансов-поставщики'),
    next: document.querySelector('#следующая-страница-финансов-поставщики'),
    rows: [], page: 1
  }
};
const financeGroupPageSize = 10;
let financeGroupsTruncated = false;

function renderFinanceGroup(dimension) {
  const group = financeGroups[dimension];
  const query = group.search.value.trim().toLocaleLowerCase('ru');
  const filtered = group.rows.filter(row => row.название.toLocaleLowerCase('ru').includes(query));
  const pageCount = Math.max(1, Math.ceil(filtered.length / financeGroupPageSize));
  group.page = Math.min(group.page, pageCount);
  const first = (group.page - 1) * financeGroupPageSize;
  group.body.replaceChildren();
  for (const item of filtered.slice(first, first + financeGroupPageSize)) {
    const row = document.createElement('tr');
    const values = [item.название, String(item.заказов), formatFinanceAmount(item.выручка, financeCurrency),
      formatFinanceAmount(item.прибыль, financeCurrency),
      item.чистая_прибыль == null ? '—' : formatFinanceAmount(item.чистая_прибыль, financeCurrency)];
    for (const value of values) {
      const cell = document.createElement('td');
      cell.textContent = value;
      row.append(cell);
    }
    group.body.append(row);
  }
  group.pageLabel.textContent = `Страница ${group.page} из ${pageCount}`;
  group.previous.disabled = group.page <= 1;
  group.next.disabled = group.page >= pageCount;
  const limitNote = financeGroupsTruncated
    ? ' В одной или нескольких группировках доступны только первые 100 строк.' : '';
  group.status.textContent = filtered.length
    ? `Найдено групп: ${filtered.length}; страница ${group.page} из ${pageCount}.${limitNote}`
    : query ? `Совпадений нет.${limitNote}` : 'Группы не найдены.';
}

function renderFinanceGroups(groups, currency, truncated) {
  financeGroupsTruncated = truncated;
  financeCurrency = currency;
  for (const dimension of Object.keys(financeGroups)) {
    const group = financeGroups[dimension];
    group.rows = Array.isArray(groups[dimension]) ? groups[dimension] : [];
    group.page = 1;
    renderFinanceGroup(dimension);
  }
}

function formatFinanceAmount(value, currency) {
  const raw = String(value);
  let maximumFractionDigits = 2;
  try {
    maximumFractionDigits = new Intl.NumberFormat('ru-RU', {
      style: 'currency', currency
    }).resolvedOptions().maximumFractionDigits;
  } catch {
    // Unknown currency codes keep the existing code suffix and use two decimals.
  }
  const amount = Number(raw);
  const safeMagnitude = Number.MAX_SAFE_INTEGER / (10 ** maximumFractionDigits);
  if (!raw.trim() || !Number.isFinite(amount) || Math.abs(amount) > safeMagnitude) {
    return `${raw} ${formatFinanceCurrencySymbol(currency)}`;
  }
  return new Intl.NumberFormat('ru-RU', {
    style: 'currency', currency, minimumFractionDigits: 0, maximumFractionDigits
  }).format(amount);
}

function formatFinanceCurrencySymbol(currency) {
  if (typeof currency !== 'string' || !currency.trim()) return '—';
  try {
    return new Intl.NumberFormat('ru-RU', {
      style: 'currency', currency
    }).formatToParts(0).find(part => part.type === 'currency')?.value || currency;
  } catch {
    return currency;
  }
}

function formatFinanceCurrencyLabel(currency) {
  if (typeof currency !== 'string' || !currency.trim()) return '—';
  const symbol = formatFinanceCurrencySymbol(currency);
  try {
    const name = new Intl.DisplayNames('ru-RU', {type: 'currency'}).of(currency);
    if (name && name.toUpperCase() !== currency.toUpperCase()) {
      const localizedName = name[0].toLocaleUpperCase('ru-RU') + name.slice(1);
      return `${localizedName} (${symbol})`;
    }
  } catch {
    // Unknown currencies remain visible by their original code.
  }
  return currency;
}

for (const [dimension, group] of Object.entries(financeGroups)) {
  group.search.addEventListener('input', () => {
    group.page = 1;
    renderFinanceGroup(dimension);
  });
  group.previous.addEventListener('click', () => {
    group.page = Math.max(1, group.page - 1);
    renderFinanceGroup(dimension);
  });
  group.next.addEventListener('click', () => {
    group.page += 1;
    renderFinanceGroup(dimension);
  });
}

let financeCurrency = '';
let financeChartPlatforms = [];
let financeChartCurrency = '';
const clearFinance = () => {
  financeRequestVersion += 1;
  financeExportData = null;
  financeExport.disabled = true;
  financeExportBlock.hidden = true;
  financeExportText.value = '';
  storeExpenseStatus.textContent = 'Журнал расходов не загружен.';
  financeSummary.replaceChildren();
  renderFinancialTrend(null, 'all', financeTrend);
  financeChart.replaceChildren();
  financeChartStatus.textContent = 'Диаграмма появится после загрузки отчёта.';
  financeGroupsTruncated = false;
  financeCurrency = '';
  financeChartPlatforms = [];
  financeChartCurrency = '';
  for (const group of Object.values(financeGroups)) {
    group.rows = [];
    group.page = 1;
    group.search.value = '';
    group.body.replaceChildren();
    group.status.textContent = '';
    group.pageLabel.textContent = 'Страница 1 из 1';
    group.previous.disabled = true;
    group.next.disabled = true;
  }
};
financePeriod.addEventListener('change', () => {
  clearFinance();
  financeStatus.textContent = 'Период изменён. Загрузите отчёт.';
});

function renderFinanceProfitChart(platforms, currency) {
  financeChart.replaceChildren();
  financeChartPlatforms = Array.isArray(platforms) ? platforms.slice(0, 10) : [];
  financeChartCurrency = currency;
  if (!Array.isArray(platforms) || platforms.length === 0) {
    financeChartStatus.textContent = 'Нет подтверждённых площадок для диаграммы.';
    return;
  }

  const rows = platforms.slice(0, 10).map(item => ({
    name: String(item.название ?? ''),
    rawProfit: String(item.прибыль ?? ''),
    profit: Number(item.прибыль)
  }));
  if (rows.some(row => !Number.isFinite(row.profit))) {
    financeChartStatus.textContent = 'Диаграмма недоступна: числовые значения выходят за допустимый диапазон.';
    return;
  }

  const minimum = Math.min(0, ...rows.map(row => row.profit));
  const maximum = Math.max(0, ...rows.map(row => row.profit));
  const span = maximum - minimum;
  if (!Number.isFinite(span)) {
    financeChartStatus.textContent = 'Диаграмма недоступна: числовые значения выходят за допустимый диапазон.';
    return;
  }

  const svgNamespace = 'http://www.w3.org/2000/svg';
  const createSvgElement = name => document.createElementNS(svgNamespace, name);
  const svg = createSvgElement('svg');
  const chartWidth = Math.max(320, financeChart.clientWidth || 820);
  const compact = chartWidth < 620;
  const desktopScale = compact ? 1 : chartWidth / 820;
  const rowHeight = compact ? 50 : 42;
  const plotLeft = compact ? 8 : 252 * desktopScale;
  const plotWidth = compact ? chartWidth - 16 : 360 * desktopScale;
  const valueLeft = compact ? chartWidth - 8 : 628 * desktopScale;
  const chartHeight = 20 + rows.length * rowHeight;
  const safeSpan = span || 1;
  const zeroX = plotLeft + (-minimum / safeSpan) * plotWidth;
  svg.setAttribute('viewBox', `0 0 ${chartWidth} ${chartHeight}`);
  svg.setAttribute('role', 'img');
  svg.setAttribute('aria-label', 'Прибыль по площадкам');

  const axis = createSvgElement('line');
  axis.setAttribute('class', 'ось-прибыли');
  axis.setAttribute('x1', String(zeroX));
  axis.setAttribute('x2', String(zeroX));
  axis.setAttribute('y1', '8');
  axis.setAttribute('y2', String(chartHeight - 8));
  svg.append(axis);

  rows.forEach((row, index) => {
    const y = 12 + index * rowHeight;
    const group = createSvgElement('g');
    group.setAttribute('role', 'listitem');
    group.setAttribute('aria-label', `${row.name}: ${row.rawProfit} ${currency}`);

    const label = createSvgElement('text');
    label.setAttribute('x', '8');
    label.setAttribute('y', String(y + (compact ? 14 : 17)));
    label.textContent = compact
      ? (row.name.length > Math.max(8, Math.floor(chartWidth * 0.045))
        ? `${row.name.slice(0, Math.max(7, Math.floor(chartWidth * 0.045) - 1))}…`
        : row.name)
      : (row.name.length > 30 ? `${row.name.slice(0, 29)}…` : row.name);
    const labelTitle = createSvgElement('title');
    labelTitle.textContent = row.name;
    label.append(labelTitle);

    const track = createSvgElement('rect');
    track.setAttribute('class', 'полоса-фона');
    track.setAttribute('x', String(plotLeft));
    track.setAttribute('y', String(y + (compact ? 24 : 2)));
    track.setAttribute('width', String(plotWidth));
    track.setAttribute('height', '16');
    track.setAttribute('rx', '4');

    const bar = createSvgElement('rect');
    const barWidth = row.profit === 0 ? 2 : Math.max(2, Math.abs(row.profit / safeSpan) * plotWidth);
    const profitClass = row.profit > 0
      ? 'положительная-прибыль'
      : row.profit < 0 ? 'отрицательная-прибыль' : 'нулевая-прибыль';
    bar.setAttribute('class', `столбец-прибыли ${profitClass}`);
    bar.setAttribute('x', String(row.profit < 0 ? zeroX - barWidth : zeroX));
    bar.setAttribute('y', String(y + (compact ? 24 : 2)));
    bar.setAttribute('width', String(barWidth));
    bar.setAttribute('height', '16');
    bar.setAttribute('rx', '4');

    const amount = createSvgElement('text');
    amount.setAttribute('class', 'значение-прибыли');
    amount.setAttribute('x', String(valueLeft));
    amount.setAttribute('y', String(y + (compact ? 14 : 17)));
    if (compact) amount.setAttribute('text-anchor', 'end');
    amount.textContent = formatFinanceAmount(row.rawProfit, currency);

    group.append(label, track, bar, amount);
    svg.append(group);
  });
  financeChart.append(svg);
  financeChartStatus.textContent = platforms.length > rows.length
    ? `Показаны первые ${rows.length} из ${platforms.length} площадок.`
    : `Показано площадок: ${rows.length}.`;
}

let financeChartResizeTimer;
window.addEventListener('resize', () => {
  if (!financeChartPlatforms.length) return;
  clearTimeout(financeChartResizeTimer);
  financeChartResizeTimer = setTimeout(
    () => renderFinanceProfitChart(financeChartPlatforms, financeChartCurrency),
    120
  );
});

financeButton.addEventListener('click', async () => {
  const token = tokenInput.value.trim();
  financeStatus.textContent = 'Загружаю финансовый отчёт…';
  clearFinance();
  const requestVersion = financeRequestVersion;
  try {
    const period = financePeriod.value;
    const response = await fetch(period === 'all' ? '/api/finance' : '/api/finance?period=' + encodeURIComponent(period), {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (requestVersion !== financeRequestVersion) return;
    if (!response.ok) {
      financeStatus.textContent = response.status === 401
        ? 'Токен не принят. Проверьте значение и повторите запрос.'
        : 'Финансовый отчёт временно недоступен.';
      return;
    }
    const data = await response.json();
    if (requestVersion !== financeRequestVersion) return;
    renderFinancialTrend(data, period, financeTrend);
    const expenses = data.расходы_магазина;
    if (expenses?.статус === 'готово') {
      const net = expenses.чистая_прибыль_магазина;
      storeExpenseStatus.textContent = `Общие расходы — ${formatFinanceAmount(expenses.сумма, expenses.валюта)} · записей: ${expenses.записей}. `
        + (net == null ? 'Прибыль магазина не подтверждена: нужны полные данные и совпадающая валюта.'
          : `Чистая прибыль магазина — ${formatFinanceAmount(net, expenses.валюта)}.`);
    } else {
      storeExpenseStatus.textContent = expenses?.статус === 'нужна_проверка'
        ? 'Журнал расходов требует проверки. Итог магазина не рассчитан.'
        : 'Журнал общих расходов недоступен. Итог магазина не рассчитан.';
    }
    if (data.статус === 'пусто') {
      if (expenses?.статус === 'готово') { financeExportData = data; financeExport.disabled = false; }
      financeStatus.textContent = 'Нет подтверждённых финансовых записей.';
      renderFinanceProfitChart([], '');
      return;
    }
    if (data.статус !== 'готово') {
      financeStatus.textContent = data.причина || 'Расчёт требует проверки.';
      return;
    }
    const summary = [
      ['Подтверждённых заказов', String(data.заказов)],
      ['Валюта', formatFinanceCurrencyLabel(data.валюта)],
      ['Выручка', formatFinanceAmount(data.выручка, data.валюта)],
      ['Себестоимость', formatFinanceAmount(data.себестоимость, data.валюта)],
      ['Комиссии', formatFinanceAmount(data.комиссии, data.валюта)],
      ['Прибыль после комиссий', formatFinanceAmount(data.прибыль, data.валюта)],
      ['Возвраты', data.возвраты == null ? 'Не подтверждены' : formatFinanceAmount(data.возвраты, data.валюта)],
      ['Прочие расходы', data.расходы == null ? 'Не подтверждены' : formatFinanceAmount(data.расходы, data.валюта)],
      ['Чистая прибыль по заказам', data.чистая_прибыль == null ? 'Не подтверждена' : formatFinanceAmount(data.чистая_прибыль, data.валюта)],
      ['Маржа после комиссий', formatPricingPercent(data.маржа_процентов)],
      ['Средний чек', data.средний_чек === null ? '—' : formatFinanceAmount(data.средний_чек, data.валюта)]
    ];
    for (const [label, value] of summary) {
      const row = document.createElement('tr');
      const labelCell = document.createElement('th');
      const financeCell = document.createElement('td');
      labelCell.scope = 'row';
      labelCell.textContent = label;
      financeCell.textContent = value;
      row.append(labelCell, financeCell);
      financeSummary.append(row);
    }
    renderFinanceGroups(data.группы, data.валюта, data.группы_обрезаны);
    financeExportData = data;
    financeExport.disabled = false;
    renderFinanceProfitChart(data.группы.площадки, data.валюта);
    financeStatus.textContent = data.группы_обрезаны
      ? 'Отчёт загружен; некоторые группировки ограничены первыми 100 строками.'
      : 'Отчёт загружен. Цены и финансовые записи не изменялись.';
  } catch {
    if (requestVersion !== financeRequestVersion) return;
    clearFinance();
    financeStatus.textContent = 'Не удалось получить финансовый отчёт.';
  }
});

function renderAutomationQueue(snapshot) {
  const queue = snapshot?.сводка_очереди;
  const fields = ['готово', 'отложено', 'обрабатывается', 'ручная_проверка'];
  if (!queue || fields.some((field) => !Number.isSafeInteger(queue[field]) || queue[field] < 0)) {
    automationQueueStatus.textContent = 'Агрегаты очереди Playerok не подтверждены.';
    return;
  }
  automationQueueStatus.textContent = `События Playerok: готово ${queue.готово}, отложено ${queue.отложено}, ` +
    `обрабатывается ${queue.обрабатывается}, ручная проверка ${queue.ручная_проверка}.`;
}

function markAutomationSettingsUnknown() {
  automationDeliveryStatus.textContent = 'Не подтверждено';
  automationDeliveryStatus.dataset.state = 'unknown';
  automationPricingStatus.textContent = 'Не подтверждено';
  automationPricingStatus.dataset.state = 'unknown';
  document.querySelector('#обзор-статус-автовыдачи').textContent = 'Не подтверждено';
  document.querySelector('#обзор-статус-автовыдачи').dataset.state = 'unknown';
  document.querySelector('#обзор-статус-публикации').textContent = 'Не подтверждено';
  document.querySelector('#обзор-статус-публикации').dataset.state = 'unknown';
  automationSettingsStatus.textContent = 'Настройки режима не подтверждены; безопасные состояния не предполагаются.';
}

function renderAutomationSettings(settings) {
  if (settings?.автовыдача !== false || settings?.изменение_цен_и_лотов !== false) {
    markAutomationSettingsUnknown();
    return;
  }
  automationDeliveryStatus.textContent = 'Выключена';
  automationDeliveryStatus.dataset.state = 'off';
  automationPricingStatus.textContent = 'Выключено';
  automationPricingStatus.dataset.state = 'off';
  document.querySelector('#обзор-статус-автовыдачи').textContent = 'Выключена';
  document.querySelector('#обзор-статус-автовыдачи').dataset.state = 'off';
  document.querySelector('#обзор-статус-публикации').textContent = 'Выключено';
  document.querySelector('#обзор-статус-публикации').dataset.state = 'off';
  automationSettingsStatus.textContent = 'Подтверждён безопасный режим панели: автовыдача и публикация изменений выключены.';
}

async function loadSettings(token, request) {
  markAutomationSettingsUnknown();
  settingsList.replaceChildren();
  settingsStatus.textContent = 'Получаю безопасные настройки режима…';
  try {
    const response = await fetch('/api/settings', {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (!response.ok) throw new Error('settings unavailable');
    const data = await response.json();
    if (request !== snapshotRequest) return;
    const sources = {
      demo: 'Синтетические данные',
      local_read_only: 'Явно указанный локальный каталог'
    };
    if (!Object.hasOwn(sources, data.режим) ||
        data.источник !== (data.режим === 'demo'
          ? 'синтетические данные'
          : 'явно указанный локальный каталог') ||
        data.только_чтение !== true || data.внешние_подключения !== false ||
        data.автовыдача !== false || data.изменение_цен_и_лотов !== false) {
      throw new Error('settings schema mismatch');
    }
    renderAutomationSettings(data);
    const values = [
      ['Режим', data.режим === 'demo' ? 'Демонстрационный режим' : 'Локальный режим, только чтение'],
      ['Источник данных', sources[data.режим]],
      ['Только чтение', 'Да'],
      ['Внешние подключения', 'Выключены'],
      ['Автовыдача', 'Выключена'],
      ['Изменение реальных цен и лотов', 'Выключено']
    ];
    for (const [label, value] of values) {
      const item = document.createElement('li');
      item.textContent = `${label}: ${value}`;
      settingsList.append(item);
    }
    settingsStatus.textContent = 'Настройки безопасного режима загружены. Конфигурация не изменялась.';
  } catch {
    if (request !== snapshotRequest) return;
    markAutomationSettingsUnknown();
    settingsList.replaceChildren();
    settingsStatus.textContent = 'Безопасные настройки режима временно недоступны.';
  }
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const request = ++snapshotRequest;
  currentOverview = null;
  ++catalogRequest;
  clearTimeout(catalogSearchTimer);
  resetCatalogResults();
  renderCatalogCounts(catalogFilters, null);
  renderCatalogCounts(catalogOverview, null);
  catalogStatus.textContent = 'Каталог не загружен.';
  catalogOverviewNote.textContent = 'Загрузка…';
  setNotificationCenterOpen(false);
  notificationCount.hidden = true;
  notificationCount.textContent = '0';
  notificationButton.setAttribute('aria-label', 'Открыть уведомления');
  notificationList.replaceChildren();
  overviewWarnings.replaceChildren();
  overviewOrders.replaceChildren();
  overviewOrdersStatus.textContent = 'Получаю заказы…';
  overviewCoreOrders.textContent = '';
  overviewActivity.replaceChildren();
  for (const metric of [overviewOrderTotal, ...overviewCoreOrderMetrics]) {
    metric.textContent = 'Загрузка…';
    delete metric.parentElement.dataset.attention;
  }
  for (const detail of overviewCoreOrderMetricDetails) detail.textContent = '';
  logsList.replaceChildren();
  logsStatus.textContent = 'Ожидаю новый снимок.';
  const token = tokenInput.value.trim();
  sessionStorage.setItem('dashboard-token', token);
  message.textContent = 'Получаю состояние…';
  message.dataset.state = 'loading';
  snapshotStatus.textContent = 'Обновляю снимок';
  snapshotStatus.dataset.state = 'loading';
  servicesStatus.textContent = 'Снимок сервисов: обновление…';
  servicesStatus.dataset.state = 'loading';
  try {
    const response = await fetch('/api/status', {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (request !== snapshotRequest) return;
    if (!response.ok) {
      snapshotStatus.textContent = response.status === 401 ? 'Доступ не подтверждён' : 'Снимок недоступен';
      snapshotStatus.dataset.state = 'error';
      renderServicesStatus(null);
      message.textContent = response.status === 401
        ? 'Токен не принят. Проверьте значение и повторите запрос.'
        : 'Состояние временно недоступно.';
      message.dataset.state = 'error';
      summary.hidden = true;
      tableScrollHint.hidden = true;
      navigation.hidden = true;
      if (response.status === 401) {
        revokeSteamProfiles();
        accessDetails.open = true;
      }
      return;
    }
    const data = await response.json();
    if (request !== snapshotRequest) return;
    renderServicesStatus(data);
    document.querySelector('#общий-статус').textContent = data.состояние;
    document.querySelector('#очередь').textContent = renderCount(data.очередь);
    document.querySelector('#ошибки').textContent = renderCount(data.ошибки);
    document.querySelector('#доступные-сеты').textContent = renderCount(data.доступные_сеты);
    document.querySelector('#заказы-funpay').textContent = renderCount(data.записи_заказов_funpay);
    const queue = data.сводка_очереди;
    document.querySelector('#сводка-очереди').textContent = queue
      ? `Очередь Playerok: готово ${queue.готово}, отложено ${queue.отложено}, ` +
        `обрабатывается ${queue.обрабатывается}, ручная проверка ${queue.ручная_проверка}, ` +
        `завершено ${queue.завершено}.`
      : 'Сводка очереди Playerok: не подтверждена.';
    const coreWarehouse = data.сводка_склада_ядра;
    document.querySelector('#склад-ядра').textContent = coreWarehouse
      ? `Локальный склад торгового ядра: свободно ${coreWarehouse.доступно}, резерв ${coreWarehouse.зарезервировано}, ` +
        `использовано ${coreWarehouse.использовано}, ручная проверка ${coreWarehouse.ручная_проверка}.`
      : 'Локальный склад торгового ядра: не подтверждён.';
    document.querySelector('#обновлено').textContent =
      `Обновлено (UTC): ${formatTimeUtc(data.обновлено)}`;
    const list = document.querySelector('#компоненты');
    list.replaceChildren();
    for (const component of data.компоненты) {
      const item = document.createElement('li');
      const name = document.createElement('span');
      const state = document.createElement('strong');
      const details = document.createElement('small');
      name.textContent = component.имя;
      state.textContent = component.состояние;
      state.className = component.состояние;
      details.textContent = component.подробности || '';
      item.append(name, state, details);
      list.append(item);
    }
    const componentByPrefix = prefix => data.компоненты.find(component =>
      typeof component.имя === 'string' &&
      (component.имя === prefix || component.имя.startsWith(`${prefix} `))
    );
    const backupStatus = componentByPrefix('Резервная копия');
    document.querySelector('#статус-последней-копии').textContent = backupStatus
      ? `Последняя найденная резервная копия: ${backupStatus.состояние}. ${backupStatus.подробности || ''}`
      : 'Последняя найденная резервная копия: не подтверждена.';
    const updateRecoveryStatus = componentByPrefix('Восстановление обновления');
    document.querySelector('#статус-восстановления-обновлений').textContent = updateRecoveryStatus
      ? `Восстановление обновления: ${updateRecoveryStatus.состояние}. ${updateRecoveryStatus.подробности || ''}`
      : 'Восстановление обновления: не подтверждено.';
    const playerokQueue = data.сводка_очереди;
    const playerokQueueCounters = [
      ['готово', 'счётчик-playerok-готово'],
      ['отложено', 'счётчик-playerok-отложено'],
      ['обрабатывается', 'счётчик-playerok-обрабатывается'],
      ['ручная_проверка', 'счётчик-playerok-ручная-проверка'],
      ['завершено', 'счётчик-playerok-завершено'],
    ];
    for (const [field, elementId] of playerokQueueCounters) {
      document.querySelector(`#${elementId}`).textContent = playerokQueue
        ? renderCount(playerokQueue[field])
        : 'не подтверждено';
    }
    const playerokNotifications = data.уведомления_playerok;
    const playerokNotificationCounters = [
      ['ожидают_отправки', 'счётчик-уведомлений-playerok-pending'],
      ['отправляются', 'счётчик-уведомлений-playerok-sending'],
      ['ручная_проверка', 'счётчик-уведомлений-playerok-manual-review'],
    ];
    for (const [field, elementId] of playerokNotificationCounters) {
      document.querySelector(`#${elementId}`).textContent = playerokNotifications
        ? renderCount(playerokNotifications[field])
        : 'не подтверждено';
    }
    renderPlatformStatus(
      'funpay',
      componentByPrefix('FunPay'),
      renderCount(data.записи_заказов_funpay)
    );
    renderPlatformStatus(
      'playerok',
      componentByPrefix('Playerok'),
      playerokQueue
        ? 'Сводка содержит агрегированные числа событий из локального снимка.'
        : 'Сводка очереди не подтверждена.'
    );
    renderPlatformStatus(
      'steam',
      componentByPrefix('Steam'),
      `Доступные Steam-сеты: ${renderCount(data.доступные_сеты)}.`
    );
    const pluginList = document.querySelector('#модули');
    const pluginStatus = document.querySelector('#статус-модулей');
    pluginList.replaceChildren();
    if (!data.модули) {
      pluginStatus.textContent = 'Каталог модулей не подключён.';
    } else if (data.модули.доступность !== 'доступна') {
      pluginStatus.textContent = 'Список модулей временно недоступен.';
    } else if (data.модули.манифесты.length === 0) {
      pluginStatus.textContent = 'Манифесты модулей не зарегистрированы.';
    } else {
      pluginStatus.textContent = 'Только просмотр манифестов; код не запускается.';
      for (const plugin of data.модули.манифесты) {
        const item = document.createElement('li');
        item.className = 'карточка-манифеста';
        const header = document.createElement('div');
        header.className = 'карточка-манифеста-шапка';
        const title = document.createElement('h4');
        title.textContent = plugin.название;
        const version = document.createElement('span');
        version.className = 'карточка-манифеста-версия';
        version.textContent = `Версия ${plugin.версия}`;
        const status = document.createElement('span');
        status.className = 'карточка-манифеста-статус';
        status.textContent = plugin.статус === 'отклонён' ? 'Отклонён' : 'Только манифест';
        if (plugin.статус === 'отклонён') status.dataset.status = 'rejected';
        header.append(title, version, status);
        const fields = document.createElement('dl');
        fields.className = 'карточка-манифеста-поля';
        for (const [label, rawValue] of [
          ['Доверие', plugin.доверие],
          ['Права', plugin.права],
          ['Зависимости', plugin.зависимости],
        ]) {
          const field = document.createElement('div');
          const term = document.createElement('dt');
          term.textContent = label;
          const description = document.createElement('dd');
          const value = typeof rawValue === 'string' ? rawValue : 'Не указано';
          description.textContent = value.length
            ? value[0].toLocaleUpperCase('ru-RU') + value.slice(1)
            : value;
          field.append(term, description);
          fields.append(field);
        }
        item.append(header, fields);
        if (plugin.статус === 'отклонён') {
          const error = document.createElement('p');
          error.className = 'карточка-манифеста-ошибка';
          error.textContent = plugin.детали;
          item.append(error);
        }
        pluginList.append(item);
      }
      if (data.модули.скрыто > 0) {
        const item = document.createElement('li');
        item.textContent = `Ещё скрыто записей: ${data.модули.скрыто}`;
        pluginList.append(item);
      }
    }
    const installedList = document.querySelector('#установленные-модули');
    const installedStatus = document.querySelector('#статус-установленных-модулей');
    const installedDescription = document.querySelector('#описание-установленных-модулей');
    installedList.replaceChildren();
    const installed = data.установленные_модули;
    if (!installed || installed.доступность === 'неизвестна') {
      installedStatus.textContent = 'Состояние списка пока недоступно.';
      installedDescription.textContent = 'Панель не смогла подтвердить список модулей. Проверьте раздел журналов.';
    } else if (installed.доступность === 'не настроена') {
      installedStatus.textContent = 'Пока нет подключённых модулей.';
      installedDescription.textContent = 'Локальный список ещё не настроен. Каталог справа доступен для ознакомления; установка и запуск пока недоступны.';
    } else if (installed.модули.length === 0) {
      installedStatus.textContent = 'Пока нет подключённых модулей.';
      installedDescription.textContent = 'В локальном списке нет пакетов. Каталог справа доступен для просмотра; установка и запуск отключены.';
    } else {
      installedStatus.textContent = 'Список подключённых модулей.';
      installedDescription.textContent = 'Только просмотр: код расширений не исполняется.';
      for (const plugin of installed.модули) {
        const item = document.createElement('li');
        item.textContent = `${plugin.название} ${plugin.версия} — ${plugin.включён ? 'включён' : 'отключён'}; целостность: ${plugin.целостность}; код не запускается`;
        installedList.append(item);
      }
      if (installed.скрыто > 0) {
        const item = document.createElement('li');
        item.textContent = `Ещё скрыто записей: ${installed.скрыто}`;
        installedList.append(item);
      }
    }
    summary.hidden = false;
    navigation.hidden = false;
    updateNavigationScrollCue();
    activateDashboardPage(pageFromLocation());
    void loadSettings(token, request);
    currentOverview = {
      token, snapshot: data,
      orders: Promise.all([
        получитьJsonТолькоЧтение('/api/orders?limit=5', token),
        получитьJsonТолькоЧтение('/api/orders/summary', token),
      ]),
    };
    void получитьJsonТолькоЧтение('/api/inventory/history?limit=3', token).then(history => {
      if (request === snapshotRequest) renderOverviewActivity(history);
    });
    const catalogAtRefresh = catalogRequest;
    void получитьJsonТолькоЧтение('/api/catalog/summary', token).then(counts => {
      if (request !== snapshotRequest) return;
      renderCatalogCounts(catalogOverview, counts);
      if (catalogRequest === catalogAtRefresh) renderCatalogCounts(catalogFilters, counts);
    });
    await loadHomeOverview(currentOverview);
    if (request !== snapshotRequest) return;
    message.textContent = 'Снимок состояния обновлён.';
    message.dataset.state = 'success';
    snapshotStatus.textContent = 'Снимок получен';
    snapshotStatus.dataset.state = 'ok';
    accessDetails.open = false;
    await loadLogs(token);
    if (request !== snapshotRequest) return;
    if (demoAutoLoad) {
      const demoSections = [
        ordersButton, catalogButton, inventoryButton,
        financeButton, marketButton, comparisonButton
      ];
      for (const button of demoSections) {
        button.click();
      }
    }
  } catch {
    if (request !== snapshotRequest) return;
    summary.hidden = true;
    tableScrollHint.hidden = true;
    navigation.hidden = true;
    message.textContent = 'Не удалось подключиться к локальной панели.';
    message.dataset.state = 'error';
    snapshotStatus.textContent = 'Снимок недоступен';
    snapshotStatus.dataset.state = 'error';
    servicesStatus.textContent = 'Снимок сервисов: недоступен';
    servicesStatus.dataset.state = 'error';
  }
});

async function loadLogs(token, request = snapshotRequest) {
  logsStatus.textContent = 'Загружаю журналы…';
  logsList.replaceChildren();
  try {
    const response = await fetch('/api/logs', {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (request !== snapshotRequest) return;
    if (!response.ok) {
      logsStatus.textContent = response.status === 401
        ? 'Токен не принят. Повторно запросите состояние.'
        : 'Просмотр журналов временно недоступен.';
      return;
    }
    const data = await response.json();
    if (request !== snapshotRequest) return;
    const files = Array.isArray(data.журналы) ? data.журналы : [];
    if (files.length === 0) {
      logsStatus.textContent = 'Разрешённых журналов пока нет.';
      return;
    }
    for (const log of files) {
      if (!log || typeof log.имя !== 'string') continue;
      const card = document.createElement('article');
      const heading = document.createElement('h3');
      const details = document.createElement('small');
      const content = document.createElement('pre');
      heading.textContent = log.имя;
      const meta = [];
      if (typeof log.изменено === 'string') meta.push(`Обновлён: ${log.изменено}`);
      if (log.обрезано === true) meta.push('Показан ограниченный хвост журнала.');
      if (log.синтетические === true) meta.push('Синтетические данные демо-режима.');
      if (typeof log.ошибка === 'string') meta.push(log.ошибка);
      details.textContent = meta.join(' ');
      content.textContent = Array.isArray(log.строки)
        ? log.строки.filter(line => typeof line === 'string').join('\\n')
        : '';
      card.append(heading, details, content);
      logsList.append(card);
    }
    logsStatus.textContent = 'Журналы загружены. Данные не изменялись.';
  } catch {
    if (request !== snapshotRequest) return;
    logsStatus.textContent = 'Не удалось получить журналы.';
  }
}

logsButton.addEventListener('click', () => loadLogs(tokenInput.value.trim()));

comparisonButton.addEventListener('click', async () => {
  const token = tokenInput.value.trim();
  comparison.textContent = 'Загружаю сравнение…';
  try {
    const response = await fetch('/api/suppliers/compare', {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (!response.ok) {
      comparison.textContent = response.status === 401
        ? 'Токен не принят. Проверьте значение и повторите запрос.'
        : 'Сравнение поставщиков временно недоступно.';
      return;
    }
    const data = await response.json();
    renderSupplierComparison(data.текст);
  } catch {
    comparison.textContent = 'Не удалось получить сравнение поставщиков.';
  }
});

function refreshSteamAccountGroups() {
  const selected = steamAccountGroupFilter.value;
  const groups = [...new Set([...steamAccountsBody.children].map(row => row.dataset.groupName).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b, 'ru'));
  steamAccountGroupFilter.replaceChildren(
    new Option('Все группы', 'all'), new Option('Без группы', 'empty'),
    ...groups.map(group => new Option(group, `group:${group}`))
  );
  steamAccountGroupFilter.value = [...steamAccountGroupFilter.options].some(option => option.value === selected)
    ? selected : 'all';
}
function renderSteamAccountFilters(updateStatus = true) {
  const query = steamAccountSearch.value.trim().toLocaleLowerCase('ru');
  const identityState = steamAccountIdentityFilter.value;
  const group = steamAccountGroupFilter.value;
  const sort = steamAccountSort.value;
  const rows = [...steamAccountsBody.querySelectorAll('tr')];
  rows.sort((a, b) => {
    if (sort === 'original') return Number(a.dataset.originalIndex) - Number(b.dataset.originalIndex);
    if (sort === 'group') return a.dataset.groupName.localeCompare(b.dataset.groupName, 'ru')
      || a.dataset.profileName.localeCompare(b.dataset.profileName, 'ru');
    const result = a.dataset.profileName.localeCompare(b.dataset.profileName, 'ru');
    return sort === 'name-desc' ? -result : result;
  });
  steamAccountsBody.append(...rows);
  let visible = 0;
  for (const row of rows) {
    const matchesText = row.textContent.toLocaleLowerCase('ru').includes(query);
    const matchesState = identityState === 'all' || row.dataset.identityState === identityState;
    const matchesGroup = group === 'all' || (group === 'empty' ? !row.dataset.groupName
      : group === `group:${row.dataset.groupName}`);
    row.hidden = !matchesText || !matchesState || !matchesGroup;
    if (!row.hidden) visible += 1;
  }
  const total = steamAccountsBody.children.length;
  if (total && updateStatus) setSteamAccountsStatus(`Найдено: ${visible} из ${total} профилей.`);
}
steamAccountSearch.addEventListener('input', renderSteamAccountFilters);
steamAccountIdentityFilter.addEventListener('change', renderSteamAccountFilters);
steamAccountGroupFilter.addEventListener('change', renderSteamAccountFilters);
steamAccountSort.addEventListener('change', renderSteamAccountFilters);
function steamProfileHolds(counts) {
  if (!counts || !['резервов', 'карточек', 'на_проверке', 'неизвестных_выдач'].every(
    key => Number.isSafeInteger(counts[key]) && counts[key] >= 0
  )) return null;
  if (counts.резервов > counts.карточек || Boolean(counts.резервов) !== Boolean(counts.карточек)
      || counts.неизвестных_выдач > counts.на_проверке) return null;
  return counts;
}
const steamImport = document.querySelector('#импорт-профилей-steam');
const importFile = steamImport.querySelector('input');
const importClear = steamImport.querySelector('[data-import="clear"]');
const importSample = steamImport.querySelector('[data-import="sample"]');
const importStatus = steamImport.querySelector('[role="status"]');
const importRows = steamImport.querySelector('tbody');
const draftPanel = steamImport.querySelector('#черновики-профилей-steam');
const draftImport = draftPanel.querySelector('[data-draft="import"]');
const draftLoad = draftPanel.querySelector('[data-draft="load"]');
const steamProfileDraftStatus = draftPanel.querySelector('[data-draft-status]');
const draftList = draftPanel.querySelector('[data-draft-list]');
const draftsEnabled = steamImport.dataset.drafts === 'true';
let draftRaw = null, draftVersion = null, draftBusy = false, draftRequest = 0;
const draftSelected = new Set();
draftPanel.hidden = !draftsEnabled;
const importReasons = new Set(""" + json.dumps(sorted(импорт_steam.ПРИЧИНЫ), ensure_ascii=False) + """);
const importSize = """ + str(импорт_steam.МАКСИМУМ_БАЙТ) + """;
const importBlocked = new RegExp(""" + json.dumps(импорт_steam.ШАБЛОН_ЗАПРЕТА, ensure_ascii=False) + """, 'i');
const importCount = """ + str(импорт_steam.МАКСИМУМ_ПРОФИЛЕЙ) + r""";
let importGeneration = 0;
const trialButton = steamImport.querySelector('[data-import="trial"]');
const trialApply = steamImport.querySelector('[data-import="apply"]');
const trialUndo = steamImport.querySelector('[data-import="undo"]');
let trialRevision = null;
trialButton.hidden = !demoAutoLoad;
trialButton.addEventListener('click', () => runTrialImport('сравнить'));
trialApply.addEventListener('click', () => runTrialImport('добавить'));
trialUndo.addEventListener('click', () => runTrialImport('отменить'));
async function runTrialImport(action) {
  if (!demoAutoLoad || (action !== 'сравнить' && !trialRevision)) return;
  const request = {действие:action};
  if (action !== 'сравнить') request.версия = trialRevision;
  clearSteamImport();
  let generation = importGeneration;
  const token = tokenInput.value.trim();
  const current = () => generation === importGeneration && tokenInput.value.trim() === token;
  importClear.disabled = false;
  importStatus.textContent = 'Проверяем пробные профили…';
  let error = 'Не удалось подтвердить результат. Нажмите «Пробный импорт», чтобы проверить состояние.';
  try {
    const response = await fetch('/api/steam/account-import-demo', {
      method:'POST', cache:'no-store', mode:'same-origin', redirect:'error',
      headers:{Authorization:'Bearer ' + token, 'Content-Type':'application/json'}, body:JSON.stringify(request)
    });
    if (!current()) return;
    if (response.status === 401) {
      revokeSteamProfiles();
      importStatus.textContent = 'Доступ не подтверждён.';
      importStatus.className = 'ошибка';
      return;
    }
    if (response.status === 409) error = 'Профили изменились. Нажмите «Пробный импорт» для повторной сверки.';
    if (!response.ok) throw Error();
    const data = await response.json();
    if (!current()) return;
    const added = data?.состояние === 'добавлено';
    if (!data || (!added && data.состояние !== 'готово')
        || typeof data.версия !== 'string' || !/^[a-f0-9]{32}$/.test(data.версия)
        || data.версия === request.версия || (action !== 'сравнить' && added !== (action === 'добавить'))
        || JSON.stringify(data.профили) !== '["ДЕМО: Хранилище","ДЕМО: Витрина"]') throw Error();
    if (action !== 'сравнить' || added !== Boolean(steamAccountsBody.querySelector('[data-trial]'))
        || (added && data.версия !== loadedTrialRevision)) {
      const refresh = loadSteamAccounts();
      generation = importGeneration;
      await refresh;
      if (!current()) return;
      if (!steamAccountsBody.children.length || steamAccountsBody.querySelectorAll('[data-trial]').length !== (added ? 2 : 0)
          || (added && loadedTrialRevision !== data.версия)) {
        throw Error();
      }
    }
    importClear.disabled = false;
    trialRevision = data.версия;
    trialApply.hidden = added;
    trialUndo.hidden = !added;
    const description = '«Хранилище» и «Витрина»';
    importStatus.textContent = added
      ? 'Добавлены ' + description + '. Они видны только в этом демо. Подключение к ASF отключено.'
      : (action === 'отменить' ? 'Импорт отменён. ' : '') +
        'Можно добавить ' + description + ' до закрытия демо. Активный профиль останется прежним.';
  } catch {
    if (!current()) return;
    importClear.disabled = false;
    importStatus.className = 'ошибка';
    importStatus.textContent = error;
  }
}
function safeTrialLabel(value, limit) {
  return value.length <= limit && value.normalize('NFKC').length <= limit
    && safeProfileText(value) && !/[^\p{L}\p{N} _–—,():-]/u.test(value);
}
async function saveTrialLabels(reset) {
  if (!editableTrial() || steamAccountMetadataSubmit.disabled) return;
  const profile = steamAccountMetadataProfile.value;
  const request = {действие:reset ? 'сбросить_метки' : 'изменить_метки', версия:loadedTrialRevision, профиль:profile};
  if (!reset) {
    request.группа = steamAccountMetadataGroup.value;
    request.роль = steamAccountMetadataRole.value;
    if (!safeTrialLabel(request.группа,64) || !safeTrialLabel(request.роль,48)) {
      steamAccountMetadataStatus.textContent = 'Проверьте названия. Используйте буквы, цифры и пробелы без ссылок и секретов.';
      return;
    }
  }
  const access = tokenInput.value.trim();
  let generation = steamAccountsLoadGeneration;
  const current = () => generation === steamAccountsLoadGeneration && access === tokenInput.value.trim();
  const groupFilter = steamAccountGroupFilter.value;
  const hadUndo = !trialUndo.hidden;
  updateTrialFields(true);
  steamAccountMetadataStatus.textContent = 'Сверяем пробные профили…';
  let confirmed = null, conflict = false;
  try {
    const response = await fetch('/api/steam/account-import-demo', {
      method:'POST', cache:'no-store', mode:'same-origin', redirect:'error',
      headers:{Authorization:'Bearer ' + access, 'Content-Type':'application/json'}, body:JSON.stringify(request)
    });
    if (!current()) return;
    if (response.status === 401) return revokeSteamProfiles();
    if (response.status === 400) {
      updateTrialFields();
      steamAccountMetadataStatus.textContent = 'Проверьте значения группы и роли.';
      return;
    }
    conflict = response.status === 409;
    if (response.ok) {
      const result = await response.json();
      if (result?.состояние === 'добавлено' && typeof result.версия === 'string'
          && /^[a-f0-9]{32}$/.test(result.версия) && result.версия !== request.версия) confirmed = result.версия;
    }
  } catch {
    // Ответ мог потеряться уже после изменения меток. Повторно запросим список без записи.
  }
  if (!current()) return;
  const refresh = loadSteamAccounts();
  generation = steamAccountsLoadGeneration;
  await refresh;
  if (!current() || !steamAccountsBody.children.length) return;
  if (!loadedTrialRevision || !steamAccountMetadataRecords.has(profile)) {
    steamAccountMetadataStatus.textContent = 'Пробный импорт отменён. Список обновлён.';
    return;
  }
  steamAccountMetadataProfile.value = profile;
  renderSteamAccountMetadata(profile);
  updateTrialFields();
  if ([...steamAccountGroupFilter.options].some(o => o.value === groupFilter)) steamAccountGroupFilter.value = groupFilter;
  renderSteamAccountFilters();
  if (hadUndo) {
    trialRevision = loadedTrialRevision;
    trialUndo.hidden = false;
    importClear.disabled = false;
    importStatus.textContent = 'Пробные профили добавлены только в эту демонстрацию.';
  }
  const result = steamAccountMetadataRecords.get(profile);
  const matches = reset ? result.группа === 'ДЕМО: Пробный импорт' && !result.роль
    : result.группа === request.группа.trim() && result.роль === request.роль.trim();
  steamAccountMetadataStatus.textContent = conflict || (confirmed && confirmed !== loadedTrialRevision)
    ? 'Профили изменились в другом окне. Список обновлён. Проверьте текущие метки.'
    : !confirmed || !matches ? 'Список обновлён. Подтверждение не получено, проверьте текущие метки.'
    : reset ? 'Исходные метки восстановлены.' : 'Сохранено в демо. Рабочие данные не менялись.';
}
function clearSteamImport() {
  importGeneration++;
  draftRaw = null;
  draftSelected.clear();
  draftImport.disabled = true;
  trialRevision = null;
  trialApply.hidden = true;
  trialUndo.hidden = true;
  importFile.value = '';
  importRows.replaceChildren();
  importRows.closest('div').hidden = true;
  importClear.disabled = true;
  importStatus.className = '';
  importStatus.textContent = 'До 100 профилей и 64 КБ. Не выбирайте файлы ASF, пароли или ключи доступа.';
}
function safeProfileText(value) {
  if (typeof value !== 'string' || Array.from(value).length > 80) return false;
  const text = value.normalize('NFKC');
  return Array.from(text).length <= 80 && !/[\p{Cc}\p{Cf}\p{Cs}]/u.test(value) && !importBlocked.test(text);
}
function profileFileCount(raw) {
  const data = JSON.parse(raw);
  const object = v => v !== null && typeof v === 'object' && !Array.isArray(v);
  if (!object(data) || !object(data.accounts) || Object.keys(data).some(k => !['active','accounts'].includes(k))
      || (data.active != null && (!safeProfileText(data.active) || !Object.hasOwn(data.accounts, data.active)))) return 0;
  const profiles = Object.entries(data.accounts);
  if (!profiles.length || profiles.length > importCount) return 0;
  let keys = Object.keys(data).length + profiles.length;
  for (const [name, account] of profiles) {
    if (!safeProfileText(name) || !object(account)) return 0;
    for (const [key, value] of Object.entries(account)) {
      if (!['steam_id','display_name','asf_bot'].includes(key) || !safeProfileText(value)) return 0;
      keys++;
    }
  }
  // JSON.parse оставляет последнее значение повторного ключа. Считаем ключи и в исходном тексте.
  const sourceKeys = raw.match(/"(?:\\.|[^"\\])*"\s*:/g) || [];
  return sourceKeys.length === keys ? profiles.length : 0;
}
function renderImportRows(data, count, raw) {
  if (!data || Object.keys(data).length !== (draftsEnabled ? 4 : 3) || data.режим !== (demoAutoLoad ? 'demo' : 'local_read_only')
      || !['загружен', 'нет_файла'].includes(data.источник)
      || !Array.isArray(data.строки) || data.строки.length !== count
      || data.строки.some(row => !Array.isArray(row) || new Set(row).size !== row.length
        || row.some(reason => !importReasons.has(reason)) || (row.includes('Уже есть') && row.length !== 1))
      || (draftsEnabled && (!Array.isArray(data.профили) || data.профили.length !== count
          || data.профили.some(name => !safeProfileText(name))))) {
    throw Error();
  }
  const fragment = document.createDocumentFragment();
  let issues = 0;
  data.строки.forEach((reasons, index) => {
    const row = document.createElement('tr');
    const same = reasons[0] === 'Уже есть';
    const conflict = reasons.length > 0 && !same;
    if (conflict) issues++;
    const values = [draftsEnabled ? data.профили[index] : String(index + 1), same ? 'Уже есть' : conflict ? 'Нужна проверка' : 'Новый профиль',
      same ? 'Данные совпадают' : conflict ? reasons.join(' · ') : 'Совпадений нет'];
    ['Запись','Результат','Подробности'].forEach((label, i) => {
      const cell = row.insertCell();
      cell.dataset.label = label;
      cell.textContent = values[i];
    });
    if (draftsEnabled && !same && !conflict) {
      const check = document.createElement('input');
      check.type = 'checkbox';
      check.setAttribute('aria-label', 'Выбрать профиль ' + data.профили[index]);
      check.addEventListener('change', () => {
        if (check.checked) draftSelected.add(index); else draftSelected.delete(index);
        draftImport.disabled = draftBusy || !draftVersion || !draftRaw || !draftSelected.size;
      });
      row.cells[0].prepend(check, ' ');
    }
    row.cells[1].className = conflict ? 'предупреждение' : same ? 'неизвестно' : 'ok';
    fragment.append(row);
  });
  importRows.replaceChildren(fragment);
  if (draftsEnabled) draftRaw = raw;
  importRows.closest('div').hidden = false;
  importStatus.textContent = (data.источник === 'нет_файла' ? 'Файла текущих профилей нет. ' : '')
    + 'Записей в файле — ' + count + '. Требуют проверки — ' + issues + '. Порядок сохранён. Изменений нет.';
}
async function previewSteamImport(file) {
  clearSteamImport();
  const generation = importGeneration;
  const token = tokenInput.value.trim();
  const current = () => generation === importGeneration && tokenInput.value.trim() === token;
  importClear.disabled = false;
  importStatus.textContent = 'Проверяем профили…';
  let error = 'Файл отклонён. Проверьте формат JSON, размер и состав полей.';
  try {
    if (!file || file.size < 1 || file.size > importSize) throw Error();
    const raw = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(await file.arrayBuffer());
    if (!current()) return;
    const count = profileFileCount(raw);
    if (!count) throw Error();
    error = 'Доступ не подтверждён. Проверьте локальный токен.';
    if (!token) throw Error();
    error = 'Связь с панелью прервана. Повторите проверку.';
    const response = await fetch('/api/steam/account-import-preview', {
      method:'POST', cache:'no-store', mode:'same-origin', redirect:'error',
      headers:{Authorization:'Bearer ' + token, 'Content-Type':'application/json'}, body:raw
    });
    if (!current()) return;
    if (!response.ok) {
      if (response.status === 401) {
        revokeSteamProfiles();
        importStatus.textContent = 'Доступ не подтверждён. Проверьте локальный токен.';
        importStatus.className = 'ошибка';
        return;
      }
      if (response.status === 400) error = 'Файл отклонён. Проверьте состав полей и повторы ключей.';
      if (response.status === 503) error = 'Не удалось прочитать текущие профили. Сравнение остановлено.';
      throw Error();
    }
    error = 'Ответ не прошёл проверку. Повторите сравнение.';
    const data = await response.json();
    if (current()) renderImportRows(data, count, raw);
  } catch {
    if (!current()) return;
    importStatus.textContent = error;
    importStatus.className = 'ошибка';
  }
}
function updateDraftButtons() {
  draftPanel.querySelectorAll('button').forEach(button => { button.disabled = draftBusy; });
  draftImport.disabled = draftBusy || !draftVersion || !draftRaw || !draftSelected.size;
}
function validDraftSnapshot(data) {
  if (!data || Object.keys(data).length !== 2 || typeof data.версия !== 'string'
      || !/^[a-f0-9]{64}$/.test(data.версия) || !Array.isArray(data.профили)
      || data.профили.length > 100) return false;
  const names = new Set();
  return data.профили.every(row => {
    if (!row || Object.keys(row).length !== 6
        || !['имя','steam_id','asf_bot','display_name','группа','роль'].every(k => safeProfileText(row[k]))
        || !/^[0-9]{17}$/.test(row.steam_id) || !row.имя || !row.asf_bot || !row.display_name
        || !safeTrialLabel(row.группа,64) || !safeTrialLabel(row.роль,48) || names.has(row.имя)) return false;
    names.add(row.имя);
    return true;
  });
}
function renderDrafts(data) {
  const fragment = document.createDocumentFragment();
  for (const profile of data.профили) {
    const form = document.createElement('form');
    form.className = 'профили-выбор';
    const title = document.createElement('strong');
    title.textContent = profile.display_name === profile.имя ? profile.имя : profile.display_name + ' · ' + profile.имя;
    form.append(title);
    for (const [key,label,limit] of [['группа','Группа',64],['роль','Роль',48]]) {
      const field = document.createElement('label');
      field.textContent = label;
      const input = document.createElement('input');
      input.name = key;
      input.maxLength = limit;
      input.value = profile[key];
      field.append(input);
      form.append(field);
    }
    const save = document.createElement('button');
    save.type = 'submit';
    save.textContent = 'Сохранить метки';
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.textContent = 'Удалить черновик';
    remove.addEventListener('click', () => {
      if (confirm('Удалить выбранный черновик из проекта?')) runDraftAction({действие:'remove',имена:[profile.имя],версия:draftVersion});
    });
    form.addEventListener('submit', event => {
      event.preventDefault();
      const group = form.elements.namedItem('группа').value;
      const role = form.elements.namedItem('роль').value;
      if (!safeTrialLabel(group,64) || !safeTrialLabel(role,48)) {
        steamProfileDraftStatus.textContent = 'Проверьте метки. Используйте буквы, цифры и пробелы без ссылок и секретов.';
        return;
      }
      runDraftAction({действие:'labels',имя:profile.имя,группа:group,роль:role,версия:draftVersion});
    });
    form.append(save, remove);
    fragment.append(form);
  }
  draftList.replaceChildren(fragment);
  updateDraftButtons();
}
async function runDraftAction(request) {
  if (!draftsEnabled || draftBusy) return;
  const token = tokenInput.value.trim();
  if (!token) { steamProfileDraftStatus.textContent = 'Укажите токен доступа.'; return; }
  const id = ++draftRequest;
  const generation = importGeneration;
  const current = () => id === draftRequest && tokenInput.value.trim() === token;
  draftBusy = true;
  updateDraftButtons();
  steamProfileDraftStatus.textContent = 'Проверяем черновики…';
  let message = 'Не удалось подтвердить результат. Загрузите черновики заново.';
  try {
    const response = await fetch('/api/steam/profile-drafts', {
      method:'POST', cache:'no-store', mode:'same-origin', redirect:'error',
      headers:{Authorization:'Bearer ' + token,'Content-Type':'application/json'}, body:JSON.stringify(request)
    });
    if (!current()) return;
    if (response.status === 401) message = 'Доступ не подтверждён. Проверьте токен.';
    if (response.status === 409) message = 'Профили или черновики изменились. Загрузите черновики и повторите проверку.';
    if (response.status === 400) message = 'Данные отклонены. Проверьте выбранные профили и метки.';
    if (!response.ok) throw Error();
    const data = await response.json();
    if (!current() || !validDraftSnapshot(data)) throw Error();
    draftVersion = data.версия;
    renderDrafts(data);
    if (request.действие === 'import' && generation === importGeneration) clearSteamImport();
    steamProfileDraftStatus.textContent = request.действие === 'snapshot'
      ? 'Черновиков загружено — ' + data.профили.length + '.'
      : 'Изменения сохранены в проектных черновиках. Действующие профили не менялись.';
  } catch {
    if (!current()) return;
    draftVersion = null;
    steamProfileDraftStatus.textContent = message;
  } finally {
    if (current()) { draftBusy = false; updateDraftButtons(); }
  }
}
draftLoad.addEventListener('click', () => runDraftAction({действие:'snapshot'}));
draftImport.addEventListener('click', () => {
  if (draftRaw && draftVersion && draftSelected.size) {
    runDraftAction({действие:'import',файл:draftRaw,выбраны:[...draftSelected].sort((a,b) => a-b),версия:draftVersion});
  }
});
tokenInput.addEventListener('input', () => {
  draftRequest++;
  draftBusy = false;
  draftVersion = null;
  draftList.replaceChildren();
  steamProfileDraftStatus.textContent = 'Черновики ещё не загружены.';
  updateDraftButtons();
});
importSample.hidden = !demoAutoLoad;
importSample.addEventListener('click', () => {
  if (!demoAutoLoad) return;
  previewSteamImport(new Blob([JSON.stringify({accounts:{
    'demo-primary':{steam_id:'DEMO-STEAM-001',asf_bot:'DemoPrimary',display_name:'ДЕМО: Основной профиль'},
    'demo-storage':{steam_id:'DEMO-STEAM-003',asf_bot:'DemoStorage'},
    'demo-farm':{steam_id:'DEMO-STEAM-004',asf_bot:'DemoSecondary'}
  }})]));
});
steamImport.querySelector('[data-import="file"]').addEventListener('click', () => importFile.click());
importFile.addEventListener('change', () => previewSteamImport(importFile.files[0]));
importClear.addEventListener('click', clearSteamImport);
tokenInput.addEventListener('input', clearSteamImport);
clearSteamImport();
""" + """
function resetSteamAccounts() {
  clearSteamImport();
  steamAccountsLoadGeneration += 1;
  if (steamProfileDialog.open) steamProfileDialog.close();
  openedSteamProfile = null;
  steamProfileViews.clear();
  asfPluginsRequestGeneration += 1;
  clearSteamProfileSnapshots();
  setSteamAccountsStatus('Загружаю локальные профили…');
  steamAccountMetadataForm.hidden = true;
  steamAccountList.hidden = true;
  steamAccountEmptyState.hidden = false;
  steamAccountEmptyState.querySelector('strong').textContent = 'Загружаем профили…';
  steamAccountEmptyState.querySelector('p').textContent = 'Список читается по запросу. Вход в Steam и ASF не выполняется.';
  selectedSteamProfiles.clear();
  invalidateSelectedSteamCommandTarget();
  renderSteamSelection();
  steamAccountsBody.replaceChildren();
  asfPluginsProfile.replaceChildren();
  asfPluginsProfile.disabled = true;
  asfPluginsButton.disabled = true;
  resetAsfEvidence();
  asfPluginsBody.replaceChildren();
  asfPluginsStatus.textContent = 'Загружаю локальные профили для ASF…';
  steamInventoryProfile.replaceChildren();
  steamInventoryProfile.disabled = true;
  steamInventoryButton.disabled = true;
  steamAsfStatusButton.disabled = true;
  steamIdentityCheckButton.disabled = true;
  steamFarmingButton.disabled = true;
  steamInstanceButton.disabled = true;
  steamAccountMetadataEditable = false;
  loadedTrialRevision = null;
  trialLabelActions.hidden = true;
  steamAccountMetadataProfile.disabled = true;
  steamAccountMetadataGroup.disabled = true;
  steamAccountMetadataRole.disabled = true;
  steamAccountMetadataSubmit.disabled = true;
  steamAccountMetadataProfile.replaceChildren();
  steamAccountMetadataGroup.value = '';
  steamAccountMetadataRole.value = '';
  steamAccountGroupFilter.replaceChildren(new Option('Все группы', 'all'), new Option('Без группы', 'empty'));
  document.querySelector('#связь-профилей-steam').textContent = 'Связь со Steam и ASF не проверена.';
  steamAccountMetadataCells.clear();
  steamAccountMetadataRecords.clear();
  metadataRevisions.clear();
  steamAccountMetadataStatus.textContent = 'Загрузите профили, чтобы управлять локальными метками.';
  steamAccountCount.textContent = '—';
  steamIdentityOverview.textContent = 'Не проверена';
  steamInventoryOverview.textContent = 'Не загружен';
}
function revokeSteamProfiles() {
  resetSteamAccounts();
  const reason = 'Доступ не подтверждён. Проверьте токен и загрузите профили заново.';
  steamAccountSearch.value = '';
  setSteamAccountsStatus(reason);
  asfPluginsStatus.textContent = reason;
  steamAccountEmptyState.querySelector('strong').textContent = 'Доступ не подтверждён';
  steamAccountEmptyState.querySelector('p').textContent = 'Проверьте токен и загрузите профили заново.';
}
tokenInput.addEventListener('input', () => {
  if (steamAccountsLoadGeneration) revokeSteamProfiles();
});
const loadSteamAccounts = async () => {
  resetSteamAccounts();
  const requestGeneration = steamAccountsLoadGeneration;
  const token = tokenInput.value.trim();
  try {
    const response = await fetch('/api/steam/accounts', {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store'
    });
    if (requestGeneration !== steamAccountsLoadGeneration) return;
    if (!response.ok) {
      const errorMessage = response.status === 401
        ? 'Токен не принят. Повторно запросите состояние.'
        : 'Список профилей временно недоступен.';
      setSteamAccountsStatus(errorMessage);
      steamAccountEmptyState.querySelector('strong').textContent = 'Не удалось загрузить профили';
      steamAccountEmptyState.querySelector('p').textContent = errorMessage;
      asfPluginsStatus.textContent = response.status === 401
        ? 'Токен не принят. Повторно запросите состояние и загрузите профили ASF.'
        : 'Не удалось загрузить профили ASF. Повторите запрос.';
      return;
    }
    const data = await response.json();
    if (requestGeneration !== steamAccountsLoadGeneration) return;
    if (data.связь !== 'не проверена'
      || !['demo', 'local_read_only'].includes(data.режим)) {
      setSteamAccountsStatus('Ответ профилей не прошёл проверку формата.');
      steamAccountEmptyState.querySelector('strong').textContent = 'Ответ профилей не прошёл проверку';
      steamAccountEmptyState.querySelector('p').textContent = 'Повторите запрос позже или откройте журнал диагностики.';
      asfPluginsStatus.textContent = 'Список профилей ASF не прошёл проверку формата.';
      return;
    }
    steamAccountMetadataEditable = !demoAutoLoad && data.режим === 'local_read_only';
    if (demoAutoLoad && data.режим === 'demo' && typeof data.версия_импорта === 'string'
        && /^[a-f0-9]{32}$/.test(data.версия_импорта)) loadedTrialRevision = data.версия_импорта;
    const accounts = Array.isArray(data.аккаунты) ? data.аккаунты : [];
    if (accounts.length === 0) {
      const emptyMessage = data.состояние === 'файл не найден'
        ? 'Файл steam_accounts.json не найден.'
        : 'Настроенных профилей нет.';
      setSteamAccountsStatus(emptyMessage);
      steamAccountEmptyState.querySelector('strong').textContent = 'Профили не настроены';
      steamAccountEmptyState.querySelector('p').textContent = emptyMessage;
      asfPluginsStatus.textContent = emptyMessage;
      return;
    }
    const loadedAt = new Date().toLocaleString('ru-RU');
    for (const account of accounts) {
      if (!account || ['имя', 'отображаемое_имя', 'steam_id', 'asf_bot'].some(
        (key) => typeof account[key] !== 'string'
      ) || (account.asf_ipc_scope !== undefined && typeof account.asf_ipc_scope !== 'string')
        || (account.группа !== undefined && typeof account.группа !== 'string')
        || (account.роль !== undefined && typeof account.роль !== 'string')
        || (account.группа || '').length > 64 || (account.роль || '').length > 48) continue;
      if (!account.имя || steamProfileViews.has(account.имя)) continue;
      const legacy = account.старые_метки;
      if (legacy !== undefined && (!legacy || typeof legacy !== 'object' || Array.isArray(legacy)
          || Object.keys(legacy).some(key => !['группа','роль'].includes(key))
          || typeof legacy.группа !== 'string' || typeof legacy.роль !== 'string'
          || legacy.группа.length > 64 || legacy.роль.length > 48)) continue;
      const metadata = {группа: account.группа || '', роль: account.роль || ''};
      if (legacy && (legacy.группа || legacy.роль)) metadata.старые_метки = legacy;
      steamAccountMetadataRecords.set(account.имя, metadata);
      if (steamAccountMetadataEditable && typeof account.версия_меток === 'string'
          && /^[a-f0-9]{64}$/.test(account.версия_меток)) metadataRevisions.set(account.имя, account.версия_меток);
      const row = document.createElement('tr');
      const profileName = account.отображаемое_имя || account.имя;
      row.dataset.profileName = profileName;
      row.dataset.profileKey = account.имя;
      row.dataset.groupName = metadata.группа;
      row.dataset.originalIndex = String(steamAccountsBody.children.length);
      const profileCell = document.createElement('td');
      profileCell.dataset.label = 'Профиль и ASF';
      const profileContent = document.createElement('span');
      profileContent.className = 'профили-ячейка';
      const selection = document.createElement('input');
      selection.type = 'checkbox';
      const trial = data.режим === 'demo' && account.asf_ipc_scope === 'not-configured';
      if (trial) {
        row.dataset.trial = 'true';
        selection.disabled = true;
      }
      selection.setAttribute('aria-label', `Выбрать профиль ${profileName}`);
      selection.addEventListener('change', () => {
        invalidateSelectedSteamCommandTarget();
        if (selection.checked && selectedSteamProfiles.size >= 16) {
          selection.checked = false;
          renderSteamSelection('Можно выбрать не более 16 профилей.');
          return;
        }
        if (selection.checked) selectedSteamProfiles.add(account.имя);
        else selectedSteamProfiles.delete(account.имя);
        renderSteamSelection();
      });
      const avatar = document.createElement('span');
      avatar.className = 'инициал-профиля';
      avatar.setAttribute('aria-hidden', 'true');
      avatar.textContent = profileName.trim().slice(0, 1).toLocaleUpperCase('ru');
      const profileText = document.createElement('span');
      profileText.className = 'текст-профиля';
      const profileTitle = document.createElement('strong');
      profileTitle.textContent = profileName;
      const asfName = document.createElement('small');
      asfName.textContent = `Профиль ASF: ${account.asf_bot}`;
      const ipcScope = document.createElement('small');
      const ipcScopeLabels = {
        shared: '\u041e\u0431\u0449\u0438\u0439 IPC',
        'per-profile': '\u0418\u043d\u0434\u0438\u0432\u0438\u0434\u0443\u0430\u043b\u044c\u043d\u044b\u0439 IPC',
        'not-configured': '\u041d\u0435 \u043d\u0430\u0441\u0442\u0440\u043e\u0435\u043d',
        demo: '\u0414\u0435\u043c\u043e IPC',
      };
      const ipc = Object.hasOwn(ipcScopeLabels, account.asf_ipc_scope) ? ipcScopeLabels[account.asf_ipc_scope] : 'Нет данных';
      ipcScope.textContent = `IPC: ${ipc}`;
      const view = {
        key: account.имя, name: profileName, id: account.steam_id, bot: account.asf_bot,
        ipc, holds: steamProfileHolds(account.резервы_ядра), loadedAt, version: account.версия_привязки,
        initial: avatar.textContent, demo: data.режим === 'demo', row, checks: {}
      };
      const openCard = document.createElement('button');
      openCard.type = 'button';
      openCard.textContent = 'Карточка профиля';
      openCard.setAttribute('aria-label', 'Карточка профиля ' + profileName);
      openCard.setAttribute('aria-haspopup', 'dialog');
      openCard.addEventListener('click', () => openSteamProfile(view));
      profileText.append(profileTitle, asfName, ipcScope);
      if (!trial) profileText.append(openCard);
      else if (loadedTrialRevision) {
        const edit = document.createElement('button');
        edit.type = 'button';
        edit.textContent = 'Настроить метки';
        edit.addEventListener('click', () => {
          if (steamAccountMetadataProfile.disabled) return;
          steamAccountMetadataProfile.value = account.имя;
          steamAccountMetadataProfile.dispatchEvent(new Event('change'));
          steamAccountMetadataForm.scrollIntoView({block:'center'});
          steamAccountMetadataGroup.focus({preventScroll:true});
        });
        profileText.append(edit);
      }
      profileContent.append(selection, avatar, profileText);
      profileCell.append(profileContent);
      row.append(profileCell);
      const profileValues = [
        ['SteamID64 из конфигурации', account.steam_id],
        ['Подключение', 'Не проверено'],
        ['Фарм и уровень', 'Фарм: не проверено · уровень: не получен'],
        ['Группа и роль', metadata.группа || metadata.роль
          ? [metadata.группа, metadata.роль].filter(Boolean).join(' · ')
          : 'Группа и роль не заданы'],
        ['Инвентарь', 'Не загружен'],
        ['Синхронизация и ошибки', 'Нет снимка · ошибки не проверены'],
      ];
      for (const [label, value] of profileValues) {
        const cell = document.createElement('td');
        cell.dataset.label = label;
        if (label === 'SteamID64 из конфигурации') {
          const identifier = document.createElement('details');
          identifier.className = 'профили-идентификатор';
          const summary = document.createElement('summary');
          summary.textContent = 'Показать ID';
          const code = document.createElement('code');
          code.textContent = value;
          identifier.append(summary, code);
          cell.append(identifier);
        } else {
          cell.textContent = value;
        }
        row.append(cell);
        if (label === 'Подключение') {
          view.connection = cell;
          cell.title = 'По результату проверки привязки SteamID64';
        }
        if (label === 'Фарм и уровень') view.farm = cell;
        if (label === 'Группа и роль') steamAccountMetadataCells.set(account.имя, cell);
        if (label === 'Инвентарь') {
          view.inventory = document.createElement('span');
          view.inventory.textContent = value;
          const summary = document.createElement('small');
          summary.className = 'резервы-строка';
          summary.dataset.review = String(Boolean(view.holds?.на_проверке));
          summary.textContent = view.holds
            ? `Резервов в ядре: ${view.holds.резервов} · Карт на проверке: ${view.holds.на_проверке}`
            : 'Резервы ядра не подтверждены';
          cell.replaceChildren(view.inventory, summary);
        }
        if (label === 'Синхронизация и ошибки') view.sync = cell;
      }
      const statusCell = document.createElement('td');
      statusCell.dataset.label = 'Связь SteamID64 / ASF';
      const identityStatus = document.createElement('span');
      identityStatus.textContent = 'Связь не проверена';
      identityStatus.className = 'статус-профиля';
      identityStatus.dataset.state = 'unknown';
      statusCell.append(identityStatus);
      row.dataset.identityState = 'unknown';
      row.append(statusCell);
      view.identity = identityStatus;
      steamAccountsBody.append(row);
      const metadataOption = new Option(`${profileName} · ${account.asf_bot}`, account.имя);
      if (trial) metadataOption.dataset.trial = 'true';
      steamAccountMetadataProfile.append(metadataOption);
      if (trial) {
        identityStatus.textContent = 'Пробный профиль';
        view.connection.textContent = 'Без подключения';
        view.farm.textContent = 'Нет данных';
        view.inventory.textContent = 'Нет снимка';
        view.sync.textContent = 'Только в памяти демо';
        continue;
      }
      steamProfileViews.set(view.key, view);
      const option = document.createElement('option');
      option.value = account.имя;
      option.textContent = `${account.отображаемое_имя || account.имя} · ${account.asf_bot}`;
      steamInventoryProfile.append(option);
      const asfPluginOption = document.createElement('option');
      asfPluginOption.value = account.имя;
      asfPluginOption.textContent = `${account.отображаемое_имя || account.имя} · ${account.asf_bot}`;
      asfPluginsProfile.append(asfPluginOption);
    }
    setSteamAccountsStatus(steamAccountsBody.children.length
      ? `Показано профилей: ${steamAccountsBody.children.length}.`
      : 'Профили не прошли проверку формата.');
    const hasProfiles = steamAccountsBody.children.length > 0;
    steamAccountEmptyState.hidden = hasProfiles;
    steamAccountMetadataForm.hidden = !hasProfiles;
    steamAccountList.hidden = !hasProfiles;
    if (!hasProfiles) {
      steamAccountEmptyState.querySelector('strong').textContent = 'Нет профилей для отображения';
      steamAccountEmptyState.querySelector('p').textContent = 'Полученные записи не прошли проверку формата.';
    }
    refreshSteamAccountGroups();
    renderSteamAccountFilters(false);
    steamAccountCount.textContent = String(steamAccountsBody.children.length);
    steamInventoryProfile.disabled = steamAccountsBody.children.length === 0;
    resetSteamHistory();
    resetSteamComparison();
    asfPluginsProfile.disabled = steamAccountsBody.children.length === 0;
    resetAsfEvidence();
    asfPluginsButton.disabled = steamAccountsBody.children.length === 0 || !asfPluginsProfile.value;
    asfPluginsStatus.textContent = steamAccountsBody.children.length
      ? 'Профили загружены. Выберите профиль и запросите список ASF-плагинов.'
      : 'Профили не прошли проверку формата.';
    steamInventoryButton.disabled = steamAccountsBody.children.length === 0;
    steamAsfStatusButton.disabled = steamAccountsBody.children.length === 0;
    steamIdentityCheckButton.disabled = steamAccountsBody.children.length === 0;
    steamFarmingButton.disabled = steamAccountsBody.children.length === 0;
    steamInstanceButton.disabled = steamFarmingButton.disabled;
    const canEditMetadata = steamAccountMetadataEditable && steamAccountsBody.children.length > 0;
    steamAccountMetadataProfile.disabled = steamAccountsBody.children.length === 0;
    steamAccountMetadataGroup.disabled = !canEditMetadata;
    steamAccountMetadataRole.disabled = !canEditMetadata;
    steamAccountMetadataSubmit.disabled = !canEditMetadata;
    if (steamAccountMetadataProfile.options.length) {
      const preferred = loadedTrialRevision && steamAccountMetadataProfile.querySelector('option[data-trial]');
      steamAccountMetadataProfile.value = (preferred || steamAccountMetadataProfile.options[0]).value;
      renderSteamAccountMetadata(steamAccountMetadataProfile.value);
    }
    if (demoAutoLoad) updateTrialFields();
    else steamAccountMetadataStatus.textContent = canEditMetadata
      ? 'Метки хранятся отдельно и не меняют Steam, ASF или маршрутизацию заказов.'
      : 'Редактирование меток недоступно.';
    if (steamAccountsBody.children.length) {
      steamInventoryStatus.textContent = 'Снимок ещё не запрашивался. Нажмите кнопку для разового запроса только для чтения.';
      steamAsfStatus.textContent = 'Статус ASF ещё не запрашивался. Связь со SteamID64 не подтверждается этим запросом.';
      steamIdentityCheckStatus.textContent = 'Привязка SteamID64 ещё не проверялась.';
      steamFarmingStatus.textContent = 'Состояние фарма ещё не запрашивалось. Запрос выполняется отдельно для выбранного профиля.';
    }
  } catch {
    if (requestGeneration !== steamAccountsLoadGeneration) return;
    setSteamAccountsStatus('Не удалось получить профили Steam.');
    steamAccountEmptyState.querySelector('strong').textContent = 'Не удалось загрузить профили';
    steamAccountEmptyState.querySelector('p').textContent = 'Проверьте доступность панели и повторите запрос.';
    asfPluginsStatus.textContent = 'Не удалось загрузить профили ASF. Проверьте подключение панели и повторите запрос.';
  }
};
steamAccountsButton.addEventListener('click', loadSteamAccounts);
steamInventoryLoadProfilesButton.addEventListener('click', loadSteamAccounts);
asfPluginsLoadProfilesButton.addEventListener('click', loadSteamAccounts);
steamInventoryProfile.addEventListener('change', () => {
  clearSteamProfileSnapshots();
});
asfPluginsProfile.addEventListener('change', () => {
  resetAsfEvidence();
  asfPluginsRequestGeneration += 1;
  asfPluginsBody.replaceChildren();
  asfPluginsStatus.textContent = asfPluginsProfile.value
    ? 'Профиль изменён. Запросите список плагинов заново.'
    : 'Выберите профиль ASF.';
  asfPluginsButton.disabled = asfPluginsProfile.disabled || !asfPluginsProfile.value;
});
asfEvidenceButton.addEventListener('click', async () => {
  resetPluginPlan();
  const profile = asfPluginsProfile.value;
  if (!profile) return;
  const generation = ++asfEvidenceGeneration;
  asfPluginsRequestGeneration += 1;
  asfPluginsButton.disabled = false;
  asfPluginsBody.replaceChildren();
  asfPluginsStatus.textContent = 'Список читается для сверки версий.';
  asfEvidenceButton.disabled = true;
  asfEvidencePanel.hidden = false;
  asfEvidenceBody.replaceChildren();
  asfEvidenceStatus.textContent = 'Сверяю версии ASF и загруженных плагинов…';
  const current = () => generation === asfEvidenceGeneration && profile === asfPluginsProfile.value;
  try {
    const query = new URLSearchParams({profile}).toString();
    const response = await fetch('/api/steam/asf-plugin-evidence?' + query, {
      headers: {Authorization: 'Bearer ' + tokenInput.value.trim()}, cache: 'no-store'
    });
    if (!current()) return;
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    if (!current()) return;
    const validText = (value, limit) => typeof value === 'string' && value.length > 0 && value.length <= limit;
    if (!data || !['demo', 'local_read_only'].includes(data.режим) || data.только_чтение !== true
      || !(data.версия_asf === null || validText(data.версия_asf, 64))
      || !Array.isArray(data.плагины) || data.плагины.length > 256
      || data.плагины.some((item) => !item || !validText(item.название, 128)
        || !validText(item.версия, 64) || !['загрузка подтверждена', 'загрузка не удалась', 'нет данных'].includes(item.оценка)
        || !validText(item.подробности, 1000) || !(item.среда === null || validText(item.среда, 300))
        || !(item.источник === null || validText(item.источник, 300)))) throw new Error('invalid');
    for (const item of data.плагины) {
      const card = document.createElement('article');
      card.className = 'карточка-кандидата-asf';
      const title = document.createElement('h4');
      title.textContent = item.название + ' · ' + item.версия;
      const result = document.createElement('p');
      result.textContent = item.оценка;
      const details = document.createElement('p');
      details.textContent = item.подробности;
      card.append(title, result, details);
      if (item.среда || item.источник) {
        const source = document.createElement('p');
        source.textContent = [item.среда, item.источник].filter(Boolean).join(' · ');
        card.append(source);
      }
      asfEvidenceBody.append(card);
    }
    setPluginPlan(data);
    asfPluginsStatus.textContent = 'Список использован для сверки версий.';
    asfEvidenceStatus.textContent = (data.режим === 'demo' ? 'Демо · ' : '')
      + 'ASF ' + (data.версия_asf || 'не определена') + '. Показано плагинов: ' + data.плагины.length
      + '. Сверяются плагины из ответа ASF. Проверялась только загрузка в отдельной среде. Команды и работа аккаунтов не подтверждены.';
  } catch {
    if (current()) {
      asfEvidenceBody.replaceChildren();
      asfPluginsStatus.textContent = 'Список плагинов не подтверждён.';
      asfEvidenceStatus.textContent = 'Не удалось сверить версии ASF. Проверьте доступность выбранного экземпляра.';
    }
  } finally {
    if (current()) asfEvidenceButton.disabled = false;
  }
});
asfPluginsButton.addEventListener('click', async () => {
  resetAsfEvidence();
  const profile = asfPluginsProfile.value;
  if (!profile) return;
  const requestGeneration = ++asfPluginsRequestGeneration;
  const requestIsCurrent = () => (
    requestGeneration === asfPluginsRequestGeneration
    && profile === asfPluginsProfile.value
  );
  asfPluginsButton.disabled = true;
  asfPluginsStatus.textContent = 'Запрашиваю список плагинов ASF…';
  asfPluginsBody.replaceChildren();
  try {
    const query = new URLSearchParams({profile}).toString();
    const response = await fetch(`/api/steam/asf-plugins?${query}`, {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`},
      cache: 'no-store'
    });
    if (!requestIsCurrent()) return;
    if (!response.ok) {
      asfPluginsStatus.textContent = response.status === 503
        ? 'ASF недоступна или список плагинов не удалось прочитать.'
        : 'Не удалось получить список плагинов ASF.';
      return;
    }
    const data = await response.json();
    if (!requestIsCurrent()) return;
    if (!data || !['demo', 'local_read_only'].includes(data.режим)
      || data.только_чтение !== true || !Array.isArray(data.плагины)
      || data.плагины.length > 256 || data.плагины.some((plugin) => (
        !plugin || typeof plugin.название !== 'string' || !plugin.название.trim()
        || plugin.название.length > 128 || typeof plugin.версия !== 'string'
        || !plugin.версия.trim() || plugin.версия.length > 64
      ))) {
      asfPluginsStatus.textContent = 'Ответ ASF не прошёл проверку формата.';
      return;
    }
    for (const plugin of data.плагины) {
      const row = document.createElement('tr');
      const nameCell = document.createElement('td');
      const versionCell = document.createElement('td');
      nameCell.textContent = plugin.название;
      versionCell.textContent = plugin.версия;
      row.append(nameCell, versionCell);
      asfPluginsBody.append(row);
    }
    if (data.плагины.length === 0) {
      asfPluginsStatus.textContent = data.режим === 'demo'
        ? 'Демо: список синтетический; установленные плагины ASF не запрашиваются.'
        : 'ASF не вернула загруженных плагинов.';
    } else {
      asfPluginsStatus.textContent = `${data.режим === 'demo' ? 'Демо · синтетический список. ' : ''}Показано плагинов: ${data.плагины.length}.`;
    }
  } catch {
    if (requestIsCurrent()) {
      asfPluginsStatus.textContent = 'Не удалось прочитать список плагинов ASF.';
    }
  } finally {
    if (requestIsCurrent()) asfPluginsButton.disabled = !profile;
  }
});
const steamProfileDialog = document.querySelector('#карточка-профиля-steam');
const steamReviewShortcut = document.querySelector('#выдачи-в-карточке-steam');
const steamChecks = {
  identity: {
    endpoint: '/api/steam/asf-identity-check', control: steamIdentityCheckButton, status: steamIdentityCheckStatus,
    loading: 'Проверяю профиль Steam в ASF…', unavailable: 'Проверка привязки ASF временно недоступна.',
    failed: 'Не удалось проверить привязку ASF.', empty: 'Связь не проверена', read: readSteamIdentity
  },
  farm: {
    endpoint: '/api/steam/asf-farming-status', control: steamFarmingButton, status: steamFarmingStatus,
    loading: 'Запрашиваю состояние фарма ASF…', unavailable: 'Сводка фарма ASF временно недоступна.',
    failed: 'Не удалось получить состояние фарма ASF.', empty: 'Фарм не проверен', read: readSteamFarming
  },
  inventory: {
    endpoint: '/api/steam/inventory', control: steamInventoryButton, status: steamInventoryStatus,
    loading: 'Запрашиваю ASF Inventory 753/6…', unavailable: 'Снимок ASF Inventory временно недоступен.',
    failed: 'Не удалось получить снимок ASF Inventory.', empty: 'Снимок не загружен', read: readSteamInventory
  }
};
let openedSteamProfile = null;
function renderSteamDialog() {
  const view = openedSteamProfile;
  if (!view) return;
  const metadata = steamAccountMetadataRecords.get(view.key);
  document.querySelector('#группа-карточки-steam').textContent = metadata.группа || 'Не задана';
  document.querySelector('#роль-карточки-steam').textContent = metadata.роль || 'Не задана';
  for (const section of steamProfileDialog.querySelectorAll('[data-check]')) {
    const kind = section.dataset.check;
    const result = view.checks[kind];
    section.dataset.phase = result?.phase || 'empty';
    section.querySelector('p').textContent = result?.detail || steamChecks[kind].empty;
    section.querySelector('time').textContent = result?.at || '';
    section.querySelector('button').disabled = result?.phase === 'pending' || steamChecks[kind].control.disabled;
  }
}
function openSteamProfile(view) {
  if (steamProfileViews.get(view.key) !== view) return;
  openedSteamProfile = view;
  document.querySelector('#имя-карточки-steam').textContent = view.name;
  steamProfileDialog.querySelector('.инициал-профиля').textContent = view.initial;
  document.querySelector('#бот-карточки-steam').textContent = view.bot;
  document.querySelector('#ipc-карточки-steam').textContent = view.ipc;
  steamProfileDialog.querySelector('details').open = false;
  steamProfileDialog.querySelector('code').textContent = view.id;
  document.querySelector('#история-в-карточке-steam').disabled = !view.demo && !view.version;
  steamReviewShortcut.hidden = !(view.holds?.на_проверке > 0) || (!view.demo && !view.version);
  document.querySelector('#режим-карточки-steam').textContent = view.demo
    ? 'Деморежим. Все ответы синтетические, подключения к Steam и ASF нет.'
    : 'Журнал и резервы читаются локально. Проверки привязки, фарма и инвентаря обращаются к ASF по кнопке.';
  document.querySelector('#снимок-резервов-steam').textContent = view.holds
    ? 'Снимок при загрузке профилей · ' + view.loadedAt : 'Нет подтверждённых данных';
  for (const field of steamProfileDialog.querySelectorAll('[data-hold]')) {
    const key = field.dataset.hold;
    field.textContent = view.holds ? String(view.holds[key]) : '—';
    field.dataset.review = String(['на_проверке', 'неизвестных_выдач'].includes(key) && view.holds?.[key] > 0);
  }
  renderSteamDialog();
  steamProfileDialog.showModal();
  steamProfileDialog.scrollTop = 0;
}
steamProfileDialog.addEventListener('close', () => {
  if (steamProfileDialog.open) return;
  openedSteamProfile = null;
  steamProfileDialog.querySelector('details').open = false;
  for (const item of steamProfileDialog.querySelectorAll('h3, dd, code, .инициал-профиля, p[role="status"], time, #снимок-резервов-steam')) {
    item.textContent = '';
    delete item.dataset.review;
  }
});
document.querySelector('#закрыть-карточку-steam').addEventListener('click', () => steamProfileDialog.close());
function selectSteamDialogProfile() {
  const view = openedSteamProfile;
  if (!view || !steamProfileDialog.open || steamProfileViews.get(view.key) !== view || steamInventoryProfile.disabled) return false;
  if (steamInventoryProfile.value !== view.key) {
    steamInventoryProfile.value = view.key;
    steamInventoryProfile.dispatchEvent(new Event('change'));
  }
  return steamInventoryProfile.value === view.key;
}
document.querySelector('#перейти-в-инвентарь-steam').addEventListener('click', () => {
  if (!selectSteamDialogProfile()) return;
  steamProfileDialog.close();
  activateDashboardPage('раздел-steam-инвентарь', true);
  steamInventoryProfile.focus();
});
function openSteamHistoryFromDialog(review) {
  if (review && steamReviewShortcut.hidden) return;
  if (!selectSteamDialogProfile()) return;
  steamProfileDialog.close();
  activateDashboardPage('раздел-steam-инвентарь', true);
  resetSteamHistory(review ? 'review' : 'all', review ? 'attempts' : 'events');
  steamHistory.querySelector('h3').focus({preventScroll:true});
  steamHistory.scrollIntoView({block:'start', behavior:'instant'});
  loadSteamHistory();
}
steamReviewShortcut.addEventListener('click', () => openSteamHistoryFromDialog(true));
document.querySelector('#история-в-карточке-steam').addEventListener('click', () => openSteamHistoryFromDialog(false));
for (const [kind, check] of Object.entries(steamChecks)) {
  check.control.addEventListener('click', () => requestSteamCheck(kind));
  const section = steamProfileDialog.querySelector('[data-check="' + kind + '"]');
  section.querySelector('button').addEventListener('click', () => {
    if (selectSteamDialogProfile()) check.control.click();
  });
}

function updateSteamCheck(view, kind, result) {
  view.checks[kind] = result;
  const selected = view.key === steamInventoryProfile.value;
  const pending = result.phase === 'pending';
  if (kind === 'identity') {
    const state = result.state || 'unknown';
    view.identity.dataset.state = state;
    view.row.dataset.identityState = state;
    view.identity.textContent = result.label || (pending ? 'Идёт проверка…' : 'Связь не проверена');
    view.connection.textContent = result.connection || 'Не проверено';
    if (selected) steamIdentityOverview.textContent = result.label || 'Не проверена';
    renderSteamAccountFilters();
  } else if (kind === 'farm') {
    view.farm.textContent = result.label || (pending ? 'Запрашиваю фарм…' : 'Фарм не проверен · уровень не получен');
  } else {
    view.inventory.textContent = result.label || (pending ? 'Запрашиваю снимок…' : 'Не загружен');
    view.sync.textContent = result.label ? 'Снимок получен: ' + result.at + ' · ошибки отдельно не проверялись.' : result.detail;
    if (selected) steamInventoryOverview.textContent = result.label
      ? 'Карточек в последнем снимке: ' + result.total : 'Не загружен';
  }
  if (selected) {
    if (kind === 'identity' || kind === 'inventory') refreshSteamCompareButton(view);
    document.querySelector('#связь-профилей-steam').textContent = 'Сводка проверок для профиля «' + view.name + '»';
  }
  if (openedSteamProfile === view) renderSteamDialog();
}

function postSteamProfile(view, endpoint, recipient = null, history = null) {
  const headers = {Authorization: 'Bearer ' + tokenInput.value.trim(), 'Content-Type': 'application/json'};
  if (view.version !== undefined) {
    if (typeof view.version !== 'string' || !/^[0-9a-f]{64}$/.test(view.version)) throw new Error('Версия профиля повреждена');
    headers['If-Match'] = '"' + view.version + '"';
  }
  const body = {профиль: view.key};
  if (history?.review) body.только_проверка = true;
  if (history?.attempts) body.попытки = true;
  if (history?.funpay) body.журнал_funpay = true;
  if (history?.cursor) body.курсор = history.cursor;
  if (recipient) {
    body.получатель = recipient.key;
    body.версия_получателя = recipient.version;
  }
  return fetch(endpoint, {method: 'POST', headers, body: JSON.stringify(body), cache: 'no-store'});
}
function discardInvalidSteamSession(status, target) {
  if (status === 401) {
    revokeSteamProfiles();
    target.textContent = 'Токен не принят. Повторно запросите проверку.';
    return true;
  }
  if (status !== 412) return false;
  resetSteamAccounts();
  const reason = 'Привязка профиля изменилась или недоступна';
  const next = 'Загрузите профили заново и проверьте настройки аккаунта.';
  setSteamAccountsStatus(reason + '. ' + next);
  steamAccountEmptyState.querySelector('strong').textContent = reason;
  steamAccountEmptyState.querySelector('p').textContent = next;
  target.textContent = reason + '. ' + next;
  return true;
}
function resetSteamHistory(filter = 'all', mode = 'events') {
  steamHistoryGeneration += 1;
  steamHistoryMode = mode;
  steamHistorySource.hidden = true;
  steamHistorySource.replaceChildren();
  steamHistoryTrail = [];
  steamHistoryNext = undefined;
  steamHistoryNav.hidden = true;
  steamHistoryNewer.disabled = steamHistoryOlder.disabled = true;
  steamHistoryButton.textContent = 'Загрузить операции';
  const view = steamProfileViews.get(steamInventoryProfile.value);
  steamHistoryBody.replaceChildren();
  steamHistoryBody.closest('.таблица-прокрутка').hidden = true;
  steamHistoryFilter.value = filter;
  steamHistoryFilter.disabled = true;
  steamHistoryButton.disabled = !view || (!view.demo && !view.version);
  for (const button of steamHistoryModes) {
    button.disabled = steamHistoryButton.disabled;
    button.setAttribute('aria-pressed', String(button.dataset.view === mode));
  }
  for (const help of steamHistory.querySelectorAll('p[data-view]')) help.hidden = help.dataset.view !== mode;
  const columns = mode === 'funpay'
    ? ['Время (UTC)', 'Статус в журнале', 'Карт', 'Проверка по журналу (UTC)', 'Сверка с ядром']
    : mode === 'attempts' ? ['Начало (UTC)', 'Обмен Steam', 'Карт', 'Сейчас']
    : ['Время (UTC)', 'Событие', 'Карт', 'Сейчас'];
  steamHistory.querySelector('thead tr').replaceChildren(...columns.map(label => {
    const th = document.createElement('th');
    th.textContent = label;
    th.scope = 'col';
    return th;
  }));
  document.querySelector('#профиль-истории-steam').textContent = view ? view.name + ' · ' + view.bot : '';
  steamHistoryStatus.dataset.state = '';
  steamHistoryStatus.textContent = !view ? 'Загрузите профили и выберите аккаунт.'
    : steamHistoryButton.disabled ? 'История недоступна для этого профиля.'
    : 'Загрузите историю резервов и выдачи. Подключение к ASF не требуется.';
}
const steamHistoryStates = new Set(['В резерве', 'Выдача начата', 'Резерв снят', 'Выдано', 'На проверке', 'Нет подтверждения']);
const needsSteamReview = row => row.состояние === 'На проверке' || row.состояние === 'Нет подтверждения';
const funpayHistoryStates = new Set(""" + json.dumps(sorted(ДОПУСТИМЫЕ_СОСТОЯНИЯ), ensure_ascii=False) + """);
const funpayHistoryReasons = new Set(""" + json.dumps(sorted(ДОПУСТИМЫЕ_ПРИЧИНЫ), ensure_ascii=False) + """);
const validLedgerTime = t => t === null || (Number.isSafeInteger(t) && t >= 0 && t <= 253402300799);
const ledgerTime = t => t === null ? 'Нет даты' : formatTimeUtc(new Date(t * 1000).toISOString());
const savedOfferLabels = new Set(""" + json.dumps(sorted(ОТМЕТКИ_С_ДАТОЙ), ensure_ascii=False) + """);
const missingOfferLabels = new Set(""" + json.dumps(sorted(ОТМЕТКИ_БЕЗ_ДАТЫ), ensure_ascii=False) + """);
const conflictingOfferReasons = new Set(""" + json.dumps(sorted(ПРИЧИНЫ_БЕЗ_ПРИВЯЗКИ), ensure_ascii=False) + """);
function validSavedOffer(e, modified) {
  if (missingOfferLabels.has(e.отметка)) return e.проверено === null && (e.отметка === 'Нет отметки' || e.проверка);
  return savedOfferLabels.has(e.отметка) && Number.isSafeInteger(e.проверено) && e.время > 0
    && e.время <= e.проверено && e.проверено <= modified && !e.причины.some(r => conflictingOfferReasons.has(r))
    && (e.состояние === 'Завершено' || (e.отметка === 'Отмечено принятие' && e.проверка
      && ['Исход неизвестен', 'Проверка завершения'].includes(e.состояние)));
}
function validFunpayHistory(meta, events, review) {
  return meta && ['готов', 'нет_файла', 'ошибка'].includes(meta.состояние)
    && ['доступно', 'нет_файла', 'ошибка', 'не_проверялось'].includes(meta.ядро)
    && validLedgerTime(meta.изменён) && typeof meta.есть_пропуски === 'boolean'
    && (meta.состояние === 'готов' || !events.length)
    && events.every(e => e && validLedgerTime(e.время) && funpayHistoryStates.has(e.состояние)
      && Number.isSafeInteger(e.карт) && e.карт > 0 && e.карт <= 1000000
      && ['Есть в ядре', 'Нет совпадения', 'Нужна проверка', 'Нет данных'].includes(e.сверка)
      && Array.isArray(e.причины) && e.причины.length <= funpayHistoryReasons.size
      && e.причины.every(reason => funpayHistoryReasons.has(reason)) && new Set(e.причины).size === e.причины.length
      && validSavedOffer(e, meta.изменён)
      && e.проверка === (e.причины.length > 0) && (e.сверка !== 'Нужна проверка' || e.проверка)
      && (!review || e.проверка));
}
function renderFunpaySource(meta, count, warn) {
  if (meta.состояние !== 'готов') {
    steamHistoryStatus.dataset.state = 'review';
    steamHistoryStatus.textContent = meta.состояние === 'нет_файла'
      ? 'Файл журнала FunPay не найден. История торгового ядра доступна отдельно.'
      : 'Не удалось прочитать журнал FunPay. Проверьте файл прежнего магазина.';
    return;
  }
  function detail(text, state = '') {
    const span = document.createElement('span');
    span.textContent = text;
    span.dataset.state = state;
    steamHistorySource.append(span);
  }
  detail(meta.изменён === null ? 'Дата файла неизвестна' : 'Файл изменён ' + ledgerTime(meta.изменён) + ' UTC');
  if (meta.ядро === 'доступно') detail('База ядра доступна', 'done');
  if (meta.ядро === 'нет_файла') detail('База ядра не найдена', 'review');
  if (meta.ядро === 'ошибка') detail('Не удалось прочитать базу ядра', 'review');
  if (meta.ядро === 'не_проверялось') detail('Сверка не проводилась');
  if (meta.есть_пропуски) detail('Есть пропуски. Часть записей нельзя надёжно сопоставить.', 'review');
  steamHistorySource.hidden = false;
  steamHistoryStatus.textContent = (count ? 'Записей на странице — ' + count + '.'
    : meta.есть_пропуски ? 'Нет подходящих записей с подтверждённым владельцем. Журнал неполный.'
    : steamHistoryFilter.value === 'review' ? 'Нет записей, требующих проверки.'
    : 'В журнале нет записей для профиля.')
    + (warn ? ' Не повторяйте выдачу. Сверьте заказ с историей обменов.' : '');
}
function renderSteamHistory(events, attempts, ledger) {
  const columns = Array.from(steamHistory.querySelectorAll('th'), th => th.textContent);
  steamHistoryBody.replaceChildren();
  for (const event of events) {
    const row = steamHistoryBody.insertRow();
    const values = ledger ? [ledgerTime(event.время), event.состояние, event.карт, event.отметка, event.сверка]
      : [formatTimeUtc(event.дата_время), attempts ? event.обмен : event.действие,
                    event.количество, event.состояние];
    values.forEach((value,i) => {
      const cell = row.insertCell();
      cell.dataset.label = columns[i];
      if (i !== columns.length - 1) {
        cell.textContent = String(value);
        if (ledger && i === 3 && event.проверено !== null) {
          const stamp = document.createElement('time');
          stamp.dateTime = new Date(event.проверено * 1000).toISOString();
          stamp.textContent = ledgerTime(event.проверено);
          const observation = document.createElement('div');
          observation.append(value, stamp);
          cell.replaceChildren(observation);
        }
        if (ledger && i === 1 && event.проверка) {
          cell.dataset.state = 'review';
          const reasons = document.createElement('small');
          reasons.textContent = event.причины.join(' · ');
          cell.append(reasons);
        }
        return;
      }
      const badge = document.createElement('span');
      badge.dataset.state = (ledger ? value === 'Нужна проверка' : needsSteamReview(event))
        ? 'review' : value === 'Выдано' || value === 'Есть в ядре' ? 'done' : '';
      badge.textContent = value;
      cell.append(badge);
    });
  }
  const scroller = steamHistoryBody.closest('.таблица-прокрутка');
  scroller.hidden = !events.length;
  scroller.scrollTop = 0;
  const number = Math.max(1, steamHistoryTrail.length);
  steamHistoryNav.hidden = number === 1 && !steamHistoryNext;
  steamHistoryNav.querySelector('span').textContent = 'Страница ' + number;
  steamHistoryNewer.disabled = number === 1;
  steamHistoryOlder.disabled = !steamHistoryNext;
  if (steamHistoryTrail.length) steamHistoryButton.textContent = 'К последним';
  const warn = ledger ? events.some(e => e.проверка) : events.some(needsSteamReview);
  steamHistoryStatus.dataset.state = warn ? 'review' : '';
  if (ledger) return renderFunpaySource(ledger, events.length, warn);
  const unit = attempts ? 'Попыток выдачи' : 'Событий';
  steamHistoryStatus.textContent = (events.length ? unit + ' на странице — ' + events.length + '.'
    : number > 1 ? 'Более ранних записей по этому фильтру уже нет.'
    : attempts ? (steamHistoryFilter.value === 'review' ? 'Нет попыток, требующих проверки.' : 'Попыток выдачи пока нет.')
    : steamHistoryFilter.value === 'review' ? 'Нет событий, требующих проверки.' : 'Операций пока нет.')
    + (warn ? ' Не повторяйте выдачу. Сверьте заказ с историей обменов.' : '');
}
steamHistoryFilter.addEventListener('change', () => loadSteamHistory());
for (const button of steamHistoryModes) button.addEventListener('click', () => loadSteamHistory([], button.dataset.view));
steamHistoryButton.addEventListener('click', () => loadSteamHistory());
steamHistoryOlder.addEventListener('click', () => loadSteamHistory([...steamHistoryTrail, steamHistoryNext]));
steamHistoryNewer.addEventListener('click', () => loadSteamHistory(steamHistoryTrail.slice(0, -1)));
const validSteamCursor = value => typeof value === 'string' && /^[a-f0-9]{32}$/.test(value);
async function loadSteamHistory(trail = [], mode = steamHistoryMode) {
  const view = steamProfileViews.get(steamInventoryProfile.value);
  if (!view || steamHistoryButton.disabled) return;
  const review = steamHistoryFilter.value === 'review';
  const attempts = mode === 'attempts', funpay = mode === 'funpay';
  resetSteamHistory(steamHistoryFilter.value, mode);
  const generation = steamHistoryGeneration;
  const current = () => generation === steamHistoryGeneration && steamProfileViews.get(steamInventoryProfile.value) === view;
  steamHistoryButton.disabled = true;
  for (const button of steamHistoryModes) button.disabled = true;
  steamHistoryStatus.textContent = 'Загружаем историю профиля…';
  try {
    const response = await postSteamProfile(view, '/api/steam/profile-history', null, {review, attempts, funpay, cursor:trail.at(-1)});
    if (!current() || discardInvalidSteamSession(response.status, steamHistoryStatus)) return;
    if (response.status === 409) {
      steamHistoryStatus.textContent = 'Страница устарела. Загрузите операции заново.';
      return;
    }
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (!current()) return;
    const events = data?.итог?.операции;
    if (data?.профиль !== view.key || data.версия_привязки !== view.version
        || data.режим !== (view.demo ? 'demo' : 'local_read_only')
        || !Array.isArray(events) || events.length > 50 || typeof data.итог.сокращено !== 'boolean'
        || (data.итог.сокращено ? events.length !== 50 || !validSteamCursor(data.итог.курсор)
                               : data.итог.курсор !== undefined)
        || (data.итог.сокращено && !trail.length ? !validSteamCursor(data.итог.начало)
                                               : data.итог.начало !== undefined)
        || (funpay ? !validFunpayHistory(data.итог.журнал, events, review)
          : data.итог.журнал !== undefined || events.some(e => !e || !steamHistoryStates.has(e.состояние)
          || (review && !needsSteamReview(e))
          || typeof e.дата_время !== 'string' || !Number.isFinite(Date.parse(e.дата_время))
          || !Number.isSafeInteger(e.количество) || e.количество < 1 || e.количество > 1000000
          || (attempts ? !['Нет привязки', 'Есть привязка', 'Другой источник'].includes(e.обмен)
            : typeof e.действие !== 'string' || !e.действие.trim() || e.действие.length > 100)))) {
      steamHistoryStatus.textContent = 'Ответ не прошёл проверку. Загрузите операции заново.';
      return;
    }
    steamHistoryTrail = data.итог.начало ? [data.итог.начало] : trail;
    steamHistoryNext = data.итог.курсор;
    renderSteamHistory(events, attempts, data.итог.журнал);
  } catch {
    if (current()) steamHistoryStatus.textContent = funpay ? 'Журнал FunPay недоступен. Проверьте локальный файл.'
      : 'История недоступна. Проверьте локальную базу торгового ядра.';
  } finally {
    if (current()) {
      steamHistoryButton.disabled = steamHistoryFilter.disabled = false;
      for (const button of steamHistoryModes) button.disabled = false;
    }
  }
}
function refreshSteamMoveButton() {
  const source = steamProfileViews.get(steamInventoryProfile.value);
  const target = steamProfileViews.get(steamRecipient.value);
  steamMoveButton.disabled = !source || !target || steamRecipient.disabled || steamMove.hasAttribute('aria-busy')
    || steamComparison.hasAttribute('aria-busy') || source.checks.identity?.phase === 'pending'
    || source.checks.inventory?.phase === 'pending';
}
function resetSteamMove(rebuild) {
  steamMoveGeneration += 1;
  steamMove.removeAttribute('aria-busy');
  steamMove.dataset.state = 'idle';
  steamMove.querySelector('time').textContent = '';
  for (const field of steamMoveMetrics) field.textContent = '—';
  const source = steamProfileViews.get(steamInventoryProfile.value);
  if (rebuild) {
    steamSender.replaceChildren();
    steamSender.disabled = !source;
    if (!source) steamSender.append(new Option('Загрузите профили', ''));
    steamRecipient.replaceChildren(new Option('Выберите профиль', ''));
    if (source) {
      for (const target of steamProfileViews.values()) {
        const label = target.name + ' · ' + target.bot;
        steamSender.append(new Option(label, target.key));
        if (target.id === source.id || target.bot.toLowerCase() === source.bot.toLowerCase()
            || (!target.demo && (!source.version || !target.version))) continue;
        steamRecipient.append(new Option(label, target.key));
      }
      steamSender.value = source.key;
    }
    steamRecipient.disabled = steamRecipient.options.length < 2;
  }
  steamMoveStatus.textContent = !source ? 'Загрузите профили для проверки.'
    : steamRecipient.disabled ? 'Для проверки нужны два разных профиля Steam и ASF.'
    : source.demo ? 'Демо. Проверка на вымышленных данных без подключения к Steam.'
    : 'Результат покажет количество карт. Возможность обмена в Steam не гарантирована.';
  refreshSteamMoveButton();
}
steamSender.addEventListener('change', () => {
  steamInventoryProfile.value = steamSender.value;
  steamInventoryProfile.dispatchEvent(new Event('change'));
});
steamRecipient.addEventListener('change', () => resetSteamMove(false));
steamMoveButton.addEventListener('click', async () => {
  if (steamMoveButton.disabled) return;
  const source = steamProfileViews.get(steamInventoryProfile.value);
  const target = steamProfileViews.get(steamRecipient.value);
  if (!source || !target) return;
  resetSteamMove(false);
  const generation = steamMoveGeneration;
  const current = () => generation === steamMoveGeneration
    && steamProfileViews.get(steamInventoryProfile.value) === source
    && steamProfileViews.get(steamRecipient.value) === target;
  const fail = message => {
    steamMove.dataset.state = 'error';
    steamMoveStatus.textContent = message;
  };
  steamMove.setAttribute('aria-busy', 'true');
  steamMoveButton.disabled = true;
  steamMoveStatus.textContent = 'Проверяем профили и остатки…';
  try {
    const response = await postSteamProfile(source, '/api/steam/move-preview', target);
    if (!current() || discardInvalidSteamSession(response.status, steamMoveStatus)) return;
    if (response.status === 409) {
      clearSteamProfileSnapshots();
      for (const view of [source, target]) {
        updateSteamCheck(view, 'identity', {phase: 'error', detail: 'Повторите проверку владельца.'});
      }
      return fail('Не удалось подтвердить оба аккаунта. Проверьте привязки.');
    }
    if (!response.ok) return fail('Нет подтверждённых данных. Проверьте ASF, правила наборов, склад и журналы.');
    const data = await response.json();
    if (!current()) return;
    const counts = steamMoveMetrics.map(field => data?.итог?.[field.dataset.move]);
    if (data?.профиль !== source.key || data.получатель !== target.key
        || data.режим !== (source.demo ? 'demo' : 'local_read_only')
        || data.версия_привязки !== source.version || data.версия_получателя !== target.version
        || counts.some(n => !Number.isSafeInteger(n) || n < 0 || n > 1000000)
        || counts[0] !== counts.slice(1).reduce((a,b) => a+b, 0)) return fail('Ответ не прошёл проверку.');
    steamMoveMetrics.forEach((field, i) => { field.textContent = String(counts[i]); });
    steamMove.dataset.state = 'ok';
    steamMoveStatus.textContent = (source.demo ? 'Демо. ' : 'Оба профиля подтверждены. ')
      + (data.итог.кандидаты ? 'Возможность обмена в Steam не гарантирована.' : 'Нет подходящих карт.')
      + ' Резерв и обмен не создавались.';
    steamMove.querySelector('time').textContent = 'Проверено ' + new Date().toLocaleString('ru-RU');
  } catch {
    if (current()) fail('Предпросмотр недоступен. Повторите проверку.');
  } finally {
    if (current()) {
      steamMove.removeAttribute('aria-busy');
      refreshSteamMoveButton();
    }
  }
});
function refreshSteamCompareButton(view) {
  refreshSteamMoveButton();
  const supported = view && (view.demo || typeof view.version === 'string');
  steamCompareButton.disabled = !supported || steamComparison.hasAttribute('aria-busy')
    || view.checks.identity?.phase === 'pending' || view.checks.inventory?.phase === 'pending';
  return supported;
}
function resetSteamComparison() {
  resetSteamMove(true);
  steamComparisonGeneration += 1;
  const view = steamProfileViews.get(steamInventoryProfile.value);
  steamComparison.dataset.state = 'idle';
  steamComparison.removeAttribute('aria-busy');
  const supported = refreshSteamCompareButton(view);
  steamComparison.querySelector('time').textContent = '';
  document.querySelector('#профиль-сверки-steam').textContent = view ? view.name : 'Для сверки загрузите профили.';
  document.querySelector('#статус-сверки-steam').textContent = view && !supported ? 'Недоступна' : 'Не выполнялась';
  document.querySelector('#описание-сверки-steam').textContent = view?.demo
    ? 'Сравним вымышленные карточки и резервы. Запросов в Steam и ASF не будет.'
    : 'Проверим владельца и сопоставим новый снимок обычных карточек с резервами ядра. Передача предметов не выполняется.';
  for (const field of steamComparison.querySelectorAll('[data-count]')) {
    field.textContent = '—';
    delete field.dataset.warning;
  }
}
function readSteamComparison(view, data) {
  const result = data?.итог;
  if (!result || data.профиль !== view.key || data.режим !== (view.demo ? 'demo' : 'local_read_only')
      || data.версия_привязки !== view.version) return null;
  const {карт_в_снимке: total, в_резерве: reserved, на_проверке: review,
    не_найдено_в_резерве: missingReserved, не_найдено_на_проверке: missingReview} = result;
  if (![total, reserved, review, missingReserved, missingReview].every(n => Number.isSafeInteger(n) && n >= 0)) return null;
  const foundReserved = reserved - missingReserved;
  const foundReview = review - missingReview;
  const missing = missingReserved + missingReview;
  if (foundReserved < 0 || foundReview < 0 || foundReserved + foundReview > total || !Number.isSafeInteger(missing)) return null;
  return {total, reserved, review, foundReserved, foundReview, missing, missingReserved, missingReview};
}
steamCompareButton.addEventListener('click', async () => {
  const view = steamProfileViews.get(steamInventoryProfile.value);
  if (!view || steamCompareButton.disabled) return;
  resetSteamComparison();
  const generation = steamComparisonGeneration;
  const current = () => generation === steamComparisonGeneration && steamProfileViews.get(steamInventoryProfile.value) === view;
  const status = document.querySelector('#статус-сверки-steam');
  const details = document.querySelector('#описание-сверки-steam');
  const fail = (message) => {
    steamComparison.dataset.state = 'error';
    status.textContent = message;
    details.textContent = 'Проверьте профиль, подключение ASF и наличие локального реестра. Повторите сверку.';
  };
  steamCompareButton.disabled = true;
  steamComparison.setAttribute('aria-busy', 'true');
  refreshSteamMoveButton();
  status.textContent = 'Идёт сверка…';
  try {
    const response = await postSteamProfile(view, '/api/steam/inventory-reconciliation');
    if (!current() || discardInvalidSteamSession(response.status, details)) return;
    if (response.status === 409) {
      clearSteamProfileSnapshots();
      for (const kind of ['identity', 'farm', 'inventory']) {
        updateSteamCheck(view, kind, {phase: 'error', detail: 'Владелец не подтверждён. Повторите проверку.'});
      }
      fail('Владелец не подтверждён');
      return;
    }
    if (!response.ok) return fail('Сверка недоступна');
    const data = await response.json();
    if (!current()) return;
    const result = readSteamComparison(view, data);
    if (!result) return fail('Ответ не прошёл проверку');
    for (const field of steamComparison.querySelectorAll('[data-count]')) {
      const key = field.dataset.count;
      field.textContent = String(result[key]);
      field.dataset.warning = String(key.startsWith('missing') && result[key] > 0);
    }
    const hasHolds = result.reserved + result.review > 0;
    steamComparison.dataset.state = result.missing ? 'review' : 'ok';
    status.textContent = result.missing ? 'Есть расхождения' : hasHolds ? 'Расхождений нет' : 'Нет карт для сверки';
    details.textContent = result.missing
      ? 'В снимке нет части карт из реестра. Проверьте заказы и историю обменов. Резервы не изменились.'
      : 'Сверка учитывает только резервы ядра. Возможность передачи карт отдельно не проверялась.';
    steamComparison.querySelector('time').textContent = 'Сверено ' + new Date().toLocaleString('ru-RU');
  } catch {
    if (current()) fail('Сверка недоступна');
  } finally {
    if (current()) {
      steamComparison.removeAttribute('aria-busy');
      refreshSteamCompareButton(view);
    }
  }
});
async function requestSteamCheck(kind) {
  const view = steamProfileViews.get(steamInventoryProfile.value);
  const check = steamChecks[kind];
  if (!view || check.control.disabled) return;
  if (kind === 'identity' || kind === 'inventory') resetSteamComparison();
  const pending = {phase: 'pending', detail: check.loading};
  const generation = steamProfileGeneration;
  const current = () => generation === steamProfileGeneration && view.checks[kind] === pending
    && view === steamProfileViews.get(steamInventoryProfile.value);
  updateSteamCheck(view, kind, pending);
  check.status.textContent = check.loading;
  if (kind === 'inventory') {
    resetSteamCards();
    steamAsfSetRows.replaceChildren();
    steamAsfSetStatus.textContent = 'Наборы по правилам ещё не рассчитаны.';
  }
  let result;
  try {
    const response = await postSteamProfile(view, check.endpoint);
    if (!current()) return;
    if (response.ok) {
      const data = await response.json();
      if (!current()) return;
      result = check.read(view, data);
      if (!result) result = {phase: 'error', detail: 'Ответ ASF не прошёл проверку формата.'};
    } else {
      if (discardInvalidSteamSession(response.status, check.status)) return;
      result = {phase: 'error', detail: check.unavailable};
    }
  } catch {
    result = {phase: 'error', detail: check.failed};
  }
  if (!current()) return;
  check.status.textContent = result.message || result.detail;
  updateSteamCheck(view, kind, {phase: 'done', at: new Date().toLocaleString('ru-RU'), ...result});
}

function readSteamIdentity(view, data) {
  const identities = new Map([
    ['подтверждено', [true, true, 'confirmed', 'Подтверждена', 'Связь SteamID64 подтверждена подключённым профилем ASF.']],
    ['не_совпадает', [true, false, 'mismatch', 'Не совпадает', 'SteamID64 профиля ASF не совпадает с настройкой.']],
    ['не_подключен', [false, null, 'offline', 'ASF не подключён', 'Профиль ASF не подключён; привязка не подтверждена.']],
    ['демо', [false, null, 'demo', 'Демо: привязка не проверялась', 'Демо режим: реальная привязка не проверялась.']]
  ]);
  const identity = identities.get(data?.состояние);
  if (!identity || identity[0] !== data.подключено || identity[1] !== data.совпадает) return null;
  const [, , state, label, message] = identity;
  const connection = state === 'demo' ? 'Демо · не проверено' : data.подключено ? 'ASF подключён' : 'ASF не подключён';
  return {state, label, connection, message, detail: state === 'demo' ? label : connection + ' · ' + message};
}

function readSteamFarming(view, data) {
  const validCount = value => value === null || (Number.isInteger(value) && value >= 0 && value <= 100000);
  const games = data?.текущие_игры ?? [];
  if (!data || data.профиль_asf !== view.bot || typeof data.подключено !== 'boolean'
    || !validCount(data.игр_сейчас) || !validCount(data.игр_в_очереди)
    || (data.подключено && !['активен', 'приостановлен', 'не активен'].includes(data.состояние_фарма))
    || (!data.подключено && !['не подтверждено', 'демо'].includes(data.состояние_фарма))
    || !Array.isArray(games) || games.some(game => !game || typeof game.название !== 'string'
      || !Number.isSafeInteger(game.app_id) || game.app_id <= 0)) return null;
  const demo = data.состояние_фарма === 'демо';
  const stateText = data.подключено ? 'Фарм ' + data.состояние_фарма : 'ASF не подключён; состояние фарма не подтверждено';
  const currentText = data.игр_сейчас ?? 'не получено';
  const queueText = data.игр_в_очереди ?? 'не получено';
  const gameNames = games.map(game => game.название + ' (App ID ' + game.app_id + ')');
  const gameDetails = gameNames.length ? ' Текущие игры: ' + gameNames.join(', ') + '.' : '';
  const missingGames = gameNames.length < data.игр_сейчас ? ' Для части игр названия не получены.' : '';
  const summary = stateText + ' · игр сейчас: ' + currentText + ' · в очереди: ' + queueText;
  const label = demo ? 'Демо: фарм не проверялся · уровень не получен'
    : data.подключено ? summary + ' · уровень не получен' : 'ASF не подключён · фарм не подтверждён · уровень не получен';
  const message = (demo
    ? 'Демо режим: условное состояние фарма; игр сейчас: ' + currentText + '; в очереди: ' + queueText + '. Реальный ASF не опрашивался.'
    : summary + '.') + gameDetails + missingGames;
  return {label, message, detail: demo ? 'Демо · игр сейчас: ' + currentText + ' · в очереди: ' + queueText + '.' + gameDetails + missingGames : message};
}

function steamExchangeState(card) {
  return card.обменивается === true ? 'yes' : card.обменивается === false ? 'no' : 'unknown';
}
function readSteamExchangeTotals(data) {
  const visible = {yes: 0, no: 0, unknown: 0};
  for (const card of data.карточки) visible[steamExchangeState(card)] += card.количество;
  const total = data.количество_карточек;
  const counts = data.метки_обмена;
  const shown = [visible.yes, visible.no, visible.unknown];
  if (shown[0] + shown[1] + shown[2] > total) return null;
  if (counts === undefined && data.список_обрезан) return [total, '—', '—', '—'];
  const all = counts === undefined ? shown : [counts?.обмениваемые, counts?.необмениваемые, counts?.нет_данных];
  if (all.some((n, i) => !Number.isSafeInteger(n) || n < shown[i] || (!data.список_обрезан && n !== shown[i]))
    || all[0] + all[1] + all[2] !== total) return null;
  return [total, ...all];
}
function readSteamInventory(view, data) {
  const total = data?.количество_карточек;
  const sets = data?.наборы_по_правилам;
  if (!data || data.профиль !== view.key || data.профиль_asf !== view.bot
    || (!view.demo && data.steam_id_из_конфигурации !== view.id)
    || data.связь_steamid64 !== 'не подтверждена' || !Number.isSafeInteger(total) || total < 0 || total > 1000000
    || (data.список_обрезан !== undefined && typeof data.список_обрезан !== 'boolean')
    || !Array.isArray(data.карточки) || data.карточки.length > 500
    || data.карточки.some(item => !item || typeof item.игра !== 'string' || typeof item.карточка !== 'string'
      || !Number.isInteger(item.количество) || item.количество < 0 || item.количество > 1000000)
    || (sets != null && (!Array.isArray(sets.строки) || sets.строки.length > 100 || typeof sets.обрезано !== 'boolean'
      || sets.строки.some(item => !item || typeof item.название !== 'string'
        || !Number.isInteger(item.наборов) || item.наборов < 0 || item.наборов > total)))) return null;
  const totals = readSteamExchangeTotals(data);
  if (!totals) return null;
  steamExchangeCounts.forEach((field, i) => { field.textContent = String(totals[i]); });
  steamExchangeFilter.disabled = !data.карточки.length;
  const exchangeLabels = {yes: 'Да', no: 'Нет', unknown: 'Нет данных'};
  for (const item of data.карточки) {
    const row = document.createElement('tr');
    row.dataset.exchange = steamExchangeState(item);
    for (const value of [item.игра, item.карточка, String(item.количество), exchangeLabels[row.dataset.exchange]]) {
      const cell = document.createElement('td');
      cell.textContent = value;
      row.append(cell);
    }
    steamInventoryBody.append(row);
  }
  const games = Array.from(new Set(data.карточки.map(item => item.игра))).filter(Boolean);
  for (const name of games.sort((a,b) => a.localeCompare(b, 'ru'))) steamGameFilter.add(new Option(name, name));
  steamGameFilter.disabled = !games.length;
  steamGameFilter.dataset.limited = String(data.список_обрезан === true);
  filterSteamCards();
  const lines = (sets?.строки || []).map(item => item.название + ': ' + item.наборов);
  for (const text of lines) {
    const row = document.createElement('li');
    row.textContent = text;
    steamAsfSetRows.append(row);
  }
  steamAsfSetStatus.textContent = sets
    ? 'Расчёт по правилам каталога для профиля ASF. Доступность передачи не подтверждена.'
      + (sets.обрезано ? ' Показаны первые 100 товаров.' : '')
    : 'Правила наборов недоступны. Расчёт не выполнен.';
  const detail = ['Карточек в снимке: ' + total, ...lines.slice(0, 3)];
  if (sets?.обрезано || lines.length > 3) detail.push('Остальные позиции — в инвентаре.');
  if (!sets) detail.push('Правила наборов недоступны.');
  return {
    total, detail: detail.join('\\n'),
    label: 'Карточек в снимке: ' + total + ' · SteamID64 не подтверждён.',
    message: 'Профиль ASF: ' + view.bot + '. Связь со SteamID64 не подтверждена. Карточек: ' + total + '. Доступность передачи не подтверждена.'
  };
}
steamAsfStatusButton.addEventListener('click', async () => {
  const profile = steamInventoryProfile.value;
  if (!profile) return;
  const requestGeneration = ++steamAsfStatusRequestGeneration;
  const requestIsCurrent = () => (
    requestGeneration === steamAsfStatusRequestGeneration
    && profile === steamInventoryProfile.value
  );
  steamAsfStatus.textContent = 'Запрашиваю статус ASF…';
  try {
    const response = await fetch('/api/steam/asf-status', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${tokenInput.value.trim()}`,
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({профиль: profile}),
      cache: 'no-store'
    });
    if (!requestIsCurrent()) return;
    if (!response.ok) {
      steamAsfStatus.textContent = response.status === 401
        ? 'Токен не принят. Повторно запросите состояние.'
        : 'Статус ASF временно недоступен.';
      return;
    }
    const data = await response.json();
    if (!requestIsCurrent()) return;
    if (typeof data.сообщение_asf !== 'string' || data.сообщение_asf.length > 4000
      || data.связь_steamid64 !== 'не подтверждена') {
      steamAsfStatus.textContent = 'Ответ ASF не прошёл проверку формата.';
      return;
    }
    steamAsfStatus.textContent = `Ответ ASF (связь со SteamID64 не подтверждена): ${data.сообщение_asf}`;
  } catch {
    if (requestIsCurrent()) steamAsfStatus.textContent = 'Не удалось получить статус ASF.';
  }
});
steamInstanceButton.addEventListener('click', async () => {
  const profile = steamInventoryProfile.value;
  if (!profile) return;
  const profileGeneration = steamProfileGeneration;
  const requestGeneration = ++steamInstanceRequestGeneration;
  const current = () => profileGeneration === steamProfileGeneration
    && requestGeneration === steamInstanceRequestGeneration;
  steamInstanceStatus.textContent = 'Проверяю IPC выбранного экземпляра ASF…';
  try {
    const query = new URLSearchParams({profile});
    const response = await fetch(`/api/steam/asf-instance?${query}`, {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('Проверка экземпляра недоступна');
    const data = await response.json();
    if (!current()) return;
    const time = new Date(data.проверено_в).toLocaleTimeString('ru-RU');
    const version = data.версия ? ` · версия ASF ${data.версия}` : '';
    const status = data.состояние === 'демо'
      ? 'Демо: пример ответа IPC'
      : `IPC: ${data.состояние}`;
    steamInstanceStatus.textContent = `${status}${version} · проверено в ${time}.`;
  } catch {
    if (current()) steamInstanceStatus.textContent = 'Не удалось получить результат проверки IPC.';
  }
});
const remoteAsfLoad = document.querySelector('#загрузить-удалённые-asf');
const remoteAsfSelect = document.querySelector('#удалённый-экземпляр-asf');
const remoteAsfBots = document.querySelector('#боты-удалённого-asf');
const remoteAsfCheck = document.querySelector('#проверить-удалённый-asf');
const remoteAsfStatus = document.querySelector('#состояние-удалённого-asf');
let remoteAsfInstances = [];
function showRemoteAsfSelection() {
  const instance = remoteAsfInstances.find(item => item.id === remoteAsfSelect.value);
  remoteAsfBots.textContent = instance ? 'Боты: ' + (instance.боты.join(', ') || 'не указаны') : '';
  remoteAsfCheck.disabled = !instance;
  remoteAsfStatus.textContent = instance ? 'Проверка доступности ещё не выполнялась.' : 'Удалённые экземпляры не настроены.';
}
remoteAsfSelect.addEventListener('change', showRemoteAsfSelection);
remoteAsfLoad.addEventListener('click', async () => {
  remoteAsfLoad.disabled = true;
  remoteAsfSelect.disabled = true;
  remoteAsfCheck.disabled = true;
  remoteAsfInstances = [];
  remoteAsfSelect.replaceChildren(new Option('Загрузка…', ''));
  remoteAsfBots.textContent = '';
  remoteAsfStatus.textContent = 'Загружаю список без подключения к ASF…';
  try {
    const response = await fetch('/api/system/asf-remote-instances', {
      headers: {Authorization: 'Bearer ' + tokenInput.value.trim()}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('Список недоступен');
    const data = await response.json();
    if (!Array.isArray(data.экземпляры)) throw new Error('Некорректный список');
    remoteAsfInstances = data.экземпляры;
    remoteAsfSelect.replaceChildren();
    for (const instance of remoteAsfInstances) {
      remoteAsfSelect.append(new Option(instance.название, instance.id));
    }
    if (!remoteAsfInstances.length) remoteAsfSelect.append(new Option('Не настроены', ''));
    showRemoteAsfSelection();
  } catch {
    remoteAsfInstances = [];
    remoteAsfSelect.replaceChildren(new Option('Список недоступен', ''));
    remoteAsfStatus.textContent = 'Не удалось загрузить список удалённых экземпляров.';
  } finally {
    remoteAsfLoad.disabled = false;
    remoteAsfSelect.disabled = !remoteAsfInstances.length;
  }
});
remoteAsfCheck.addEventListener('click', async () => {
  const id = remoteAsfSelect.value;
  if (!remoteAsfInstances.some(instance => instance.id === id)) return;
  remoteAsfLoad.disabled = true;
  remoteAsfSelect.disabled = true;
  remoteAsfCheck.disabled = true;
  remoteAsfStatus.textContent = 'Проверяю доступность ASF в режиме чтения…';
  try {
    const response = await fetch('/api/system/asf-remote-status?' + new URLSearchParams({instance: id}), {
      headers: {Authorization: 'Bearer ' + tokenInput.value.trim()}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('Проверка недоступна');
    const data = await response.json();
    remoteAsfStatus.textContent = 'ASF: ' + data.состояние + (data.версия ? ' · версия ' + data.версия : '') + '.';
  } catch {
    remoteAsfStatus.textContent = 'Не удалось проверить удалённый ASF.';
  } finally {
    remoteAsfLoad.disabled = false;
    remoteAsfSelect.disabled = !remoteAsfInstances.length;
    remoteAsfCheck.disabled = !remoteAsfInstances.length;
  }
});
const remoteConfigLoad = document.querySelector('#загрузить-настройки-удалённых-asf');
const remoteConfigFields = document.querySelector('#поля-удалённых-asf');
const remoteConfigRows = document.querySelector('#редактор-удалённых-asf');
const remoteConfigAdd = document.querySelector('#добавить-удалённый-asf');
const remoteConfigSave = document.querySelector('#сохранить-удалённые-asf');
const remoteConfigStatus = document.querySelector('#статус-настроек-удалённых-asf');
let remoteConfigRevision = null;
let remoteConfigDirty = false;
let remoteConfigBusy = false;
function updateRemoteConfigControls() {
  const count = remoteConfigRows.children.length;
  remoteConfigLoad.disabled = demoAutoLoad || remoteConfigBusy;
  remoteConfigFields.disabled = remoteConfigBusy || (remoteConfigRevision === null && !remoteConfigDirty);
  remoteConfigFields.hidden = remoteConfigRevision === null && !remoteConfigDirty;
  remoteConfigAdd.disabled = remoteConfigBusy || count >= 16;
  remoteConfigSave.disabled = remoteConfigBusy || !remoteConfigDirty || remoteConfigRevision === null;
}
function markRemoteConfigDirty() {
  remoteConfigDirty = true;
  remoteConfigStatus.textContent = 'Есть несохранённые изменения.';
  updateRemoteConfigControls();
}
function addRemoteConfigRow(item = {}) {
  const row = document.createElement('fieldset');
  const legend = document.createElement('legend');
  legend.textContent = 'Экземпляр ASF';
  row.append(legend);
  const fields = [
    ['id', 'Идентификатор', 64, item.id || ''],
    ['название', 'Название', 80, item.название || ''],
    ['адрес', 'Адрес IPC HTTPS', 2048, item.адрес || ''],
    ['переменная_пароля', 'Имя переменной окружения с паролем', 128, item.переменная_пароля || ''],
    ['боты', 'Имена ботов через запятую', 13000, Array.isArray(item.боты) ? item.боты.join(', ') : '']
  ];
  for (const [key, title, maxLength, value] of fields) {
    const label = document.createElement('label');
    label.textContent = title;
    const input = document.createElement('input');
    input.type = 'text';
    input.autocomplete = 'off';
    input.spellcheck = false;
    input.maxLength = maxLength;
    input.dataset.field = key;
    input.value = value;
    input.addEventListener('input', markRemoteConfigDirty);
    label.append(input);
    row.append(label);
  }
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.textContent = 'Удалить экземпляр';
  remove.addEventListener('click', () => { row.remove(); markRemoteConfigDirty(); });
  row.append(remove);
  remoteConfigRows.append(row);
}
function showRemoteConfig(data) {
  if (!data || !/^[0-9a-f]{64}$/.test(data.версия) || !Array.isArray(data.экземпляры)
      || data.экземпляры.length > 16) throw new Error('Некорректный снимок');
  remoteConfigRows.replaceChildren();
  for (const item of data.экземпляры) addRemoteConfigRow(item);
  remoteConfigRevision = data.версия;
  remoteConfigDirty = false;
  updateRemoteConfigControls();
}
function remoteConfigHeaders() {
  return {Authorization: 'Bearer ' + tokenInput.value.trim()};
}
remoteConfigLoad.addEventListener('click', async () => {
  if (remoteConfigDirty && !window.confirm('Отбросить несохранённые изменения и загрузить настройки?')) return;
  remoteConfigBusy = true;
  updateRemoteConfigControls();
  remoteConfigStatus.textContent = 'Загружаю настройки без подключения к ASF…';
  try {
    const response = await fetch('/api/system/asf-remote-config', {headers: remoteConfigHeaders(), cache: 'no-store'});
    if (response.status === 409) {
      remoteConfigStatus.textContent = 'Редактор доступен в локальном режиме с каталогом проекта.';
      return;
    }
    if (!response.ok) throw new Error('Настройки недоступны');
    showRemoteConfig(await response.json());
    remoteConfigStatus.textContent = 'Настройки загружены. Значения паролей не отображаются.';
  } catch {
    remoteConfigStatus.textContent = 'Не удалось загрузить настройки ASF.';
  } finally {
    remoteConfigBusy = false;
    updateRemoteConfigControls();
  }
});
remoteConfigAdd.addEventListener('click', () => {
  if (remoteConfigRows.children.length >= 16) return;
  addRemoteConfigRow();
  markRemoteConfigDirty();
  remoteConfigRows.lastElementChild.querySelector('input').focus();
});
remoteConfigSave.addEventListener('click', async () => {
  if (!remoteConfigRevision || !remoteConfigDirty || remoteConfigBusy) return;
  const entries = Array.from(remoteConfigRows.children, row => {
    const item = {};
    for (const input of row.querySelectorAll('input')) {
      const key = input.dataset.field;
      const value = input.value.trim();
      item[key] = key === 'боты' ? value.split(',').map(bot => bot.trim()).filter(Boolean) : value;
    }
    return item;
  });
  remoteConfigBusy = true;
  updateRemoteConfigControls();
  remoteConfigStatus.textContent = 'Сохраняю настройки без подключения к ASF…';
  try {
    const response = await fetch('/api/system/asf-remote-config', {
      method: 'PUT', headers: {...remoteConfigHeaders(), 'Content-Type': 'application/json'},
      body: JSON.stringify({версия: remoteConfigRevision, экземпляры: entries}), cache: 'no-store'
    });
    if (response.status === 409) {
      remoteConfigRevision = null;
      remoteConfigStatus.textContent = 'Реестр изменился. Черновик сохранён на экране. Загрузите настройки заново перед сохранением.';
      return;
    }
    if (response.status === 400) {
      remoteConfigStatus.textContent = 'Проверьте поля, уникальность имён и HTTPS-адрес. Изменения не сохранены.';
      return;
    }
    if (!response.ok) throw new Error('Сохранение недоступно');
    showRemoteConfig(await response.json());
    remoteConfigStatus.textContent = 'Настройки сохранены. Для проверки используйте кнопку доступности.';
    remoteAsfInstances = [];
    remoteAsfSelect.replaceChildren(new Option('Сначала загрузите список', ''));
    remoteAsfSelect.disabled = true;
    showRemoteAsfSelection();
    remoteAsfStatus.textContent = 'Настройки изменились. Загрузите список заново.';
  } catch {
    remoteConfigStatus.textContent = 'Не удалось сохранить настройки ASF. Черновик сохранён на экране.';
  } finally {
    remoteConfigBusy = false;
    updateRemoteConfigControls();
  }
});
if (demoAutoLoad) {
  remoteConfigStatus.textContent = 'Редактор настроек недоступен в деморежиме.';
}
updateRemoteConfigControls();
const asfInstallationsButton = document.querySelector('#проверить-установки-asf');
const asfInstallationDirectory = document.querySelector('#каталог-установки-asf');
const asfInstallationsStatus = document.querySelector('#сводка-установок-asf');
const asfInstallationsList = document.querySelector('#список-установок-asf');
const asfProcessPanel = document.querySelector('#панель-процесса-asf');
asfProcessPanel.hidden = !demoAutoLoad && asfProcessPanel.dataset.enabled !== 'true';
const asfProcessInstance = document.querySelector('#экземпляр-процесса-asf');
const asfProcessAction = document.querySelector('#действие-процесса-asf');
const asfProcessPrepare = document.querySelector('#подготовить-операцию-asf');
const asfProcessConfirm = document.querySelector('#подтвердить-операцию-asf');
const asfProcessResult = document.querySelector('#итог-операции-asf');
let asfProcessToken = '';
asfProcessAction.addEventListener('change', () => {
  asfProcessToken = '';
  asfProcessConfirm.disabled = true;
  asfProcessResult.textContent = 'Для выбранного действия нужен предпросмотр.';
});
asfProcessInstance.addEventListener('change', () => {
  asfProcessToken = '';
  asfProcessConfirm.disabled = true;
  asfProcessResult.textContent = 'Для выбранного действия нужен предпросмотр.';
});
const sendAsfProcessRequest = async (payload) => {
  asfProcessToken = '';
  asfProcessInstance.disabled = true;
  asfProcessAction.disabled = true;
  asfProcessPrepare.disabled = true;
  asfProcessConfirm.disabled = true;
  try {
    const response = await fetch(demoAutoLoad ? '/api/system/asf-process-demo' : '/api/system/asf-process', {
      method: 'POST',
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`, 'Content-Type': 'application/json'},
      body: JSON.stringify({...payload, экземпляр: asfProcessInstance.value}),
    });
    if (!response.ok) {
      asfProcessResult.textContent = response.status === 409
        ? 'Действие недоступно для текущего состояния. Выберите действие и повторите предпросмотр.'
        : 'Не удалось выполнить действие ASF.';
      return;
    }
    const data = await response.json();
    if (data.подтверждение) {
      asfProcessToken = data.подтверждение;
      asfProcessResult.textContent = `${data.экземпляр} · ${data.действие}. Подтвердите в течение 60 секунд.`;
    } else {
      const state = data.состояние === 'запущен'
        ? 'процесс ASF обнаружен'
        : 'процесс ASF остановлен';
      asfProcessResult.textContent = `${demoAutoLoad ? 'Демо: ' : ''}${state}. Готовность ASF и IPC не проверялись.`;
    }
  } catch {
    asfProcessResult.textContent = 'Не удалось выполнить действие ASF.';
  } finally {
    asfProcessInstance.disabled = false;
    asfProcessAction.disabled = false;
    asfProcessPrepare.disabled = false;
    asfProcessConfirm.disabled = !asfProcessToken;
  }
};
asfProcessPrepare.addEventListener('click', () => sendAsfProcessRequest({действие: asfProcessAction.value}));
asfProcessConfirm.addEventListener('click', () => sendAsfProcessRequest({подтверждение: asfProcessToken}));
const stagedPluginsButton = document.querySelector('#загрузить-подготовленные-модули');
const stagedPluginsStatus = document.querySelector('#статус-подготовленных-модулей');
const stagedPluginsList = document.querySelector('#подготовленные-модули');
const stagedPluginsAuditButton = document.querySelector('#аудит-подготовленных-модулей');
const pluginSubscriptionsRefreshButton = document.querySelector('#обновить-подписки-модулей');
const pluginImportPanel = document.querySelector('#импорт-подписанного-модуля');
const trustedPublisherPanel = document.querySelector('#список-доверенных-издателей');
const trustedPublisherList = document.querySelector('#список-издателей');
const trustedPublisherStatus = document.querySelector('#статус-доверенных-издателей');
const trustedPublisherLabel = document.querySelector('#название-доверенного-издателя');
const trustedPublisherEvidence = document.querySelector('#источник-проверки-издателя');
const trustedPublisherKey = document.querySelector('#ключ-доверенного-издателя');
const trustedPublisherConfirm = document.querySelector('#подтвердить-доверие-издателю');
const trustPublisherButton = document.querySelector('#закрепить-ключ-издателя');
const trustedPublisherAuditButton = document.querySelector('#журнал-доверия-издателей');
const trustedPublisherAudit = document.querySelector('#аудит-доверенных-издателей');
const pluginImportButton = document.querySelector('#импортировать-подписанный-модуль');
const pluginImportStatus = document.querySelector('#статус-импорта-подписанного-модуля');
const pluginManifestFile = document.querySelector('#манифест-подписанного-модуля');
const pluginPackageFile = document.querySelector('#файл-пакета-модуля');
const pluginSignatureFile = document.querySelector('#подпись-пакета-модуля');
const pluginPublisherKey = document.querySelector('#ключ-издателя-модуля');
const pluginUpdateCheckbox = document.querySelector('#обновить-подписанный-модуль');
const pluginManifestDetails = document.querySelector('#сведения-подписанного-модуля');
pluginImportPanel.hidden = demoAutoLoad;
trustedPublisherPanel.hidden = demoAutoLoad;
document.querySelector('#пояснение-действий-модулей-демо').hidden = !demoModuleActionsDisabled;
for (const action of [stagedPluginsButton, stagedPluginsAuditButton, pluginSubscriptionsRefreshButton]) {
  action.disabled = demoModuleActionsDisabled;
  if (demoModuleActionsDisabled) action.title = 'Хранилище модулей не подключено в демонстрационном режиме';
}
function renderTrustedPublishers(entries) {
  trustedPublisherList.replaceChildren();
  if (!Array.isArray(entries)) throw new Error('Список издателей повреждён.');
  trustedPublisherStatus.textContent = entries.length ? 'Ключи издателей и состояние доверия.' : 'Доверенные издатели не закреплены.';
  for (const publisher of entries) {
    const item = document.createElement('li');
    const label = document.createElement('span');
    label.textContent = `${publisher.название} · ${publisher.отпечаток} · ${publisher.отозван ? 'доверие отозвано' : 'доверие активно'} · основание: ${publisher.основание_проверки}`;
    item.append(label);
    if (!publisher.отозван) {
      const revoke = document.createElement('button'); revoke.type = 'button'; revoke.textContent = 'Отозвать ключ';
      revoke.addEventListener('click', async () => {
        if (!window.confirm(`Отозвать ключ издателя ${publisher.название}? Новые импорты и изолированные проверки будут запрещены.`)) return;
        revoke.disabled = true;
        try {
          const response = await fetch('/api/system/plugin-staging', {method:'POST', cache:'no-store',
            headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
            body:JSON.stringify({action:'trust_revoke', fingerprint:publisher.отпечаток, confirm:true})});
          if (!response.ok) throw new Error();
          const data = await response.json(); renderTrustedPublishers(data.доверенные_издатели);
          await loadStagedPlugins();
        } catch { trustedPublisherStatus.textContent = 'Не удалось отозвать ключ издателя.'; revoke.disabled = false; }
      });
      item.append(revoke);
    }
    trustedPublisherList.append(item);
  }
}
trustPublisherButton.addEventListener('click', async () => {
  const key = trustedPublisherKey.value.trim();
  if (!/^[0-9a-fA-F]{64}$/.test(key) || !trustedPublisherLabel.value.trim()
      || !trustedPublisherEvidence.value.trim() || !trustedPublisherConfirm.checked) {
    trustedPublisherStatus.textContent = 'Укажите издателя, основание проверки, 64 hex-символа ключа и подтвердите независимую проверку.';
    return;
  }
  trustPublisherButton.disabled = true;
  try {
    const response = await fetch('/api/system/plugin-staging', {method:'POST', cache:'no-store',
      headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
      body:JSON.stringify({action:'trust_add', public_key_hex:key, label:trustedPublisherLabel.value,
        source_evidence:trustedPublisherEvidence.value, confirm:true})});
    if (!response.ok) throw new Error();
    const data = await response.json(); renderTrustedPublishers(data.доверенные_издатели);
    trustedPublisherKey.value = ''; trustedPublisherConfirm.checked = false;
    trustedPublisherStatus.textContent = 'Ключ сохранён в локальном списке доверия. Отпечаток сверьте ещё раз перед импортом.';
    await loadStagedPlugins();
  } catch { trustedPublisherStatus.textContent = 'Ключ не добавлен. Проверьте проектное хранилище.'; }
  finally { trustPublisherButton.disabled = false; }
});
trustedPublisherAuditButton.addEventListener('click', async () => {
  trustedPublisherAudit.hidden = false; trustedPublisherAudit.textContent = 'Загружаю журнал…';
  try {
    const response = await fetch('/api/system/plugin-staging', {method:'POST', cache:'no-store',
      headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
      body:JSON.stringify({action:'trust_audit'})});
    if (!response.ok) throw new Error();
    const rows = await response.json();
    if (!Array.isArray(rows)) throw new Error();
    trustedPublisherAudit.textContent = rows.length
      ? rows.map(row => `${row.action} · ${row.fingerprint} · оператор ${row.actor_id}`).join(String.fromCharCode(10))
      : 'Журнал пуст.';
  } catch { trustedPublisherAudit.textContent = 'Журнал доверия недоступен.'; }
});
async function selectedFileBase64(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = '';
  for (let offset = 0; offset < bytes.length; offset += 0x8000)
    binary += String.fromCharCode(...bytes.subarray(offset, Math.min(offset + 0x8000, bytes.length)));
  return btoa(binary);
}
pluginManifestFile.addEventListener('change', async () => {
  pluginManifestDetails.hidden = true;
  pluginManifestDetails.textContent = '';
  const file = pluginManifestFile.files?.[0];
  if (!file) return;
  try {
    if (file.size < 1 || file.size > 65536) throw new Error();
    const manifest = JSON.parse(await file.text());
    if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)) throw new Error();
    pluginManifestDetails.textContent = JSON.stringify({
      название:manifest.название, версия:manifest.версия, источник:manifest.автор_источник,
      лицензия:manifest.лицензия, права:manifest.права, зависимости:manifest.зависимости,
      совместимая_версия_проекта:manifest.совместимая_версия_проекта,
    }, null, 2);
    pluginManifestDetails.hidden = false;
  } catch { pluginImportStatus.textContent = 'Не удалось прочитать манифест JSON. Проверьте формат и размер.'; }
});
pluginImportButton.addEventListener('click', async () => {
  const manifestFile = pluginManifestFile.files?.[0];
  const packageFile = pluginPackageFile.files?.[0];
  const signatureFile = pluginSignatureFile.files?.[0];
  const key = pluginPublisherKey.value.trim();
  const update = pluginUpdateCheckbox.checked;
  if (!manifestFile || !packageFile || !signatureFile || !/^[0-9a-fA-F]{64}$/.test(key)
      || manifestFile.size < 1 || manifestFile.size > 65536
      || packageFile.size < 1 || packageFile.size > 10485760 || signatureFile.size !== 64) {
    pluginImportStatus.textContent = 'Выберите манифест, пакет до 10 МиБ, подпись ровно 64 байта и открытый ключ из 64 hex-символов.';
    return;
  }
  if (update && !window.confirm('Проверить подпись и заменить текущую версию в проектном плане? Код не запускается.')) return;
  pluginImportButton.disabled = true;
  pluginImportStatus.textContent = 'Проверяю подпись и сохраняю пакет в проекте…';
  try {
    const manifest = JSON.parse(await manifestFile.text());
    const response = await fetch('/api/system/plugin-staging', {method:'POST', cache:'no-store',
      headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
      body:JSON.stringify({action:'import', manifest, package_base64:await selectedFileBase64(packageFile),
        signature_base64:await selectedFileBase64(signatureFile), public_key_hex:key, update})});
    if (!response.ok) throw new Error(response.status === 401 ? 'Отклонён доступ. Проверьте токен панели.'
      : response.status === 413 ? 'Запрос превышает допустимый размер.'
      : response.status === 503 ? 'Проектное хранилище подготовки не подключено.'
      : 'Импорт отклонён. Проверьте подпись, манифест, права и зависимости.');
    await response.json();
    await loadStagedPlugins();
    pluginImportStatus.textContent = 'Подпись проверена. Пакет сохранён в проекте; код не запускался.';
  } catch (error) {
    pluginImportStatus.textContent = error instanceof Error ? error.message : 'Импорт не завершён.';
  } finally { pluginImportButton.disabled = false; }
});
const subscriptionStatus = document.querySelector('#статус-подписок-модулей');
const subscriptionList = document.querySelector('#список-подписок-модулей');
let pluginSubscriptions = null;
async function changePluginSubscription(name, version, action) {
  const response = await fetch('/api/system/plugin-subscriptions', {method:'POST', cache:'no-store',
    headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
    body:JSON.stringify({name, version, action})});
  if (!response.ok) throw new Error();
  return response.json();
}
async function refreshPluginSubscriptions() {
  try {
    const response = await fetch('/api/system/plugin-subscriptions', {cache:'no-store',
      headers:{Authorization:'Bearer ' + tokenInput.value.trim()}});
    if (!response.ok) throw new Error();
    pluginSubscriptions = await response.json();
    if (!Array.isArray(pluginSubscriptions)) throw new Error();
    stagedPluginsList.querySelectorAll('[data-subscription-name]').forEach(button => {
      button.disabled = pluginSubscriptions.some(entry => entry.name === button.dataset.subscriptionName
        && entry.version === button.dataset.subscriptionVersion && ['запущена', 'останавливается'].includes(entry.state));
    });
    subscriptionList.replaceChildren();
    subscriptionStatus.textContent = pluginSubscriptions.length ? 'Состояние фоновых подписок панели.' : 'Фоновые подписки не запущены.';
    for (const entry of pluginSubscriptions) {
      const item = document.createElement('li');
      const label = document.createElement('span');
      label.textContent = `${entry.name} ${entry.version} · ${entry.state} · обработано: ${entry.processed}`;
      item.append(label);
      if (entry.state === 'запущена') {
        const stop = document.createElement('button'); stop.type = 'button'; stop.textContent = 'Остановить подписку';
        stop.addEventListener('click', async () => {
          stop.disabled = true;
          try { await changePluginSubscription(entry.name, entry.version, 'stop'); await refreshPluginSubscriptions(); }
          catch { subscriptionStatus.textContent = 'Остановка отклонена.'; stop.disabled = false; }
        });
        item.append(stop);
      }
      subscriptionList.append(item);
    }
  } catch {
    pluginSubscriptions = null; subscriptionList.replaceChildren();
    subscriptionStatus.textContent = 'Фоновые подписки в этом режиме недоступны.';
  }
}
document.querySelector('#обновить-подписки-модулей').addEventListener('click', refreshPluginSubscriptions);
async function loadStagedPlugins(change = null) {
  stagedPluginsButton.disabled = true;
  stagedPluginsList.querySelectorAll('button').forEach(button => button.disabled = true);
  stagedPluginsStatus.textContent = change ? 'Сохраняю состояние…' : 'Загружаю список…';
  try {
    const response = await fetch('/api/system/plugin-staging', {
      method:change ? 'POST' : 'GET', cache:'no-store',
      headers:{Authorization:'Bearer ' + tokenInput.value.trim(), ...(change ? {'Content-Type':'application/json'} : {})},
      ...(change ? {body:JSON.stringify(change)} : {})
    });
    if (!response.ok) throw new Error(response.status === 409 ? 'Изменение отклонено. Обновите список и проверьте зависимости.' : 'Проектное хранилище недоступно.');
    const data = await response.json();
    stagedPluginsList.replaceChildren();
    renderTrustedPublishers(data.доверенные_издатели || []);
    if (data.доступность === 'не настроена') {
      stagedPluginsStatus.textContent = 'Хранилище ещё не создано. Добавьте подписанный пакет через форму выше или stage_plugin.py.'; return;
    }
    if (data.доступность !== 'доступна' || !Array.isArray(data.модули)) throw new Error('Список недоступен.');
    await refreshPluginSubscriptions();
    stagedPluginsStatus.textContent = change ? 'Состояние сохранено. Код не запускается.' : 'Список подготовленных расширений загружен.';
    for (const plugin of data.модули) {
      const item = document.createElement('li');
      const label = document.createElement('span');
      label.textContent = `${plugin.название} ${plugin.версия} · ${plugin.включён ? 'включён в плане' : 'отключён'} · целостность: ${plugin.целостность || 'неизвестна'} · издатель: ${plugin.подпись_издателя || 'не подтверждён'} · `;
      const button = document.createElement('button');
      button.type = 'button'; button.textContent = plugin.включён ? 'Отключить' : 'Включить';
      button.disabled = !plugin.включён && (plugin.целостность !== 'проверена' || plugin.подпись_издателя !== 'подтверждена');
      button.addEventListener('click', () => {
        if (window.confirm(`${button.textContent} ${plugin.название} в проектном плане? Код не запускается.`))
          loadStagedPlugins({name:plugin.название, version:plugin.версия, enabled:!plugin.включён});
      });
      const controls = document.createElement('div');
      controls.className = 'действия-подготовленного-модуля';
      item.append(label, controls); controls.append(button);
      if (plugin.настройки_доступны) {
        const settingsButton = document.createElement('button');
        settingsButton.type = 'button'; settingsButton.textContent = 'Настройки расширения';
        controls.append(settingsButton);
        const area = document.createElement('div'); area.hidden = true; item.append(area);
        const sendSettings = async (action, extra = {}) => {
          const response = await fetch('/api/system/plugin-staging', {method:'POST', cache:'no-store',
            headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
            body:JSON.stringify({action, name:plugin.название, version:plugin.версия, ...extra})});
          if (!response.ok) throw new Error();
          return response.json();
        };
        function showSettings(data) {
          area.replaceChildren(); area.hidden = false;
          const form = document.createElement('form'); form.className = 'форма-правки-товара';
          const inputs = new Map();
          for (const field of data.поля) {
            const label = document.createElement('label');
            label.textContent = field.название || field.ключ;
            const input = document.createElement(field.тип === 'enum' ? 'select' : 'input');
            if (field.тип === 'enum') {
              for (const [index, value] of field.варианты.entries()) {
                const option = document.createElement('option'); option.value = value; option.textContent = field.подписи_вариантов?.[index] || value; input.append(option);
              }
              input.value = data.значения[field.ключ];
            } else if (field.тип === 'bool') {
              input.type = 'checkbox'; input.checked = data.значения[field.ключ];
              label.className = 'параметр-помощника';
            } else {
              input.type = 'number'; input.step = '1'; input.required = true;
              if (field.минимум !== null) input.min = field.минимум;
              if (field.максимум !== null) input.max = field.максимум;
              input.value = data.значения[field.ключ];
            }
            inputs.set(field.ключ, {input, type:field.тип}); label.append(input); form.append(label);
          }
          const save = document.createElement('button'); save.type = 'submit'; save.textContent = 'Сохранить настройки';
          const status = document.createElement('p'); status.setAttribute('role','status');
          form.append(save, status); area.append(form);
          form.addEventListener('submit', async event => {
            event.preventDefault();
            const values = {};
            for (const [key, {input, type}] of inputs) {
              values[key] = type === 'bool' ? input.checked : type === 'int' ? Number(input.value) : input.value;
            }
            save.disabled = true;
            try {
              const result = await sendSettings('settings_save', {values, revision:data.версия, confirm:true});
              showSettings(result);
              area.querySelector('[role="status"]').textContent = 'Настройки сохранены для этой версии расширения.';
            } catch { status.textContent = 'Сохранение отклонено. Загрузите настройки заново.'; }
            finally { save.disabled = false; }
          });
        }
        settingsButton.addEventListener('click', async () => {
          settingsButton.disabled = true;
          try { showSettings(await sendSettings('settings_read')); }
          catch { area.hidden = false; area.textContent = 'Настройки недоступны. Проверьте подпись и версию.'; }
          finally { settingsButton.disabled = false; }
        });
      }
      const preview = document.createElement('button');
      preview.type = 'button'; preview.textContent = 'Проверить в изоляции';
      preview.disabled = plugin.целостность !== 'проверена' || plugin.подпись_издателя !== 'подтверждена';
      preview.addEventListener('click', async () => {
        preview.disabled = true;
        const output = document.querySelector('#журнал-подготовленных-модулей');
        output.hidden = false; output.textContent = 'Проверяю модуль на синтетическом событии…';
        try {
          const response = await fetch('/api/system/plugin-staging', {method:'POST', cache:'no-store',
            headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
            body:JSON.stringify({name:plugin.название, version:plugin.версия, action:'preview'})});
          if (!response.ok) throw new Error();
          const data = await response.json();
          output.textContent = 'Результат изолированной проверки' + String.fromCharCode(10) + JSON.stringify(data.preview, null, 2);
        } catch { output.textContent = 'Модуль отклонён или проверка не завершена.'; }
        finally { preview.disabled = false; }
      });
      controls.append(preview);
      if (plugin.подписка_доступна) {
        if (pluginSubscriptions !== null) {
          const start = document.createElement('button'); start.type = 'button'; start.textContent = 'Запустить подписку';
          start.dataset.subscriptionName = plugin.название; start.dataset.subscriptionVersion = plugin.версия;
          start.disabled = pluginSubscriptions.some(entry => entry.name === plugin.название && entry.version === plugin.версия
            && ['запущена', 'останавливается'].includes(entry.state));
          start.addEventListener('click', async () => {
            if (!window.confirm('Запустить фоновую обработку событий в этой панели?')) return;
            start.disabled = true;
            try { await changePluginSubscription(plugin.название, plugin.версия, 'start'); await refreshPluginSubscriptions(); }
            catch { subscriptionStatus.textContent = 'Запуск отклонён. Проверьте права и состояние модуля.'; start.disabled = false; }
          });
          controls.append(start);
        }
        const replay = document.createElement('button');
        replay.type = 'button'; replay.textContent = 'Обработать события ядра';
        replay.addEventListener('click', async () => {
          if (!window.confirm('Передать расширению до трёх обезличенных событий из истории ядра?')) return;
          const output = document.querySelector('#журнал-подготовленных-модулей');
          output.hidden = false; output.textContent = 'Обрабатываю историю…'; replay.disabled = true;
          const send = async payload => {
            const response = await fetch('/api/system/plugin-staging', {method:'POST', cache:'no-store',
              headers:{Authorization:'Bearer ' + tokenInput.value.trim(), 'Content-Type':'application/json'},
              body:JSON.stringify(payload)});
            if (!response.ok) throw new Error();
            return response.json();
          };
          try {
            const result = await send({name:plugin.название, version:plugin.версия, action:'replay'});
            output.textContent = `Обработано: ${result.обработано}. Состояние: ${result.состояние}.`;
            if (result.результат) output.textContent += String.fromCharCode(10) + JSON.stringify(result.результат, null, 2);
            if (result.событие) {
              const skip = document.createElement('button'); skip.type = 'button'; skip.textContent = 'Пропустить событие';
              skip.addEventListener('click', async () => {
                if (!window.confirm('Отметить событие пропущенным после проверки?')) return;
                try {
                  await send({name:plugin.название, version:plugin.версия, action:'skip', key:result.событие});
                  output.textContent = 'Событие отмечено пропущенным.';
                } catch { output.textContent = 'Пропуск отклонён. Возможно, событие ещё выполняется.'; }
                skip.remove();
              });
              output.append(document.createElement('br'), skip);
            }
          } catch { output.textContent = 'История недоступна или проверка отклонена.'; }
          finally { replay.disabled = false; }
        });
        replay.className = 'основное-действие'; controls.append(replay);
      }
      for (const [action, title, prompt] of [
        ['rollback', 'Откатить', 'Вернуть предыдущую сохранённую версию'],
        ['remove', 'Удалить', 'Удалить все сохранённые версии из проектного плана']]) {
        const control = document.createElement('button');
        control.type = 'button'; control.textContent = title;
        control.addEventListener('click', () => {
          if (window.confirm(`${prompt}: ${plugin.название}? Рабочая база не изменится.`))
            loadStagedPlugins({name:plugin.название, version:plugin.версия, action});
        });
        controls.append(control);
      }
      stagedPluginsList.append(item);
    }
    if (data.скрыто) stagedPluginsStatus.textContent += ` Скрыто записей: ${data.скрыто}.`;
  } catch (error) {
    stagedPluginsStatus.textContent = error.message || 'Не удалось загрузить список.';
    stagedPluginsList.querySelectorAll('button').forEach(button => button.disabled = false);
  } finally { stagedPluginsButton.disabled = false; }
}
stagedPluginsButton.addEventListener('click', () => loadStagedPlugins());
document.querySelector('#аудит-подготовленных-модулей').addEventListener('click', async () => {
  const output = document.querySelector('#журнал-подготовленных-модулей');
  output.hidden = false; output.textContent = 'Загружаю журнал…';
  try {
    const response = await fetch('/api/system/plugin-staging-audit', {cache:'no-store',
      headers:{Authorization:'Bearer ' + tokenInput.value.trim()}});
    if (!response.ok) throw new Error();
    const data = await response.json();
    if (!Array.isArray(data)) throw new Error();
    output.textContent = data.length ? data.map(row => `${row.name} ${row.version} · ${row.action} · оператор ${row.actor_id}`).join(String.fromCharCode(10)) : 'Журнал пуст.';
  } catch { output.textContent = 'Журнал проектного плана недоступен.'; }
});

const panelUpdateButton = document.querySelector('#проверить-обновление-панели');
const panelUpdateStatus = document.querySelector('#статус-обновления-панели');
const panelPrepareButton = document.querySelector('#подготовить-обновление-панели');
const panelInstallButton = document.querySelector('#установить-обновление-панели');
panelInstallButton.hidden = true;
let panelUpdateSelection = null;
panelPrepareButton.hidden = true;
panelUpdateButton.addEventListener('click', async () => {
  panelUpdateButton.disabled = true;
  panelPrepareButton.hidden = true;
  panelInstallButton.hidden = true;
  panelUpdateSelection = null;
  panelUpdateStatus.textContent = 'Проверяю сведения о пакетах…';
  try {
    const response = await fetch('/api/system/panel-update-preview', {
      headers: {Authorization: 'Bearer ' + tokenInput.value.trim()}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('Проверка недоступна');
    const data = await response.json();
    if (data.можно_подготовить && data.состояние === 'доступно') {
      panelUpdateSelection = {version: data.версия, sha256: data.sha256};
      panelPrepareButton.hidden = false;
    }
    if (data.состояние === 'нет пакета') {
      panelUpdateStatus.textContent = 'Для этой редакции опубликованных пакетов не найдено. Версия панели ' + data.установлено + '.';
    } else if (data.состояние === 'недоступно') {
      panelUpdateStatus.textContent = 'Не удалось получить сведения GitHub. Попробуйте позже.';
    } else {
      const labels = {'доступно': 'Доступно обновление', 'актуально': 'Версия актуальна', 'новее релиза': 'Панель новее релиза'};
      panelUpdateStatus.textContent = (labels[data.состояние] || 'Состояние не подтверждено') + '. Установлено ' + data.установлено + ', пакет ' + data.версия + '. SHA-256: ' + data.sha256 + '.' +
        (data.состояние === 'доступно' && data.подпись_настроена === false ? ' Подготовка отключена до настройки доверенного ключа издателя.' : '');
    }
  } catch {
    panelUpdateStatus.textContent = 'Не удалось проверить обновления панели.';
  } finally {
    panelUpdateButton.disabled = false;
  }
});
panelPrepareButton.addEventListener('click', async () => {
  if (!panelUpdateSelection) return;
  panelPrepareButton.disabled = true;
  panelUpdateButton.disabled = true;
  panelUpdateStatus.textContent = 'Загружаю и проверяю пакет…';
  try {
    const response = await fetch('/api/system/panel-update-prepare', {
      method: 'POST', headers: {Authorization: 'Bearer ' + tokenInput.value.trim(), 'Content-Type': 'application/json'},
      body: JSON.stringify(panelUpdateSelection), cache: 'no-store'
    });
    if (!response.ok) throw new Error('Подготовка не удалась');
    const data = await response.json();
    panelUpdateStatus.textContent = 'Пакет проверен и сохранён в проекте: ' + data.каталог + '. Установка не запускалась.';
    panelInstallButton.hidden = !window.pywebview?.api?.install_prepared_update;
    panelUpdateSelection = null;
    panelPrepareButton.hidden = true;
  } catch {
    panelUpdateStatus.textContent = 'Не удалось подготовить пакет. Проверьте обновления и повторите попытку.';
    panelUpdateSelection = null;
    panelPrepareButton.hidden = true;
  } finally {
    panelPrepareButton.disabled = false;
    panelUpdateButton.disabled = false;
  }
});
panelInstallButton.addEventListener('click', async () => {
  if (!window.pywebview?.api?.install_prepared_update) return;
  panelInstallButton.disabled = true;
  try {
    const result = await window.pywebview.api.install_prepared_update();
    if (result?.ok) {
      panelUpdateStatus.textContent = 'Панель закрывается. Результат установки будет записан в папке пакета.';
    } else {
      panelUpdateStatus.textContent = 'Установка отменена или недоступна.';
    }
  } catch {
    panelUpdateStatus.textContent = 'Не удалось запустить установщик.';
  } finally {
    panelInstallButton.disabled = false;
  }
});
const asfUpdateVersion = document.querySelector('#версия-для-обновления-asf');
const asfUpdateButton = document.querySelector('#предпросмотр-обновления-asf');
const asfUpdateStatus = document.querySelector('#сводка-обновления-asf');
let asfUpdateGeneration = 0;
const resetAsfUpdate = () => {
  asfUpdateGeneration += 1;
  asfUpdateStatus.textContent = '';
  asfUpdateButton.disabled = !asfUpdateVersion.value;
};
asfUpdateVersion.addEventListener('change', resetAsfUpdate);
asfUpdateButton.addEventListener('click', async () => {
  const generation = ++asfUpdateGeneration;
  asfUpdateButton.disabled = true;
  asfUpdateStatus.textContent = 'Запрашиваю метаданные стабильного ASF…';
  try {
    const query = new URLSearchParams({version: asfUpdateVersion.value});
    const response = await fetch(`/api/system/asf-update-preview?${query}`, {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('Предпросмотр недоступен');
    const data = await response.json();
    if (generation !== asfUpdateGeneration) return;
    if (!data.стабильная) {
      asfUpdateStatus.textContent = 'Не удалось получить метаданные стабильного релиза ASF.';
      return;
    }
    const states = {
      доступно: 'Доступна более новая стабильная версия.',
      актуально: 'Установлена текущая стабильная версия.',
      'новее стабильной': 'Установленная версия новее стабильной.',
    };
    const packageText = data.пакет
      ? `Пакет ${data.пакет} включает среду выполнения. SHA-256: ${data.sha256 || 'не опубликован в метаданных'}.`
      : 'Пакет для архитектуры этого ПК не найден.';
    asfUpdateStatus.textContent = `${states[data.состояние]} Установлено ${data.установлено}, стабильный релиз ${data.стабильная}. ${packageText} Совместимость плагинов с целевой версией требует отдельной проверки.`;
  } catch {
    if (generation === asfUpdateGeneration) asfUpdateStatus.textContent = 'Не удалось выполнить предпросмотр обновления ASF.';
  } finally {
    if (generation === asfUpdateGeneration) asfUpdateButton.disabled = !asfUpdateVersion.value;
  }
});
asfInstallationsButton.addEventListener('click', async () => {
  const directory = asfInstallationDirectory.value.trim();
  asfInstallationsButton.disabled = true;
  asfInstallationDirectory.disabled = true;
  asfInstallationsList.replaceChildren();
  asfInstallationsList.hidden = true;
  asfUpdateVersion.replaceChildren(new Option('Сначала проверьте установки', ''));
  asfUpdateVersion.disabled = true;
  resetAsfUpdate();
  asfInstallationsStatus.textContent = 'Проверяю локальные файлы и процессы ASF…';
  try {
    const query = directory ? `?${new URLSearchParams({directory})}` : '';
    const response = await fetch(`/api/system/asf-installations${query}`, {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('Проверка недоступна');
    const data = await response.json();
    for (const installation of data.установки) {
      const item = document.createElement('li');
      item.textContent = `${installation.каталог} · версия файла ${installation.версия || 'не определена'} · ${installation.состояние}`;
      asfInstallationsList.append(item);
      if (installation.версия) {
        asfUpdateVersion.append(new Option(`${installation.версия} · ${installation.каталог}`, installation.версия));
      }
    }
    asfUpdateVersion.disabled = asfUpdateVersion.options.length < 2;
    if (!asfUpdateVersion.disabled) {
      asfUpdateVersion.selectedIndex = 1;
      resetAsfUpdate();
    }
    asfInstallationsList.hidden = !data.установки.length;
    asfInstallationsStatus.textContent = !data.проверено
      ? 'Проверка неполная. Часть файлов или процессов недоступна.'
      : (data.установки.length ? `Найдено установок: ${data.установки.length}.` : 'В проверенных каталогах ASF не найден.');
  } catch {
    asfInstallationsStatus.textContent = 'Не удалось проверить локальные установки ASF.';
  } finally {
    asfInstallationDirectory.disabled = false;
    asfInstallationsButton.disabled = false;
  }
});
steamDotnetButton.addEventListener('click', async () => {
  steamDotnetButton.disabled = true;
  steamDotnetStatus.textContent = 'Проверяю стандартные каталоги .NET; ASF не запускается…';
  try {
    const response = await fetch('/api/system/dotnet-runtime', {
      method: 'GET',
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`},
      cache: 'no-store'
    });
    if (!response.ok) {
      steamDotnetStatus.textContent = response.status === 401
        ? 'Токен не принят. Повторно войдите в панель.'
        : 'Проверка среды .NET временно недоступна.';
      return;
    }
    const data = await response.json();
    if (typeof data.проверено !== 'boolean'
      || typeof data.net_11_установлен !== 'boolean'
      || typeof data.пара_11_найдена !== 'boolean'
      || ![data.версии, data.версии_aspnet].every(list => Array.isArray(list)
        && list.every(version => typeof version === 'string'
          && /^(0|[1-9][0-9]*)[.](0|[1-9][0-9]*)[.](0|[1-9][0-9]*)$/.test(version)))
      || data.net_11_установлен !== data.версии.some(version => version.startsWith('11.0.'))
      || (data.пара_11_найдена && (!data.net_11_установлен
        || !data.версии_aspnet.some(version => version.startsWith('11.0.'))))) {
      steamDotnetStatus.textContent = 'Ответ диагностики .NET не прошёл проверку формата.';
      return;
    }
    const versions = data.версии.length ? data.версии.join(', ') : 'версии runtime не обнаружены';
    const aspnetVersions = data.версии_aspnet.length ? data.версии_aspnet.join(', ') : 'версии не обнаружены';
    if (demoAutoLoad) {
      steamDotnetStatus.textContent = `Демо: пример установленного .NET — ${versions}, ASP.NET Core — ${aspnetVersions}. Система пользователя не сканировалась.`;
    } else if (!data.проверено) {
      steamDotnetStatus.textContent = 'Проверка стандартных каталогов .NET для ASF недоступна на этой ОС.';
    } else {
      const pair = data.пара_11_найдена
        ? 'Обе среды 11.0 для Generic ASF обнаружены в одном каталоге .NET.'
        : 'Обе среды 11.0 для Generic ASF в одном каталоге .NET не найдены.';
      steamDotnetStatus.textContent = `${pair} .NET: ${versions}. ASP.NET Core: ${aspnetVersions}. Windows-сборка ASF может использовать встроенную среду.`;
    }
  } catch {
    steamDotnetStatus.textContent = 'Не удалось прочитать состояние стандартных каталогов .NET.';
  } finally {
    steamDotnetButton.disabled = false;
  }
});

steamAsfLogButton.addEventListener('click', async () => {
  steamAsfLogButton.disabled = true;
  steamAsfLogStatus.textContent = demoAutoLoad
    ? 'Проверяю демонстрационный ответ; системные файлы не читаются…'
    : 'Проверяю последние журналы BotForge и обнаруженных установок; ASF не запускается…';
  try {
    const response = await fetch('/api/system/asf-log-diagnostics', {
      method: 'GET',
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`},
      cache: 'no-store'
    });
    if (!response.ok) {
      steamAsfLogStatus.textContent = response.status === 401
        ? 'Токен не принят. Повторно войдите в панель.'
        : 'Проверка журнала ASF временно недоступна.';
      return;
    }
    const data = await response.json();
    const summaries = {
      интерфейс_ibotcommand2_недоступен: 'При инициализации плагинов журнал указывает на недоступный интерфейс IBotCommand2. Проверьте совместимость сборок плагинов с версией ASF.',
      dotnet_не_найден: 'В журнале запуска ASF есть сообщение об отсутствии совместимой среды .NET.',
      ошибка_загрузки_типов: 'В последнем журнале есть ошибка загрузки типов при инициализации плагинов. Это не подтверждает, что ASF работает сейчас.',
      достигнута_регистрация_ботов: 'Последний журнал достиг регистрации ботов. Это не подтверждает, что ASF работает сейчас или что Steam-вход успешен.',
      инициализация_глобальной_базы: 'Последняя запись журнала показывает начало инициализации глобальной базы ASF. Это не доказывает, что запуск продолжается или что ASF зависла; сверьте время файла со свежим журналом.',
      ошибка_запуска: 'В последнем журнале найден распознаваемый признак ошибки запуска ASF. Текущий статус не проверялся.',
      недостаточно_сведений: 'В последнем журнале не найдены распознаваемые признаки запуска ASF.',
      журнал_не_найден: 'Файл последнего журнала ASF не найден в стандартном каталоге.',
      журнал_недоступен: 'Последний журнал ASF недоступен для безопасного чтения.',
      журнал_слишком_большой: 'В последнем 1 МиБ журнала ASF не найдено начало запуска.',
      небезопасный_файл: 'Файл последнего журнала ASF не прошёл проверку безопасности.',
      демо_недоступно: 'В демо режиме системные файлы не читаются; проверка журнала недоступна.'
    };
    const allowedErrors = [
      'ReflectionTypeLoadException', 'TypeLoadException', 'FileNotFoundException',
      'FileLoadException', 'BadImageFormatException'
    ];
    const allowedPlugins = [
      'ASFEnhance', 'ASFFreeGames', 'FreePackages', 'ASFAchievementManager',
      'FreeGamesClaimer', 'AchievementUnlocker'
    ];
    if (!data || typeof data !== 'object'
      || Object.keys(data).sort().join(',') !== 'версия_asf,изменен,ошибки,плагины,сводка,состояние,этап'
      || !Object.hasOwn(summaries, data.состояние)
      || data.сводка !== summaries[data.состояние]
      || !['Не определён', 'Инициализация плагинов', 'Регистрация ботов', 'Запуск среды .NET', 'Инициализация базы ASF'].includes(data.этап)
      || !(data.версия_asf === null || (typeof data.версия_asf === 'string'
        && /^[0-9]{1,6}(?:[.][0-9]{1,6}){2,3}$/.test(data.версия_asf)))
      || !Array.isArray(data.ошибки)
      || !data.ошибки.every(value => allowedErrors.includes(value))
      || !Array.isArray(data.плагины)
      || !data.плагины.every(value => allowedPlugins.includes(value))
      || !(data.изменен === null || (typeof data.изменен === 'string'
        && /^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$/.test(data.изменен)
        && !Number.isNaN(Date.parse(data.изменен))))) {
      steamAsfLogStatus.textContent = 'Ответ диагностики ASF не прошёл проверку формата.';
      return;
    }
    if (data.состояние === 'демо_недоступно') {
      steamAsfLogStatus.textContent = summaries[data.состояние];
      return;
    }
    const changedAt = data.изменен
      ? `${new Date(data.изменен).toLocaleString('ru-RU', {timeZone: 'UTC'})} UTC`
      : 'время изменения неизвестно';
    const changedAtTimestamp = data.изменен ? Date.parse(data.изменен) : Number.NaN;
    const staleWarning = Number.isFinite(changedAtTimestamp)
      && Date.now() - changedAtTimestamp > 24 * 60 * 60 * 1000
      ? 'Журнал устарел — это не отражает текущее состояние ASF. '
      : '';
    const findings = [
      data.версия_asf ? `Версия ASF в журнале: ${data.версия_asf}.` : '',
      data.этап !== 'Не определён' ? `Этап: ${data.этап}.` : '',
      data.ошибки.length ? `Типы ошибок: ${data.ошибки.join(', ')}.` : '',
      data.плагины.length ? `Упоминания модулей: ${data.плагины.join(', ')}.` : ''
    ].filter(Boolean).join(' ');
    steamAsfLogStatus.textContent = `${staleWarning}${summaries[data.состояние]} Время изменения файла: ${changedAt}. ${findings}`.trim();
  } catch {
    steamAsfLogStatus.textContent = 'Не удалось безопасно прочитать сводку журнала ASF.';
  } finally {
    steamAsfLogButton.disabled = false;
  }
});

const steamSetsButton = document.querySelector('#проверить-наборы-steam');
const shopSandbox = document.querySelector('#демо-магазин-сценарии');
const shopSandboxUnavailable = document.querySelector('#тестовый-магазин-недоступен');
shopSandbox.hidden = !demoAutoLoad;
shopSandboxUnavailable.hidden = demoAutoLoad;
document.querySelector('#запустить-сценарии-магазина').addEventListener('click', async event => {
  if (!demoAutoLoad) return;
  const button = event.currentTarget;
  const status = document.querySelector('#статус-сценариев-магазина');
  const steps = document.querySelector('#шаги-сценариев-магазина');
  button.disabled = true;
  steps.replaceChildren();
  status.textContent = 'Проверяю изолированный магазин…';
  try {
    const response = await fetch('/api/demo/shop-scenarios', {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache:'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    if (!Number.isInteger(data.количество) || data.количество < 1 || data.количество > 100 ||
      !Array.isArray(data.шаги) || data.шаги.length !== data.количество ||
      !data.шаги.every(step => typeof step === 'string' && step.length <= 250)) throw new Error('invalid');
    for (const step of data.шаги) {
      const item = document.createElement('li');
      item.textContent = step;
      steps.append(item);
    }
    status.textContent = 'Проверки пройдены. Выполнено сценариев: ' + data.количество + '. Реальные операции не выполнялись.';
  } catch {
    steps.replaceChildren();
    status.textContent = 'Проверки магазина завершились с ошибкой.';
  } finally { button.disabled = false; }
});
const steamSetsStatus = document.querySelector('#статус-наборов-steam');
const steamSetsList = document.querySelector('#товары-наборов-steam');
const steamSetsReconciliation = document.querySelector('#сверка-наборов-steam');
const steamStockSandbox = document.querySelector('#демо-сценарий-склада-steam');
steamStockSandbox.hidden = !demoAutoLoad;
document.querySelector('#запустить-сценарий-склада-steam').addEventListener('click', async event => {
  if (!demoAutoLoad) return;
  const button = event.currentTarget;
  const status = document.querySelector('#статус-сценария-склада-steam');
  const steps = document.querySelector('#шаги-сценария-склада-steam');
  button.disabled = true;
  steps.replaceChildren();
  status.textContent = 'Проверяю изолированный склад…';
  try {
    const response = await fetch('/api/demo/steam-stock-scenario', {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    if (!Array.isArray(data.шаги) || data.шаги.length !== 4 ||
      !data.шаги.every(step => typeof step === 'string' && step.length <= 250)) throw new Error('invalid');
    for (const step of data.шаги) {
      const item = document.createElement('li');
      item.textContent = step;
      steps.append(item);
    }
    status.textContent = 'Изолированный сценарий пройден. Реальные операции не выполнялись.';
  } catch {
    steps.replaceChildren();
    status.textContent = 'Изолированный сценарий завершился с ошибкой.';
  } finally { button.disabled = false; }
});
document.querySelector('#предпросмотреть-маршрут-steam').addEventListener('click', async event => {
  if (!demoAutoLoad) return;
  const button = event.currentTarget;
  const status = document.querySelector('#статус-маршрута-steam');
  button.disabled = true;
  status.textContent = 'Сравниваю синтетические остатки…';
  try {
    const response = await fetch('/api/demo/steam-route-preview', {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    if (data.профиль !== 'Демо-профиль №2' || data.необходимо !== 5 || data.подобрано !== 5 ||
      data.резерв_создан !== false || data.внешние_запросы !== 0) throw new Error('invalid');
    status.textContent = `Рекомендован ${data.профиль}: подобрано ${data.подобрано} из ${data.необходимо}. Резерв не создан; внешних запросов нет.`;
  } catch {
    status.textContent = 'Не удалось подготовить безопасный предпросмотр маршрута.';
  } finally { button.disabled = false; }
});
const localSteamRouteCard = document.querySelector('#локальный-маршрут-steam');
const localSteamRouteProducts = document.querySelector('#товар-маршрута-steam');
const localSteamRouteLoadButton = document.querySelector('#загрузить-товары-маршрута-steam');
const localSteamRouteButton = document.querySelector('#запросить-маршрут-steam');
const localSteamRouteStatus = document.querySelector('#статус-локального-маршрута-steam');
localSteamRouteCard.hidden = demoAutoLoad;
localSteamRouteLoadButton.addEventListener('click', async () => {
  localSteamRouteLoadButton.disabled = true;
  localSteamRouteButton.disabled = true;
  localSteamRouteProducts.disabled = true;
  localSteamRouteProducts.replaceChildren();
  localSteamRouteStatus.textContent = 'Читаю локальные правила товаров…';
  try {
    const response = await fetch('/api/steam/route-products', {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    if (!Array.isArray(data.товары) || data.товары.length > 1000
      || !data.товары.every(item => item && typeof item.товар === 'string'
        && item.товар.length > 0 && item.товар.length <= 256
        && typeof item.название === 'string' && item.название.length > 0
        && item.название.length <= 256)) throw new Error('invalid');
    for (const product of data.товары) {
      const option = document.createElement('option');
      option.value = product.товар;
      option.textContent = product.название;
      localSteamRouteProducts.append(option);
    }
    localSteamRouteProducts.disabled = data.товары.length === 0;
    localSteamRouteButton.disabled = data.товары.length === 0;
    localSteamRouteStatus.textContent = data.товары.length
      ? 'Выберите товар и количество. ASF будет запрошен только после проверки маршрута.'
      : 'Нет товаров с подтверждёнными правилами наборов Steam.';
  } catch {
    localSteamRouteProducts.replaceChildren();
    localSteamRouteProducts.disabled = true;
    localSteamRouteButton.disabled = true;
    localSteamRouteStatus.textContent = 'Не удалось прочитать локальные правила товаров.';
  } finally { localSteamRouteLoadButton.disabled = false; }
});
localSteamRouteButton.addEventListener('click', async () => {
  const product = localSteamRouteProducts.value;
  const quantity = Number(document.querySelector('#количество-маршрута-steam').value);
  if (!product || !Number.isInteger(quantity) || quantity < 1 || quantity > 5) return;
  localSteamRouteLoadButton.disabled = true;
  localSteamRouteButton.disabled = true;
  localSteamRouteStatus.textContent = 'Проверяю привязки ASF, свежие снимки и резервы. Резерв не создаётся…';
  try {
    const response = await fetch('/api/steam/route-preview', {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${tokenInput.value.trim()}`,
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({товар: product, количество: quantity}),
      cache: 'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    if (typeof data.товар !== 'string' || typeof data.профиль !== 'string'
      && data.профиль !== null || !Number.isSafeInteger(data.доступно_наборов)
      || !Number.isSafeInteger(data.запрошено_наборов)
      || !Number.isSafeInteger(data.доступно_карт) || !Number.isSafeInteger(data.требуется_карт)
      || data.резерв_создан !== false) throw new Error('invalid');
    if (data.профиль) {
      localSteamRouteStatus.textContent = `Для «${data.товар}» рекомендован профиль ${data.профиль}: доступно наборов ${data.доступно_наборов} из ${data.запрошено_наборов}. Резерв не создан.`;
    } else {
      localSteamRouteStatus.textContent = `Нет профиля с полным набором «${data.товар}»: найдено ${data.доступно_наборов} из ${data.запрошено_наборов}. Резерв не создан.`;
    }
  } catch {
    localSteamRouteStatus.textContent = 'Маршрут не подтверждён: проверьте доступность ASF, привязки профилей, правила, журналы резервов и общий склад.';
  } finally {
    localSteamRouteLoadButton.disabled = false;
    localSteamRouteButton.disabled = false;
  }
});
steamSetsButton.addEventListener('click', async () => {
  steamSetsButton.disabled = true;
  steamSetsList.replaceChildren();
  steamSetsStatus.textContent = 'Рассчитываю наборы…';
  steamSetsReconciliation.textContent = 'Проверяю локальный реестр…';
  try {
    const response = await fetch('/api/steam/set-estimates', {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    const labels = {
      'нет_снимка': 'Локальный снимок отсутствует.',
      'нет_правил': 'Правила наборов Steam отсутствуют.',
      'не_подтверждено': 'Снимок или правила не удалось подтвердить.',
      'готово': 'Расчёт по локальному кэшу завершён.'
    };
    if (!Object.hasOwn(labels, data.состояние) || !Array.isArray(data.товары)) throw new Error('invalid');
    steamSetsStatus.textContent = labels[data.состояние];
    const reconciliation = data.сверка;
    const reconciliationLabels = {
      'нет_базы': 'База ядра отсутствует.', 'нет_единиц': 'Нет карточек с правилами товара.',
      'конфликт': 'Обнаружен конфликт товара или состояния. Запись запрещена.',
      'не_подтверждено': 'Сверку с ядром подтвердить не удалось.'
    };
    if (reconciliation?.состояние === 'готово' && [reconciliation.новых, reconciliation.свободных,
      reconciliation.заблокированных].every(value => Number.isSafeInteger(value) && value >= 0)) {
      steamSetsReconciliation.textContent = `Единиц вне ядра: ${reconciliation.новых} · Свободно в ядре: ${reconciliation.свободных} · Занято: ${reconciliation.заблокированных}. Запись не выполнялась.`;
    } else {
      steamSetsReconciliation.textContent = reconciliationLabels[reconciliation?.состояние] || 'Сверка с ядром недоступна.';
    }
    if (data.состояние === 'готово') {
      for (const product of data.товары) {
        const row = document.createElement('li');
        row.textContent = `${product.название} · Полных наборов: ${product.наборов}`;
        steamSetsList.append(row);
      }
    }
  } catch {
    steamSetsList.replaceChildren();
    steamSetsStatus.textContent = 'Расчёт наборов недоступен.';
    steamSetsReconciliation.textContent = 'Сверка с ядром недоступна.';
  } finally {
    steamSetsButton.disabled = false;
  }
});

const steamMappingButton = document.querySelector('#проверить-карту-товаров-steam');
const steamMappingStatus = document.querySelector('#статус-карты-товаров-steam');
steamMappingButton.addEventListener('click', async () => {
  steamMappingButton.disabled = true;
  steamMappingStatus.textContent = 'Проверяю локальную карту…';
  try {
    const response = await fetch('/api/steam/product-mapping', {
      headers: {Authorization: `Bearer ${tokenInput.value.trim()}`}, cache: 'no-store'
    });
    if (!response.ok) throw new Error('unavailable');
    const data = await response.json();
    if (data.состояние === 'нет_снимка') {
      steamMappingStatus.textContent = 'Локальный снимок с владельцем отсутствует.';
    } else if (data.состояние === 'не_подтверждено') {
      steamMappingStatus.textContent = 'Не удалось подтвердить формат снимка или карты.';
    } else if (data.состояние === 'нет_карты') {
      steamMappingStatus.textContent = 'Локальная карта товаров отсутствует. Привязки не подтверждены.';
    } else if (data.состояние === 'готово' && [data.карточек, data.привязано, data.без_привязки, data.вне_снимка]
      .every(value => Number.isSafeInteger(value) && value >= 0)) {
      steamMappingStatus.textContent = `Карточек в кэше: ${data.карточек} · Привязано: ${data.привязано} · Без привязки: ${data.без_привязки} · Привязок вне снимка: ${data.вне_снимка}.`;
    } else {
      throw new Error('invalid');
    }
  } catch {
    steamMappingStatus.textContent = 'Состояние локальной карты недоступно.';
  } finally {
    steamMappingButton.disabled = false;
  }
});

const commandLoad = document.querySelector('#команды-asf-загрузить');
const commandSearch = document.querySelector('#команды-asf-поиск');
const commandSelect = document.querySelector('#команды-asf-команда');
const commandProfile = document.querySelector('#команды-asf-профиль');
const commandDescription = document.querySelector('#команды-asf-описание');
const commandPlan = document.querySelector('#команды-asf-план');
const commandPreview = document.querySelector('#команды-asf-предпросмотр');
const commandExecute = document.querySelector('#команды-asf-выполнить');
const commandResult = document.querySelector('#команды-asf-результат');
const commandHistory = document.querySelector('#команды-asf-история');
let commandCatalog = [];
let commandGeneration = 0;
let approvedCommand = null;

function resetCommandPreview() {
  resetFarmingPlan();
  commandGeneration += 1;
  approvedCommand = null;
  commandExecute.disabled = true;
  commandPreview.disabled = !commandSelect.value || !commandProfile.value;
  commandPlan.textContent = 'Для выполнения проверьте действие и выбранные профили.';
  commandResult.replaceChildren();
  commandDescription.textContent = commandCatalog.find(item => item.id === commandSelect.value)?.description || '';
}
function commandTarget() {
  if (commandProfile.value === 'selected') return {profiles: [...selectedSteamCommandProfiles]};
  return commandProfile.value.startsWith('group:')
    ? {group: commandProfile.value.slice(6)} : {profiles: [commandProfile.value.slice(8)]};
}
async function commandApi(path, body) {
  const response = await fetch(path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: {Authorization: `Bearer ${tokenInput.value.trim()}`, ...(body === undefined ? {} : {'Content-Type': 'application/json'})},
    ...(body === undefined ? {} : {body: JSON.stringify(body)}), cache: 'no-store'
  });
  if (!response.ok) throw new Error('Запрос центра команд не выполнен.');
  return response.json();
}
function renderCommandRows(target, rows) {
  target.replaceChildren();
  for (const row of rows) {
    const item = document.createElement('p');
    item.textContent = `${row.timestamp || ''} · ${row.profile} · ${row.outcome}: ${row.summary}`;
    target.append(item);
  }
  if (!rows.length) target.textContent = 'Записей пока нет.';
}
function filterCommandCatalog() {
  const selected = commandSelect.value;
  const query = commandSearch.value.trim().toLocaleLowerCase('ru');
  commandSelect.replaceChildren();
  for (const item of commandCatalog.filter(entry => entry.available && `${entry.name} ${entry.description}`.toLocaleLowerCase('ru').includes(query))) {
    const option = document.createElement('option');
    option.value = item.id;
    option.textContent = item.name;
    commandSelect.append(option);
  }
  if ([...commandSelect.options].some(option => option.value === selected)) commandSelect.value = selected;
  resetCommandPreview();
}
const farmingAction = document.querySelector('#фарм-asf-действие');
const farmingSeconds = document.querySelector('#фарм-asf-секунды');
const farmingPreview = document.querySelector('#фарм-asf-предпросмотр');
const farmingPlan = document.querySelector('#фарм-asf-план');
let farmingGeneration = 0;
function resetFarmingPlan() {
  farmingGeneration++;
  const timed = farmingAction.value === 'pause_timed';
  farmingSeconds.disabled = !timed;
  farmingSeconds.parentElement.hidden = !timed;
  farmingPreview.disabled = !commandProfile.value;
  farmingPlan.textContent = 'Исполнение отключено. Выберите профиль или группу и проверьте план.';
}
farmingAction.addEventListener('change', resetFarmingPlan);
farmingSeconds.addEventListener('input', resetFarmingPlan);
farmingPreview.addEventListener('click', async () => {
  if (farmingAction.value === 'pause_timed' && !farmingSeconds.reportValidity()) return;
  const generation = ++farmingGeneration;
  const action = farmingAction.value;
  const body = {action, ...commandTarget(), ...(action === 'pause_timed' ? {seconds: Number(farmingSeconds.value)} : {})};
  farmingPlan.textContent = 'Проверяю привязки профилей…';
  try {
    const plan = await commandApi('/api/steam/asf-farming-plan', body);
    if (generation !== farmingGeneration) return;
    farmingPlan.textContent = plan.name + ' · ' + plan.profiles.join(', ') +
      (plan.seconds ? ' · ' + plan.seconds + ' сек.' : '') + '. ' + plan.effect + ' Исполнение отключено.';
  } catch {
    if (generation === farmingGeneration) farmingPlan.textContent = 'План недоступен. Проверьте привязки ASF и параметры.';
  }
});
commandSearch.addEventListener('input', filterCommandCatalog);
commandSelect.addEventListener('change', resetCommandPreview);
commandProfile.addEventListener('change', resetCommandPreview);
commandLoad.addEventListener('click', async () => {
  resetCommandPreview();
  commandLoad.disabled = true;
  commandPlan.textContent = 'Загружаю список команд и профилей…';
  try {
    const [catalog, profiles, history] = await Promise.all([
      commandApi('/api/steam/asf-commands'), commandApi('/api/steam/accounts'), commandApi('/api/steam/asf-command-history')
    ]);
    if (!Array.isArray(catalog) || !Array.isArray(profiles.аккаунты) || !Array.isArray(history)) throw new Error('Неверный формат');
    commandCatalog = catalog;
    commandProfile.replaceChildren();
    const groups = new Set();
    for (const account of profiles.аккаунты) {
      const option = document.createElement('option');
      option.value = `profile:${account.имя}`;
      option.textContent = account.отображаемое_имя || account.имя;
      commandProfile.append(option);
      if (account.группа) groups.add(account.группа);
    }
    for (const group of groups) {
      const option = document.createElement('option');
      option.value = `group:${group}`;
      option.textContent = `Группа: ${group}`;
      commandProfile.append(option);
    }
    if (selectedSteamCommandProfiles.length && selectedSteamCommandProfiles.every(
      profile => profiles.аккаунты.some(account => account.имя === profile))) {
      const selectedOption = document.createElement('option');
      selectedOption.value = 'selected';
      selectedOption.textContent = `Выбрано в таблице: ${selectedSteamCommandProfiles.length}`;
      commandProfile.prepend(selectedOption);
      commandProfile.value = 'selected';
    }
    filterCommandCatalog();
    renderCommandRows(commandHistory, history);
    commandPlan.textContent = 'Выберите проверку и профиль, затем откройте предпросмотр.';
  } catch {
    commandPlan.textContent = 'Не удалось загрузить центр команд ASF.';
  } finally { commandLoad.disabled = false; }
});
commandPreview.addEventListener('click', async () => {
  const generation = ++commandGeneration;
  commandExecute.disabled = true;
  commandPlan.textContent = 'Проверяю выбранные профили…';
  try {
    const plan = await commandApi('/api/steam/asf-command-preview', {command: commandSelect.value, ...commandTarget()});
    if (generation !== commandGeneration) return;
    approvedCommand = {...plan, ...(commandProfile.value.startsWith('group:') ? {group: commandProfile.value.slice(6)} : {})};
    commandPlan.textContent = `${plan.name}. Профили: ${plan.profiles.join(', ')}. Только чтение.`;
    commandExecute.disabled = false;
  } catch { if (generation === commandGeneration) commandPlan.textContent = 'Предпросмотр недоступен. Проверьте выбор.'; }
});
commandExecute.addEventListener('click', async () => {
  if (!approvedCommand) return;
  const plan = approvedCommand;
  const generation = ++commandGeneration;
  commandExecute.disabled = true;
  commandPreview.disabled = true;
  commandPlan.textContent = 'Выполняю выбранные проверки…';
  try {
    const rows = await commandApi('/api/steam/asf-command-execute', {command: plan.command, profiles: plan.profiles, revision: plan.revision, ...(plan.group ? {group: plan.group} : {})});
    if (generation !== commandGeneration) return;
    renderCommandRows(commandResult, rows);
    renderCommandRows(commandHistory, await commandApi('/api/steam/asf-command-history'));
    commandPlan.textContent = 'Проверка завершена. Для повторного запуска откройте новый предпросмотр.';
  } catch { if (generation === commandGeneration) commandPlan.textContent = 'Не удалось завершить проверку ASF.'; }
  finally { if (generation === commandGeneration) { approvedCommand = null; commandPreview.disabled = false; } }
});
if (demoAutoLoad) form.requestSubmit();
"""


def _безопасная_сводка_журнала_asf(payload: object) -> dict[str, Any]:
    """Проверить контракт ASF и заменить текст поставщика фиксированной сводкой."""
    fields = {"состояние", "изменен", "версия_asf", "этап", "ошибки", "плагины", "сводка"}
    if not isinstance(payload, dict) or set(payload) != fields:
        raise ValueError("Неверный формат сводки ASF")
    state = payload.get("состояние")
    changed = payload.get("изменен")
    version = payload.get("версия_asf")
    errors = payload.get("ошибки")
    plugins = payload.get("плагины")
    if state not in _ASF_LOG_SUMMARIES:
        raise ValueError("Неизвестный статус журнала ASF")
    if version is not None and (
        not isinstance(version, str) or _ASF_LOG_VERSION.fullmatch(version) is None
    ):
        raise ValueError("Неверная версия в журнале ASF")
    if changed is not None:
        if not isinstance(changed, str) or _ASF_LOG_CHANGED_AT.fullmatch(changed) is None:
            raise ValueError("Неверное время изменения журнала ASF")
        try:
            datetime.strptime(changed, "%Y-%m-%dT%H:%M:%SZ")
        except ValueError as exc:
            raise ValueError("Неверное время изменения журнала ASF") from exc
    if payload.get("этап") not in {"Не определён", *_ASF_LOG_STAGES.values()}:
        raise ValueError("Неизвестный этап журнала ASF")
    if (
        not isinstance(errors, list) or len(errors) > len(_ASF_LOG_EXCEPTIONS)
        or any(not isinstance(item, str) or item not in _ASF_LOG_EXCEPTIONS for item in errors)
        or len(set(errors)) != len(errors)
    ):
        raise ValueError("Неверный список ошибок ASF")
    if (
        not isinstance(plugins, list) or len(plugins) > len(_ASF_LOG_PLUGINS)
        or any(not isinstance(item, str) or item not in _ASF_LOG_PLUGINS for item in plugins)
        or len(set(plugins)) != len(plugins)
    ):
        raise ValueError("Неверный список плагинов ASF")
    if not isinstance(payload.get("сводка"), str) or len(payload["сводка"]) > 1000:
        raise ValueError("Неверная сводка ASF")
    return {
        "состояние": state,
        "изменен": changed,
        "версия_asf": version,
        "этап": _ASF_LOG_STAGES.get(state, "Не определён"),
        "ошибки": errors,
        "плагины": plugins,
        "сводка": _ASF_LOG_SUMMARIES[state],
    }


def _снимок_плагинов_asf(payload: object, mode: str) -> dict[str, Any]:
    if mode not in {"demo", "local_read_only"} or not isinstance(payload, (tuple, list)):
        raise ValueError("Неверный список плагинов ASF")
    if len(payload) > 256:
        raise ValueError("Неверный список плагинов ASF")
    plugins: list[dict[str, str]] = []
    for item in payload:
        if not isinstance(item, dict) or set(item) != {"название", "версия"}:
            raise ValueError("Неверный список плагинов ASF")
        name, version = item["название"], item["версия"]
        safe_name = safe_asf_plugin_field(name)
        safe_version = safe_asf_plugin_field(version, version=True)
        if safe_name is None or safe_version is None:
            raise ValueError("Неверный список плагинов ASF")
        plugins.append({"название": safe_name, "версия": safe_version})
    return {"режим": mode, "только_чтение": True, "плагины": plugins}


def _сводка_уведомлений_playerok(payload: object) -> dict[str, int] | None:
    """Return only bounded aggregate counts; never serialize notification contents."""
    if not isinstance(payload, dict):
        return None
    fields = ("ожидают_отправки", "отправляются", "ручная_проверка")
    result: dict[str, int] = {}
    for field in fields:
        value = payload.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 1000:
            return None
        result[field] = value
    return result


def создать_сервер(
    поставщик_снимка: Callable[[], СнимокСостояния],
    токен: str,
    *,
    поставщик_манифестов: Callable[[], tuple[dict[str, Any], ...] | list[dict[str, Any]]] | None = None,
    поставщик_установленных_модулей: Callable[[], dict[str, Any]] | None = None,
    хранилище_модулей=None,
    подписки_модулей=None,
    поставщик_сравнения: Callable[[], str] | None = None,
    поставщик_заказов: Callable[..., tuple[ЗаписьСнимкаЗаказа, ...] | None] | None = None,
    поставщик_сводки_заказов: Callable[[], dict[str, int] | None] | None = None,
    поставщик_истории_заказа: Callable[[str, str, int], tuple[ЗаписьИсторииЗаказа, ...] | None] | None = None,
    поставщик_плана_выдачи: Callable[[str, str], dict | None] | None = None,
    поставщик_цифровой_проверки: Callable[[str, str], dict] | None = None,
    поставщик_сверки_playerok: Callable[[str], dict] | None = None,
    поставщик_сверки_funpay: Callable[[str], dict] | None = None,
    поставщик_каталога: Callable[[], tuple[Product, ...] | list[Product] | None] | None = None,
    поставщик_каталога_помощника=None,
    редактор_цифровых_привязок=None,
    редактор_активности_каталога=None,
    хранилище_ручной_сверки=None,
    поставщик_базы_ответов: Callable[[tuple[str, ...]], BuyerKnowledge | None] | None = None,
    поставщик_событий_проверки=None,
    поставщик_кандидата_funpay=None,
    поставщик_остановки=None,
    хранилище_faq=None,
    поставщик_снимков_лотов: Callable[[], tuple[ListingSnapshot, ...] | None] | None = None,
    поставщик_лотов_playerok: Callable[[tuple[str, ...]], ListingSnapshot] | None = None,
    поставщик_лотов_funpay: Callable[[tuple[str, ...]], ListingSnapshot] | None = None,
    поставщик_наблюдений_лотов=None,
    сохранитель_наблюдений_лотов=None,
    поставщик_журнала_черновиков=None,
    сохранитель_черновиков=None,
    хранилище_правил_лотов=None,
    хранилище_поставщиков=None,
    резервирование_лотов=None,
    локальный_ии: SelectionProvider | None = None,
    поставщик_остатков_склада: Callable[[int], tuple[ОстаткиТовараЯдра, ...] | list[ОстаткиТовараЯдра] | None] | None = None,
    поставщик_истории_склада: Callable[[int], tuple[ЗаписьИсторииСклада, ...] | list[ЗаписьИсторииСклада] | None] | None = None,
    поставщик_финансовых_записей: Callable[[], tuple[dict, ...] | list[dict] | None] | None = None,
    поставщик_расходов_магазина: Callable[[], dict | None] | None = None,
    поставщик_данных_оборачиваемости: Callable[[], tuple | None] | None = None,
    поставщик_рынка: Callable[[int], dict[str, Any]] | None = None,
    поставщик_предпросмотра_цен: Callable[[int, str, Decimal, Decimal, Decimal, Decimal], dict[str, Any]] | None = None,
    поставщик_журналов: Callable[[], dict[str, Any]] | None = None,
    поставщик_аккаунтов_steam: Callable[[], dict[str, Any] | None] | None = None,
    поставщик_исходных_профилей_steam: Callable[[], dict[str, Any] | None] | None = None,
    хранилище_черновиков_steam=None,
    поставщик_резервов_steam: _SteamHoldSource | None = None,
    поставщик_привязки_steam: Callable[[str], Mapping[str, Any]] | None = None,
    сохранитель_метаданных_аккаунта_steam: Callable[[str, str, str, str, bool], dict[str, str]] | None = None,
    поставщик_инвентаря_steam: Callable[[str], dict[str, Any]] | None = None,
    поставщик_сверки_инвентаря_steam: Callable[[str, Mapping[str, Any] | None], dict[str, int] | None] | None = None,
    поставщик_истории_профиля_steam: Callable[
        [str, Mapping[str, Any] | None, int, int | None, bool, bool], tuple | None
    ] | None = None,
    поставщик_журнала_funpay_steam: Callable[[str, Mapping | None], СнимокЖурналаFunPay] | None = None,
    поставщик_предпросмотра_перемещения_steam: Callable[[str, Mapping, Mapping], dict[str, int]] | None = None,
    поставщик_товаров_маршрута_steam: Callable[[], tuple[dict[str, str], ...] | list[dict[str, str]]] | None = None,
    поставщик_предпросмотра_маршрута_steam: Callable[[str, int], dict[str, Any]] | None = None,
    поставщик_карты_steam: Callable[[], dict[str, Any]] | None = None,
    поставщик_наборов_steam: Callable[[], dict[str, Any]] | None = None,
    поставщик_статуса_asf: Callable[[str], tuple[bool, str]] | None = None,
    поставщик_проверки_steamid_asf: Callable[[str], dict[str, Any]] | None = None,
    поставщик_сводки_фарма_asf: Callable[[str], dict[str, Any]] | None = None,
    поставщик_экземпляра_asf: Callable[[str], dict[str, str | None]] | None = None,
    поставщик_удалённых_asf: Callable[[], list[dict] | tuple[dict, ...]] | None = None,
    проверка_удалённого_asf: Callable[[str], dict] | None = None,
    хранилище_удалённых_asf=None,
    поставщик_среды_dotnet: Callable[[], dict[str, Any]] | None = None,
    поставщик_установок_asf: Callable[[str], dict[str, Any]] | None = None,
    поставщик_обновления_панели: Callable[[], dict[str, str | None]] | None = None,
    подготовщик_обновления_панели: Callable[[str, str], dict[str, str]] | None = None,
    поставщик_предпросмотра_asf: Callable[[str], dict[str, str | None]] | None = None,
    управление_процессом_asf: Callable[[dict[str, str]], dict[str, str]] | None = None,
    поставщик_сводки_журнала_asf: Callable[[], dict[str, Any]] | None = None,
    поставщик_плагинов_asf: Callable[[str], tuple[dict[str, str], ...] | list[dict[str, str]]] | None = None,
    центр_команд_asf: Any | None = None,
    поставщик_индекса_чатов_funpay: Callable[[], dict[str, Any]] | None = None,
    поставщик_чата_funpay: Callable[[str], dict[str, Any]] | None = None,
    поставщик_истории_продаж_funpay: Callable[[str | None], dict[str, Any]] | None = None,
    поставщик_истории_продаж_playerok: Callable[[str | None, int], dict[str, Any]] | None = None,
    поставщик_чата_playerok: Callable[[str, str | None], dict[str, Any]] | None = None,
    поставщик_уведомлений_playerok: Callable[[], dict[str, int] | None] | None = None,
    пробный_импорт_steam: Callable[[dict], dict | None] | None = None,
    автозагрузка_демо: bool = False,
    режим_панели: str = "local_read_only",
    адрес: str = "127.0.0.1",
    порт: int = 8765,
) -> ThreadingHTTPServer:
    """Создать сервер, доступный только через IPv4 loopback."""
    if адрес != "127.0.0.1":
        raise ValueError("Веб-панель разрешено привязать только к 127.0.0.1")
    if isinstance(порт, bool) or not isinstance(порт, int) or not 0 <= порт <= 65535:
        raise ValueError("Порт веб-панели должен быть числом от 0 до 65535")
    if not isinstance(токен, str) or len(токен.strip()) < _TOKEN_MIN_LENGTH:
        raise ValueError("Токен веб-панели должен содержать не менее 32 символов")
    if not токен.isascii() or not all(char.isalnum() or char in "-._~" for char in токен):
        raise ValueError("Токен веб-панели должен состоять из ASCII-букв, цифр и символов -._~")
    if not callable(поставщик_снимка):
        raise ValueError("Для веб-панели нужен источник состояния")
    if пробный_импорт_steam is not None and (режим_панели != "demo" or not callable(пробный_импорт_steam)):
        raise ValueError("Пробный импорт разрешён только в демоверсии")
    if not isinstance(автозагрузка_демо, bool):
        raise ValueError("Режим автозагрузки демо должен быть логическим значением")
    if not isinstance(режим_панели, str) or режим_панели not in {"demo", "local_read_only"}:
        raise ValueError("Неизвестный режим веб-панели")
    if поставщик_сравнения is not None and not callable(поставщик_сравнения):
        raise ValueError("Источник сравнения поставщиков должен быть вызываемым")
    if поставщик_заказов is not None and not callable(поставщик_заказов):
        raise ValueError("Источник списка заказов должен быть вызываемым")
    if поставщик_сводки_заказов is not None and not callable(поставщик_сводки_заказов):
        raise ValueError("Источник сводки заказов должен быть вызываемым")
    if поставщик_сверки_funpay is not None and not callable(поставщик_сверки_funpay):
        raise ValueError("Источник сверки FunPay должен быть вызываемым")
    if поставщик_сверки_playerok is not None and not callable(поставщик_сверки_playerok):
        raise ValueError("Источник сверки Playerok должен быть вызываемым")
    if поставщик_цифровой_проверки is not None and not callable(поставщик_цифровой_проверки):
        raise ValueError("Источник цифровой проверки должен быть вызываемым")
    if поставщик_плана_выдачи is not None and not callable(поставщик_плана_выдачи):
        raise ValueError("Источник плана выдачи должен быть вызываемым")
    if поставщик_истории_заказа is not None and not callable(поставщик_истории_заказа):
        raise ValueError("Источник истории заказов должен быть вызываемым")
    if поставщик_каталога is not None and not callable(поставщик_каталога):
        raise ValueError("Источник каталога товаров должен быть вызываемым")
    if поставщик_базы_ответов is not None and not callable(поставщик_базы_ответов):
        raise ValueError("Источник базы ответов должен быть вызываемым")
    if поставщик_событий_проверки is not None and not callable(поставщик_событий_проверки):
        raise ValueError("Источник событий проверки должен быть вызываемым")
    if поставщик_кандидата_funpay is not None and not callable(поставщик_кандидата_funpay):
        raise ValueError("Источник кандидата FunPay должен быть вызываемым")
    if поставщик_остановки is not None and not callable(поставщик_остановки):
        raise ValueError("Источник аварийной остановки должен быть вызываемым")
    if поставщик_снимков_лотов is not None and not callable(поставщик_снимков_лотов):
        raise ValueError("Источник снимков лотов должен быть вызываемым")
    if поставщик_лотов_playerok is not None and not callable(поставщик_лотов_playerok):
        raise ValueError("Источник лотов Playerok должен быть вызываемым")
    if поставщик_лотов_funpay is not None and not callable(поставщик_лотов_funpay):
        raise ValueError("Источник лотов FunPay должен быть вызываемым")
    if поставщик_остатков_склада is not None and not callable(поставщик_остатков_склада):
        raise ValueError("Источник складских остатков должен быть вызываемым")
    if поставщик_финансовых_записей is not None and not callable(поставщик_финансовых_записей):
        raise ValueError("Источник финансовых записей должен быть вызываемым")
    if поставщик_расходов_магазина is not None and not callable(поставщик_расходов_магазина):
        raise ValueError("Источник расходов магазина должен быть вызываемым")
    if поставщик_данных_оборачиваемости is not None and not callable(поставщик_данных_оборачиваемости):
        raise ValueError("Источник оборачиваемости должен быть вызываемым")
    if поставщик_рынка is not None and not callable(поставщик_рынка):
        raise ValueError("Источник рыночной сводки должен быть вызываемым")
    if поставщик_предпросмотра_цен is not None and not callable(поставщик_предпросмотра_цен):
        raise ValueError("Источник предпросмотра цен должен быть вызываемым")
    if поставщик_установленных_модулей is not None and not callable(поставщик_установленных_модулей):
        raise ValueError("Источник установленных модулей должен быть вызываемым")
    if поставщик_журналов is not None and not callable(поставщик_журналов):
        raise ValueError("Источник журналов должен быть вызываемым")
    if хранилище_черновиков_steam is not None and (
        режим_панели != "local_read_only" or поставщик_исходных_профилей_steam is None
        or not all(callable(getattr(хранилище_черновиков_steam, method, None))
                   for method in ("snapshot", "import_selected", "remove", "set_labels"))
    ):
        raise ValueError("Черновики Steam требуют локального источника профилей и хранилища")
    if поставщик_исходных_профилей_steam is not None and not callable(поставщик_исходных_профилей_steam):
        raise ValueError("Источник профилей для сравнения должен быть вызываемым")
    if поставщик_аккаунтов_steam is not None and not callable(поставщик_аккаунтов_steam):
        raise ValueError("Источник профилей Steam должен быть вызываемым")
    if поставщик_резервов_steam is not None and not callable(поставщик_резервов_steam):
        raise ValueError("Источник резервов Steam должен быть вызываемым")
    if поставщик_привязки_steam is not None and not callable(поставщик_привязки_steam):
        raise ValueError("Источник привязки Steam должен быть вызываемым")
    if сохранитель_метаданных_аккаунта_steam is not None and not callable(
        сохранитель_метаданных_аккаунта_steam,
    ):
        raise ValueError("Источник сохранения меток профиля должен быть вызываемым")
    if поставщик_инвентаря_steam is not None and not callable(поставщик_инвентаря_steam):
        raise ValueError("Источник снимка ASF Inventory должен быть вызываемым")
    if поставщик_сверки_инвентаря_steam is not None and not callable(поставщик_сверки_инвентаря_steam):
        raise ValueError("Источник сверки инвентаря Steam должен быть вызываемым")
    if поставщик_истории_профиля_steam is not None and not callable(поставщик_истории_профиля_steam):
        raise ValueError("Источник истории профиля Steam должен быть вызываемым")
    if поставщик_журнала_funpay_steam is not None and not callable(поставщик_журнала_funpay_steam):
        raise ValueError("Источник журнала FunPay должен быть вызываемым")
    if поставщик_предпросмотра_перемещения_steam is not None and not callable(поставщик_предпросмотра_перемещения_steam):
        raise ValueError("Источник предпросмотра перемещения Steam должен быть вызываемым")
    if поставщик_товаров_маршрута_steam is not None and not callable(поставщик_товаров_маршрута_steam):
        raise ValueError("Источник товаров для маршрута Steam должен быть вызываемым")
    if поставщик_предпросмотра_маршрута_steam is not None and not callable(
        поставщик_предпросмотра_маршрута_steam,
    ):
        raise ValueError("Источник предпросмотра маршрута Steam должен быть вызываемым")
    if поставщик_карты_steam is not None and not callable(поставщик_карты_steam):
        raise ValueError("Источник состояния карты Steam должен быть вызываемым")
    if поставщик_наборов_steam is not None and not callable(поставщик_наборов_steam):
        raise ValueError("Источник расчёта наборов Steam должен быть вызываемым")
    if поставщик_статуса_asf is not None and not callable(поставщик_статуса_asf):
        raise ValueError("Источник статуса ASF должен быть вызываемым")
    if поставщик_проверки_steamid_asf is not None and not callable(поставщик_проверки_steamid_asf):
        raise ValueError("Источник проверки SteamID64 ASF должен быть вызываемым")
    if поставщик_сводки_фарма_asf is not None and not callable(поставщик_сводки_фарма_asf):
        raise ValueError("Источник сводки фарма ASF должен быть вызываемым")
    if поставщик_индекса_чатов_funpay is not None and not callable(поставщик_индекса_чатов_funpay):
        raise ValueError("Источник индекса чатов FunPay должен быть вызываемым")
    if поставщик_чата_funpay is not None and not callable(поставщик_чата_funpay):
        raise ValueError("Источник чата FunPay должен быть вызываемым")
    if поставщик_истории_продаж_funpay is not None and not callable(поставщик_истории_продаж_funpay):
        raise ValueError("Источник истории продаж FunPay должен быть вызываемым")
    if поставщик_истории_продаж_playerok is not None and not callable(поставщик_истории_продаж_playerok):
        raise ValueError("Источник истории продаж Playerok должен быть вызываемым")
    if поставщик_чата_playerok is not None and not callable(поставщик_чата_playerok):
        raise ValueError("Источник чатов Playerok должен быть вызываемым")
    if поставщик_уведомлений_playerok is not None and not callable(поставщик_уведомлений_playerok):
        raise ValueError("Источник сводки уведомлений Playerok должен быть вызываемым")
    if поставщик_удалённых_asf is not None and not callable(поставщик_удалённых_asf):
        raise ValueError("Источник списка удалённых ASF должен быть вызываемым")
    if проверка_удалённого_asf is not None and not callable(проверка_удалённого_asf):
        raise ValueError("Источник проверки удалённого ASF должен быть вызываемым")
    if хранилище_удалённых_asf is not None and (
        not callable(getattr(хранилище_удалённых_asf, "snapshot", None))
        or not callable(getattr(хранилище_удалённых_asf, "save", None))
    ):
        raise ValueError("Хранилище удалённых ASF должно поддерживать чтение и сохранение.")
    if поставщик_среды_dotnet is not None and not callable(поставщик_среды_dotnet):
        raise ValueError("Источник проверки среды .NET должен быть вызываемым")
    if поставщик_сводки_журнала_asf is not None and not callable(поставщик_сводки_журнала_asf):
        raise ValueError("Источник сводки журнала ASF должен быть вызываемым")
    if поставщик_плагинов_asf is not None and not callable(поставщик_плагинов_asf):
        raise ValueError("Источник списка плагинов ASF должен быть вызываемым")

    def собрать_отчёт_помощника():
        def optional(provider):
            try:
                return provider() if provider else None
            except Exception:
                return None
        return сформировать_отчёт_администратора(
            поставщик_снимка(), optional(поставщик_журналов),
            финансовые_записи=optional(поставщик_финансовых_записей),
            журнал_расходов=optional(поставщик_расходов_магазина),
            каталог=optional(поставщик_каталога_помощника or поставщик_каталога),
        )

    # Позиция в общем журнале не покидает сервер. Курсоры действуют только в этом экземпляре панели.
    history_cursors: dict[str, tuple[tuple[str, str | None, bool, bool, bytes | None], int | None]] = {}
    history_lock = threading.Lock()

    def remember_history_position(scope, before):
        token = secrets.token_hex(16)
        with history_lock:
            if len(history_cursors) >= 256:
                del history_cursors[next(iter(history_cursors))]
            history_cursors[token] = (scope, before)
        return token

    def публичные_удалённые_asf() -> list[dict]:
        # Наружу передаются только проверенные публичные поля.
        instances = поставщик_удалённых_asf() if поставщик_удалённых_asf else []
        if not isinstance(instances, (list, tuple)) or len(instances) > 32:
            raise ValueError("Некорректный список")
        result = []
        ids = set()
        for instance in instances:
            if not isinstance(instance, dict) or set(instance) != {"id", "название", "боты"}:
                raise ValueError("Некорректный экземпляр")
            identifier, name, bots = instance["id"], instance["название"], instance["боты"]
            if (
                not isinstance(identifier, str)
                or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", identifier) is None
                or safe_asf_plugin_field(identifier) != identifier
                or identifier in ids
                or not isinstance(name, str)
                or safe_asf_plugin_field(name) != name
                or not isinstance(bots, (list, tuple))
                or len(bots) > 128
                or any(not isinstance(bot, str) or safe_asf_plugin_field(bot) != bot for bot in bots)
            ):
                raise ValueError("Некорректные публичные поля")
            ids.add(identifier)
            result.append({"id": identifier, "название": name, "боты": list(bots)})
        return result

    def безопасный_снимок_удалённых_asf(snapshot):
        if (
            not isinstance(snapshot, dict) or set(snapshot) != {"версия", "экземпляры"}
            or not isinstance(snapshot["версия"], str)
            or re.fullmatch(r"[0-9a-f]{64}", snapshot["версия"]) is None
            or not isinstance(snapshot["экземпляры"], list)
            or len(snapshot["экземпляры"]) > 16
        ):
            raise ValueError("Некорректный снимок")
        fields = {"id", "название", "адрес", "переменная_пароля", "боты"}
        for item in snapshot["экземпляры"]:
            if not isinstance(item, dict) or set(item) != fields:
                raise ValueError("Некорректная запись")
            if (
                any(not isinstance(item[key], str) for key in fields - {"боты"})
                or not isinstance(item["боты"], list)
                or not all(isinstance(bot, str) for bot in item["боты"])
            ):
                raise ValueError("Некорректная запись")
        return snapshot

    class _Сервер(ThreadingHTTPServer):
        daemon_threads = True
        block_on_close = False

        def server_close(self):
            try:
                if подписки_модулей is not None:
                    подписки_модулей.close()
            finally:
                super().server_close()

    class _Обработчик(BaseHTTPRequestHandler):
        server_version = "SteamCartDashboard"
        sys_version = ""

        def log_message(self, _format: str, *args: object) -> None:
            # Не записываем заголовки запросов, адреса и возможные данные авторизации.
            return

        def _параметры_профиля(self, name: str, *, required: bool = False) -> dict[str, Any] | None:
            # Прежние клиенты без If-Match используют текущий профиль. Для
            # карточки передаём проверенный снимок без повторного чтения файла.
            versions = self.headers.get_all("If-Match")
            if not versions and not required:
                return {}
            if поставщик_привязки_steam is not None:
                try:
                    binding = поставщик_привязки_steam(name)
                    if versions == [f'"{_версия_привязки_steam(name, binding)}"']:
                        return {"binding": binding}
                except (KeyError, OSError, TypeError, ValueError):
                    pass
            self._ответ(412, "Загрузите профили заново".encode("utf-8"), "text/plain; charset=utf-8")
            return None

        def _заголовки(self, тип: str) -> None:
            self.send_header("Content-Type", тип)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; connect-src 'self'; script-src 'self'; "
                "style-src 'self' 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'",
            )

        def _ответ(self, код: int, тело: bytes, тип: str, *, etag: str | None = None) -> None:
            self.send_response(код)
            self._заголовки(тип)
            if etag is not None:
                self.send_header("ETag", f'"{etag}"')
            self.send_header("Content-Length", str(len(тело)))
            self.end_headers()
            self.wfile.write(тело)

        def _локальный_host(self) -> bool:
            host = self.headers.get("Host", "").strip().lower()
            allowed = {"localhost", "127.0.0.1"}
            hostname, separator, supplied_port = host.rpartition(":")
            return bool(
                separator
                and hostname in allowed
                and supplied_port.isdigit()
                and supplied_port == str(self.server.server_port)
            )

        def _авторизован(self) -> bool:
            header = self.headers.get("Authorization", "")
            scheme, separator, provided = header.partition(" ")
            if not (separator and scheme.lower() == "bearer" and provided):
                return False
            try:
                return hmac.compare_digest(токен.encode("ascii"), provided.encode("ascii"))
            except UnicodeEncodeError:
                return False

        def do_GET(self) -> None:
            if not self._локальный_host():
                self._ответ(421, "Неверный адрес панели".encode("utf-8"), "text/plain; charset=utf-8")
                return
            path = urlsplit(self.path).path
            if path == "/api/automation/stop-status":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query:
                    self._ответ(400, b"Invalid query", "text/plain; charset=utf-8")
                    return
                try:
                    active = поставщик_остановки() if поставщик_остановки else None
                    if type(active) is not bool:
                        raise ValueError()
                except Exception:
                    self._ответ(503, "Состояние недоступно".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                body = json.dumps({"активна": active}, ensure_ascii=False).encode("utf-8")
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            candidate_route = re.fullmatch(r"/api/funpay/candidate/([A-Z0-9]{4,24})", path)
            if candidate_route:
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query:
                    self._ответ(400, b"Invalid query", "text/plain; charset=utf-8")
                    return
                try:
                    if поставщик_кандидата_funpay is None:
                        raise ValueError()
                    result = поставщик_кандидата_funpay(candidate_route[1])
                    body = json.dumps(result, ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, "Источники недоступны".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            queue_route = re.fullmatch(r"/api/queues/(funpay|playerok)/review", path)
            if queue_route:
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                query = urlsplit(self.path).query
                if query and not re.fullmatch(r"before=[1-9][0-9]{0,18}", query):
                    self._ответ(400, b"Invalid query", "text/plain; charset=utf-8")
                    return
                before = int(query[7:]) if query else None
                if before is not None and before > 2**63 - 1:
                    self._ответ(400, b"Invalid cursor", "text/plain; charset=utf-8")
                    return
                try:
                    result = поставщик_событий_проверки(
                        "FunPay" if queue_route[1] == "funpay" else "Playerok", before
                    ) if поставщик_событий_проверки else None
                    if result is None:
                        raise ValueError()
                    body = json.dumps(result, ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, "Очередь недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/listings/rules":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or хранилище_правил_лотов is None:
                    self._ответ(503, b"Listing rules unavailable", "text/plain; charset=utf-8")
                    return
                try:
                    result = {"rules": хранилище_правил_лотов.list()}
                except Exception:
                    self._ответ(503, b"Listing rules unavailable", "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            draft_route = re.fullmatch(r"/api/listings/drafts(?:/([1-9][0-9]{0,3}))?", path)
            if draft_route:
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or (draft_route[1] and int(draft_route[1]) > 1000):
                    self._ответ(400, b"Invalid query", "text/plain; charset=utf-8")
                    return
                if поставщик_журнала_черновиков is None:
                    self._ответ(503, b"Draft journal unavailable", "text/plain; charset=utf-8")
                    return
                try:
                    entries = поставщик_журнала_черновиков(int(draft_route[1]) if draft_route[1] else None)
                    if draft_route[1] and not entries:
                        self._ответ(404, b"Draft not found", "text/plain; charset=utf-8")
                        return
                    body = json.dumps({"entries": entries}, ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, b"Draft journal unavailable", "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/admin/diagnostics":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                query = urlsplit(self.path).query
                if query not in ("", "mode=local_ai"):
                    self._ответ(400, b"Invalid query", "text/plain; charset=utf-8")
                    return
                if query and локальный_ии is None:
                    self._ответ(503, b"Local AI unavailable", "text/plain; charset=utf-8")
                    return
                try:
                    report = собрать_отчёт_помощника()
                    if query:
                        report = уточнить_отчёт_локальной_моделью(report, локальный_ии)
                    payload = {"журналы_доступны": report.журналы_доступны, "советы": [
                        {"тема": item.тема, "наблюдение": item.наблюдение, "действие": item.действие}
                        for item in report.советы
                    ]}
                except Exception:
                    self._ответ(503, b"Unavailable", "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/demo/shop-scenarios":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if режим_панели != "demo" or urlsplit(self.path).query:
                    self._ответ(404, b"Not found", "text/plain; charset=utf-8")
                    return
                try:
                    from services.shop_sandbox_scenarios import (
                        КОЛИЧЕСТВО_СЦЕНАРИЕВ_МАГАЗИНА, выполнить_сценарии_магазина,
                    )
                    steps = выполнить_сценарии_магазина()
                    if len(steps) != КОЛИЧЕСТВО_СЦЕНАРИЕВ_МАГАЗИНА:
                        raise ValueError("Число сценариев не совпадает")
                    payload = {"количество": len(steps), "шаги": steps}
                except Exception:
                    self._ответ(503, b"Unavailable", "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                            "application/json; charset=utf-8")
                return
            if path == "/api/demo/steam-stock-scenario":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if режим_панели != "demo" or urlsplit(self.path).query:
                    self._ответ(404, b"Not found", "text/plain; charset=utf-8")
                    return
                try:
                    from services.steam_stock_sandbox import выполнить_сценарий_склада_steam
                    payload = {"шаги": выполнить_сценарий_склада_steam()}
                except Exception:
                    self._ответ(503, b"Unavailable", "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                            "application/json; charset=utf-8")
                return
            if path == "/api/demo/steam-route-preview":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if режим_панели != "demo" or urlsplit(self.path).query:
                    self._ответ(404, b"Not found", "text/plain; charset=utf-8")
                    return
                try:
                    from services.steam_stock_sandbox import предпросмотреть_маршрут_склада_steam
                    payload = предпросмотреть_маршрут_склада_steam()
                except Exception:
                    self._ответ(503, b"Unavailable", "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                            "application/json; charset=utf-8")
                return
            if path == "/api/steam/route-products":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if режим_панели != "local_read_only":
                    self._ответ(404, b"Not found", "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or поставщик_товаров_маршрута_steam is None:
                    self._ответ(503, "Товары маршрута Steam недоступны".encode("utf-8"),
                                "text/plain; charset=utf-8")
                    return
                try:
                    rows = поставщик_товаров_маршрута_steam()
                    if not isinstance(rows, (tuple, list)) or len(rows) > 1000:
                        raise ValueError()
                    products = []
                    seen = set()
                    for row in rows:
                        if (
                            not isinstance(row, dict)
                            or set(row) != {"товар", "название"}
                            or not isinstance(row["товар"], str)
                            or not row["товар"]
                            or len(row["товар"]) > 256
                            or not isinstance(row["название"], str)
                            or not row["название"].strip()
                            or len(row["название"]) > 256
                            or row["товар"] in seen
                        ):
                            raise ValueError()
                        seen.add(row["товар"])
                        products.append({"товар": row["товар"], "название": row["название"]})
                    payload = {"товары": products}
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    if len(body) > 256 * 1024:
                        raise ValueError()
                except Exception:
                    self._ответ(503, "Товары маршрута Steam недоступны".encode("utf-8"),
                                "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/steam/set-estimates":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                try:
                    summary = поставщик_наборов_steam() if поставщик_наборов_steam else None
                    if not isinstance(summary, dict) or summary.get("состояние") not in {
                        "нет_снимка", "нет_правил", "не_подтверждено", "готово",
                    }:
                        raise ValueError("Некорректная сводка")
                    rows = summary.get("товары")
                    if not isinstance(rows, list) or len(rows) > 1000:
                        raise ValueError("Некорректный список")
                    safe_rows = []
                    for row in rows:
                        name, count = row["название"], row["наборов"]
                        if (not isinstance(name, str) or not name.strip() or len(name) > 200
                                or type(count) is not int or not 0 <= count <= 1_000_000):
                            raise ValueError("Некорректный товар")
                        safe_rows.append({"название": name, "наборов": count})
                    payload = {"состояние": summary["состояние"], "товары": safe_rows}
                    if "сверка" in summary:
                        reconciliation = summary["сверка"]
                        if not isinstance(reconciliation, dict) or reconciliation.get("состояние") not in {
                            "нет_базы", "нет_единиц", "конфликт", "не_подтверждено", "готово",
                        }:
                            raise ValueError("Некорректная сверка")
                        safe_reconciliation = {"состояние": reconciliation["состояние"]}
                        if reconciliation["состояние"] == "готово":
                            for key in ("новых", "свободных", "заблокированных"):
                                value = reconciliation.get(key)
                                if type(value) is not int or not 0 <= value <= 10_000:
                                    raise ValueError("Некорректный счётчик сверки")
                                safe_reconciliation[key] = value
                        payload["сверка"] = safe_reconciliation
                except Exception:
                    self._ответ(503, b"Unavailable", "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                            "application/json; charset=utf-8")
                return
            if path == "/api/steam/product-mapping":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if поставщик_карты_steam is None:
                    self._ответ(503, b"Unavailable", "text/plain; charset=utf-8")
                    return
                try:
                    summary = поставщик_карты_steam()
                    states = {"нет_снимка", "нет_карты", "готово", "не_подтверждено"}
                    keys = ("карточек", "привязано", "без_привязки", "вне_снимка")
                    if not isinstance(summary, dict) or summary.get("состояние") not in states:
                        raise ValueError("Некорректное состояние карты")
                    payload = {"состояние": summary["состояние"]}
                    for key in keys:
                        value = summary.get(key)
                        if value is not None and (isinstance(value, bool) or not isinstance(value, int)
                                                  or not 0 <= value <= 1_000_000):
                            raise ValueError("Некорректная сводка карты")
                        payload[key] = value
                except Exception:
                    self._ответ(503, b"Unavailable", "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                            "application/json; charset=utf-8")
                return
            if path in {"/api/steam/asf-commands", "/api/steam/asf-command-history"}:
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if центр_команд_asf is None:
                    self._ответ(503, b"Unavailable", "text/plain; charset=utf-8")
                    return
                data = центр_команд_asf.catalog() if path.endswith("commands") else центр_команд_asf.history()
                self._ответ(200, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/":
                page = _HTML
                if поставщик_журнала_черновиков is not None and сохранитель_черновиков is not None:
                    page = page.replace('id="действия-журнала-лотов" hidden', 'id="действия-журнала-лотов"', 1)
                if хранилище_правил_лотов is not None:
                    page = page.replace('id="панель-правил-лотов" hidden', 'id="панель-правил-лотов"', 1)
                    page = page.replace('id="подготовить-по-правилам" hidden', 'id="подготовить-по-правилам"', 1)
                if управление_процессом_asf is not None and режим_панели in {"local_read_only", "demo"}:
                    registry_listing = getattr(управление_процессом_asf, "список_экземпляров", None)
                    try:
                        instances = registry_listing() if callable(registry_listing) else (
                            {"ид": "default", "название": "Текущий экземпляр"},
                        )
                        valid_instances = (
                            isinstance(instances, (tuple, list))
                            and 1 <= len(instances) <= 16
                            and all(
                                isinstance(item, dict)
                                and set(item) == {"ид", "название"}
                                and isinstance(item["ид"], str)
                                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", item["ид"], re.ASCII)
                                and isinstance(item["название"], str)
                                and item["название"].strip()
                                and len(item["название"]) <= 80
                                and not any(ord(char) < 32 or ord(char) == 127 for char in item["название"])
                                for item in instances
                            )
                            and len({item["ид"] for item in instances}) == len(instances)
                        )
                    except (TypeError, ValueError, RuntimeError):
                        valid_instances = False
                        instances = ()
                    if valid_instances:
                        options = "".join(
                            f'<option value="{html.escape(item["ид"], quote=True)}">'
                            f'{html.escape(item["название"])}</option>'
                            for item in instances
                        )
                        page = page.replace(
                            '<option value="default">Выберите зарегистрированный экземпляр</option>',
                            options,
                            1,
                        )
                        page = page.replace(
                            'id="панель-процесса-asf" hidden',
                            'id="панель-процесса-asf" data-enabled="true" hidden', 1,
                        )
                if поставщик_индекса_чатов_funpay is not None and режим_панели in {"local_read_only", "demo"}:
                    page = page.replace('id="funpay-index" data-available="false"',
                                        'id="funpay-index" data-available="true"', 1)
                if поставщик_чата_funpay is not None and режим_панели in {"local_read_only", "demo"}:
                    page = page.replace('id="funpay-inbox" data-available="false"',
                                        'id="funpay-inbox" data-available="true"', 1)
                if хранилище_черновиков_steam is not None:
                    page = page.replace(
                        '<details id="импорт-профилей-steam">',
                        '<details id="импорт-профилей-steam" data-drafts="true">', 1,
                    )
                if автозагрузка_демо:
                    demo_module_management = (
                        "true" if хранилище_модулей is not None and подписки_модулей is not None else "false"
                    )
                    page = page.replace(
                        '<input id="токен" type="password" autocomplete="current-password" required>',
                        '<input id="токен" type="password" autocomplete="current-password" '
                        f'value="{html.escape(токен, quote=True)}" data-demo-autoload="true" '
                        f'data-demo-module-management="{demo_module_management}" required>',
                        1,
                    )
                self._ответ(200, page.encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/app.js":
                self._ответ(200, _JS.encode("utf-8"), "text/javascript; charset=utf-8")
                return
            if path in {"/api/steam/asf-plugins", "/api/steam/asf-instance", "/api/steam/asf-plugin-evidence"}:
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    params = parse_qs(
                        urlsplit(self.path).query,
                        keep_blank_values=True,
                        strict_parsing=True,
                    )
                    profiles = params.get("profile")
                    if (
                        set(params) != {"profile"}
                        or not isinstance(profiles, list)
                        or len(profiles) != 1
                        or not profiles[0].strip()
                        or len(profiles[0]) > 80
                        or any(unicodedata.category(char).startswith("C") for char in profiles[0])
                    ):
                        raise ValueError("Invalid ASF profile query")
                except (TypeError, ValueError):
                    self._ответ(400, "Параметр профиля ASF задан некорректно".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if path == "/api/steam/asf-instance":
                    try:
                        if поставщик_экземпляра_asf is None:
                            raise ValueError("Диагностика ASF недоступна")
                        result = поставщик_экземпляра_asf(profiles[0])
                        state, version = result["состояние"], result["версия"]
                        if state in {"доступен", "демо"}:
                            if not valid_asf_instance_version(version):
                                raise ValueError("Некорректная версия ASF")
                        elif state not in {"нет доступа", "недоступен", "неверный ответ"} or version is not None:
                            raise ValueError("Некорректное состояние ASF")
                        body = json.dumps({
                            "состояние": state, "версия": version,
                            "проверено_в": datetime.now(timezone.utc).isoformat(),
                        }, ensure_ascii=False).encode("utf-8")
                    except Exception:
                        self._ответ(503, "Проверка экземпляра ASF временно недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                        return
                    self._ответ(200, body, "application/json; charset=utf-8")
                    return
                if поставщик_плагинов_asf is None:
                    self._ответ(503, "Список плагинов ASF временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    payload = _снимок_плагинов_asf(
                        поставщик_плагинов_asf(profiles[0]), режим_панели,
                    )
                    if path == "/api/steam/asf-plugin-evidence":
                        from services.asf_plugin_evidence import оценить_плагины_asf

                        version = None
                        if поставщик_экземпляра_asf is not None:
                            instance = поставщик_экземпляра_asf(profiles[0])
                            state, candidate = instance["состояние"], instance["версия"]
                            if state in {"доступен", "демо"}:
                                if not valid_asf_instance_version(candidate):
                                    raise ValueError("Некорректная версия ASF")
                                version = candidate
                            elif state not in {"нет доступа", "недоступен", "неверный ответ"} or candidate is not None:
                                raise ValueError("Некорректное состояние ASF")
                        payload["версия_asf"] = version
                        payload["плагины"] = оценить_плагины_asf(payload["плагины"], version)
                        from services.asf_plugin_update_plan import plugin_update_candidates
                        for plugin in payload["плагины"]:
                            plugin["кандидаты"] = plugin_update_candidates(plugin["название"])
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    if len(body) > 256 * 1024:
                        raise ValueError("ASF plugin response too large")
                except Exception:
                    self._ответ(503, "Не удалось безопасно прочитать список плагинов ASF".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/funpay/inbox/chats":
                plain = "text/plain; charset=utf-8"
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode(), plain)
                    return
                if urlsplit(self.path).query:
                    self._ответ(400, "Параметры списка чатов не поддерживаются".encode(), plain)
                    return
                if режим_панели not in {"local_read_only", "demo"} or поставщик_индекса_чатов_funpay is None:
                    self._ответ(503, "Локальный список чатов FunPay недоступен".encode(), plain)
                    return
                try:
                    payload = _снимок_индекса_чатов_funpay(поставщик_индекса_чатов_funpay())
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(503, "Не удалось безопасно прочитать список чатов FunPay".encode(), plain)
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/funpay/inbox/messages":
                plain = "text/plain; charset=utf-8"
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode(), plain)
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=2)
                    if set(params) != {"chat_id"} or len(params["chat_id"]) != 1:
                        raise ValueError
                    chat_id = params["chat_id"][0]
                    if not re.fullmatch(r"[1-9][0-9]{0,14}", chat_id):
                        raise ValueError
                except (TypeError, ValueError):
                    self._ответ(400, "Нужен один числовой ID чата FunPay".encode(), plain)
                    return
                if режим_панели not in {"local_read_only", "demo"} or поставщик_чата_funpay is None:
                    self._ответ(503, "Просмотр чата FunPay временно недоступен".encode(), plain)
                    return
                try:
                    payload = _снимок_чата_funpay(поставщик_чата_funpay(chat_id), chat_id)
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    if len(body) > 512 * 1024:
                        raise ValueError
                except Exception:
                    self._ответ(503, "Не удалось безопасно прочитать чат FunPay".encode(), plain)
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/funpay/sales-history":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True,
                                      strict_parsing=True, max_num_fields=1)
                    if set(params) - {"cursor"} or any(len(v) != 1 for v in params.values()):
                        raise ValueError
                    cursor = params.get("cursor", [None])[0]
                    if (cursor is not None and not re.fullmatch(r"[A-Z0-9]{4,24}", cursor)
                            or режим_панели == "demo" and cursor not in (None, "DEMO0001")):
                        raise ValueError
                except (TypeError, ValueError):
                    self._ответ(400, "Параметры истории FunPay заданы некорректно".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if режим_панели != "demo" and поставщик_истории_продаж_funpay is None:
                    self._ответ(503, "История FunPay недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    raw = (_демо_продажи_funpay(cursor) if режим_панели == "demo"
                           else поставщик_истории_продаж_funpay(cursor))
                    payload = _страница_продаж_funpay(raw, cursor)
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(503, "Не удалось безопасно прочитать историю FunPay".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/playerok/sales-history":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    from services.playerok_deal_history import _cursor
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True,
                                      strict_parsing=True, max_num_fields=2)
                    if set(params) - {"cursor", "limit"} or any(len(v) != 1 for v in params.values()):
                        raise ValueError("Некорректные параметры")
                    cursor = params.get("cursor", [None])[0]
                    limit_text = params.get("limit", ["24"])[0]
                    if (cursor is not None and not _cursor(cursor)) or not re.fullmatch(r"[1-9][0-9]?", limit_text):
                        raise ValueError("Некорректные параметры")
                    limit = int(limit_text)
                    if limit > 24 or (режим_панели == "demo" and cursor is not None and not re.fullmatch(r"demo-([1-9]|1[0-9]|2[0-4])", cursor)):
                        raise ValueError("Некорректная страница")
                except (TypeError, ValueError):
                    self._ответ(400, "Параметры истории Playerok заданы некорректно".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if режим_панели != "demo" and поставщик_истории_продаж_playerok is None:
                    self._ответ(503, "История Playerok недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    raw = (_демо_продажи_playerok(cursor, limit) if режим_панели == "demo"
                           else поставщик_истории_продаж_playerok(cursor, limit))
                    payload = _страница_продаж_playerok(raw, limit, cursor)
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(503, "Не удалось безопасно прочитать историю Playerok".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path in {"/api/playerok/inbox/chats", "/api/playerok/inbox/messages"}:
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                view = "чаты" if path.endswith("/chats") else "сообщения"
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if view == "чаты":
                        if params:
                            raise ValueError("Параметры списка чатов не поддерживаются")
                        chat_id = None
                    else:
                        if set(params) != {"chat_id"} or len(params["chat_id"]) != 1:
                            raise ValueError("Нужен один ID чата")
                        chat_id = params["chat_id"][0]
                        if (
                            not chat_id.strip()
                            or len(chat_id) > 256
                            or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in chat_id)
                        ):
                            raise ValueError("Некорректный ID чата")
                except (TypeError, ValueError):
                    self._ответ(400, "Параметры чатов Playerok заданы некорректно".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_чата_playerok is None:
                    self._ответ(503, "Просмотр чатов Playerok временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    payload = _снимок_входящих_playerok(
                        поставщик_чата_playerok(view, chat_id), view,
                    )
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    if len(body) > 512 * 1024:
                        raise ValueError("Ответ Playerok слишком большой")
                except Exception:
                    self._ответ(503, "Не удалось безопасно прочитать чаты Playerok".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/system/plugin-subscriptions":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or подписки_модулей is None:
                    self._ответ(503, "Подписки недоступны".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(подписки_модулей.status(), ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/system/plugin-staging-audit":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or хранилище_модулей is None:
                    self._ответ(503, "Журнал недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    result = хранилище_модулей().audit()
                except Exception:
                    self._ответ(503, "Журнал недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/system/plugin-staging":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or хранилище_модулей is None:
                    self._ответ(503, "Проектное хранилище недоступно".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    result = хранилище_модулей().snapshot()
                except Exception:
                    self._ответ(503, "Не удалось прочитать хранилище".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/system/panel-update-preview":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query:
                    self._ответ(400, "Параметры не поддерживаются".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    if поставщик_обновления_панели is None:
                        raise ValueError("Проверка недоступна")
                    payload = dict(поставщик_обновления_панели())
                    payload["подпись_настроена"] = bool(update_signatures.TRUSTED_UPDATE_KEYS)
                    payload["можно_подготовить"] = (подготовщик_обновления_панели is not None
                                                   and payload["подпись_настроена"] and payload.get("состояние") == "доступно")
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, "Проверка обновлений недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/system/asf-update-preview":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, strict_parsing=True)
                    versions = params.get("version", [])
                    if set(params) != {"version"} or len(versions) != 1 or not valid_asf_instance_version(versions[0]):
                        raise ValueError("Некорректная версия ASF")
                except ValueError:
                    self._ответ(400, "Некорректная версия ASF".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    if поставщик_предпросмотра_asf is None:
                        raise ValueError("Предпросмотр недоступен")
                    payload = поставщик_предпросмотра_asf(versions[0])
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, "Предпросмотр обновления ASF недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/system/asf-remote-config":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query:
                    self._ответ(400, "Некорректный запрос".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if режим_панели != "local_read_only" or хранилище_удалённых_asf is None:
                    self._ответ(409, "Редактор удалённых ASF недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    snapshot = безопасный_снимок_удалённых_asf(хранилище_удалённых_asf.snapshot())
                    body = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, "Реестр ASF временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path in {"/api/system/asf-remote-instances", "/api/system/asf-remote-status"}:
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                query = urlsplit(self.path).query
                identifier = None
                try:
                    if path == "/api/system/asf-remote-instances":
                        if query:
                            raise ValueError("Некорректный запрос")
                    else:
                        params = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=2, errors="strict")
                        if set(params) != {"instance"} or len(params["instance"]) != 1:
                            raise ValueError("Некорректный запрос")
                        identifier = params["instance"][0]
                        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", identifier) is None:
                            raise ValueError("Некорректный запрос")
                except (ValueError, UnicodeError):
                    self._ответ(400, "Некорректный запрос ASF".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    instances = публичные_удалённые_asf()
                    if identifier is None:
                        payload = {"экземпляры": instances}
                    else:
                        if not any(item["id"] == identifier for item in instances):
                            self._ответ(404, "Экземпляр ASF не настроен".encode("utf-8"), "text/plain; charset=utf-8")
                            return
                        if проверка_удалённого_asf is None:
                            raise ValueError("Проверка недоступна")
                        status = проверка_удалённого_asf(identifier)
                        if (
                            not isinstance(status, dict)
                            or set(status) != {"состояние", "версия"}
                            or status["состояние"] not in ("доступен", "недоступен", "нет доступа", "неверный ответ")
                            or (status["версия"] is not None and not valid_asf_instance_version(status["версия"]))
                        ):
                            raise ValueError("Некорректный результат")
                        payload = {"состояние": status["состояние"], "версия": status["версия"]}
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, "Проверка удалённого ASF недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/system/asf-installations":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, strict_parsing=True)
                    directories = params.get("directory", [""])
                    if set(params) - {"directory"} or len(directories) != 1:
                        raise ValueError("Выберите один каталог")
                    directory = directories[0]
                    if len(directory) > 512 or any(not char.isprintable() for char in directory):
                        raise ValueError("Некорректный каталог")
                except ValueError:
                    self._ответ(400, "Некорректный каталог ASF".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    if поставщик_установок_asf is None:
                        raise ValueError("Проверка недоступна")
                    payload = поставщик_установок_asf(directory)
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, "Проверка установок ASF недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/system/dotnet-runtime":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query:
                    self._ответ(400, "Параметры проверки среды .NET не поддерживаются".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_среды_dotnet is None:
                    self._ответ(503, "Проверка среды .NET временно недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    payload = поставщик_среды_dotnet()
                    versions = payload.get("версии") if isinstance(payload, dict) else None
                    aspnet_versions = payload.get("версии_aspnet") if isinstance(payload, dict) else None
                    if (
                        not isinstance(payload, dict)
                        or set(payload) != {"проверено", "версии", "net_11_установлен", "версии_aspnet", "пара_11_найдена"}
                        or type(payload.get("проверено")) is not bool
                        or type(payload.get("net_11_установлен")) is not bool
                        or type(payload.get("пара_11_найдена")) is not bool
                        or any(
                            not isinstance(items, list)
                            or len(items) > 64
                            or any(
                                not isinstance(version, str)
                                or len(version) > 32
                                or _DOTNET_RUNTIME_VERSION.fullmatch(version) is None
                                for version in items
                            )
                            or len(set(items)) != len(items)
                            for items in (versions, aspnet_versions)
                        )
                        or payload["net_11_установлен"] != any(
                            version.startswith("11.0.") for version in versions
                        )
                        or (payload["пара_11_найдена"] and (
                            not payload["net_11_установлен"]
                            or not any(version.startswith("11.0.") for version in aspnet_versions)
                        ))
                    ):
                        raise ValueError("Неподтверждённый результат диагностики .NET")
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(503, "Не удалось безопасно проверить среду .NET".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/system/asf-log-diagnostics":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query:
                    self._ответ(400, "Параметры проверки журнала ASF не поддерживаются".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_сводки_журнала_asf is None:
                    self._ответ(503, "Проверка журнала ASF временно недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    payload = _безопасная_сводка_журнала_asf(
                        поставщик_сводки_журнала_asf(),
                    )
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(503, "Не удалось безопасно прочитать сводку журнала ASF".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/steam/accounts":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query:
                    self._ответ(400, "Параметры списка профилей не поддерживаются".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_аккаунтов_steam is None:
                    self._ответ(
                        503,
                        "Профили Steam временно недоступны".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    profile_source = поставщик_аккаунтов_steam()
                    payload = _снимок_профилей_steam(profile_source, режим_панели)
                    if режим_панели == "demo" and profile_source and "версия_импорта" in profile_source:
                        demo_revision = profile_source["версия_импорта"]
                        if not isinstance(demo_revision, str) or not re.fullmatch("[a-f0-9]{32}", demo_revision):
                            raise ValueError("Некорректная версия импорта")
                        payload["версия_импорта"] = demo_revision
                    if поставщик_резервов_steam is not None:
                        _добавить_резервы_профилей(payload["аккаунты"], поставщик_резервов_steam)
                    if режим_панели == "local_read_only" and сохранитель_метаданных_аккаунта_steam is not None:
                        for item in payload["аккаунты"]:
                            item["версия_меток"] = версия_меток_steam(item["имя"], item)
                    if поставщик_привязки_steam is not None:
                        for profile in payload["аккаунты"]:
                            profile["версия_привязки"] = _версия_привязки_steam(profile["имя"], profile)
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    if len(body) > 256 * 1024:
                        raise ValueError("Снимок профилей превышает размер ответа")
                except Exception:
                    self._ответ(
                        503,
                        "Профили Steam временно недоступны".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/logs":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_журналов is None:
                    self._ответ(
                        503,
                        "Просмотр журналов временно недоступен".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    if urlsplit(self.path).query:
                        raise ValueError("Параметры журналов не поддерживаются")
                    payload = поставщик_журналов()
                    logs = payload.get("журналы") if isinstance(payload, dict) else None
                    if not isinstance(logs, list) or len(logs) > 4:
                        raise ValueError("Недопустимый ответ источника журналов")
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    if len(body) > 3 * 1024 * 1024:
                        raise ValueError("Ответ журналов слишком большой")
                except Exception:
                    self._ответ(
                        503,
                        "Просмотр журналов временно недоступен".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/suppliers/compare":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_сравнения is None:
                    self._ответ(
                        503,
                        "Сравнение поставщиков временно недоступно".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    preview = поставщик_сравнения()
                    if not isinstance(preview, str) or len(preview) > _MAX_SUPPLIER_COMPARISON_CHARS:
                        raise ValueError("Недопустимый предпросмотр")
                    payload = {"текст": _только_текст(preview)}
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(
                        503,
                        "Сравнение поставщиков временно недоступно".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/orders/summary":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query:
                    self._ответ(400, "Параметры сводки заказов не поддерживаются".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_сводки_заказов is None:
                    self._ответ(503, "Сводка заказов временно недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    summary = поставщик_сводки_заказов()
                    if summary is None:
                        payload = {"доступна": False, "источник": "ядро"}
                    else:
                        keys = {"в_работе", "ручная_проверка", "выдача_не_подтверждена"}
                        if (
                            not isinstance(summary, dict)
                            or set(summary) not in (keys, keys | {"всего"})
                            or any(
                                isinstance(value, bool)
                                or not isinstance(value, int)
                                or not 0 <= value <= 9_007_199_254_740_991
                                for value in summary.values()
                            )
                            or ("всего" in summary and summary["всего"] < sum(summary[k] for k in keys))
                        ):
                            raise ValueError("Недопустимый агрегат заказов")
                        payload = {"доступна": True, "источник": "ядро", **summary}
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(503, "Сводка заказов временно недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/funpay/order-review":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                if (set(params) != {"order_id"} or len(params["order_id"]) != 1
                        or not re.fullmatch(r"[A-Z0-9]{4,24}", params["order_id"][0], re.ASCII)):
                    self._ответ(400, "Некорректный номер заказа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    if поставщик_сверки_funpay is None:
                        raise ValueError()
                    result = поставщик_сверки_funpay(params["order_id"][0])
                    if (not isinstance(result, dict) or type(result.get("оплата")) is not bool
                            or not isinstance(result.get("статус"), str) or not 1 <= len(result["статус"]) <= 256
                            or (result["оплата"] and (type(result.get("продаж")) is not int
                                or not 1 <= result["продаж"] <= 10000))):
                        raise ValueError()
                    body = json.dumps({"статус": result["статус"], "оплата": result["оплата"],
                                       "продаж": result["продаж"] if result["оплата"] else None},
                                      ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, "Сверка FunPay недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/playerok/deal-review":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                if (set(params) != {"order_id"} or len(params["order_id"]) != 1
                        or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", params["order_id"][0], re.ASCII)):
                    self._ответ(400, "Некорректный ID сделки".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    if поставщик_сверки_playerok is None:
                        raise ValueError()
                    result = поставщик_сверки_playerok(params["order_id"][0])
                    if (not isinstance(result, dict) or type(result.get("подтверждено")) is not bool
                            or not isinstance(result.get("статус"), str) or not 1 <= len(result["статус"]) <= 256):
                        raise ValueError()
                    body = json.dumps({"статус": result["статус"], "подтверждено": result["подтверждено"]},
                                      ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, "Сверка Playerok недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/orders/digital-review":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(params) != {"platform", "order_id"} or any(len(v) != 1 for v in params.values()):
                        raise ValueError()
                    platform, order_id = params["platform"][0], params["order_id"][0]
                    pattern = {"FunPay": r"[A-Z0-9]{4,24}", "Playerok": r"[A-Za-z0-9._-]{1,128}"}.get(platform)
                    if not pattern or not re.fullmatch(pattern, order_id, re.ASCII):
                        raise ValueError()
                except (TypeError, ValueError):
                    self._ответ(400, "Проверьте площадку и номер заказа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    result = поставщик_цифровой_проверки(platform, order_id) if поставщик_цифровой_проверки else None
                    if result is None:
                        result = {"готово": False, "причина": "Источник цифровой проверки недоступен."}
                    if not isinstance(result, dict) or type(result.get("готово")) is not bool:
                        raise ValueError()
                    if result["готово"]:
                        if (not isinstance(result.get("товар_id"), str) or not 1 <= len(result["товар_id"]) <= 128
                                or type(result.get("количество")) is not int or not 1 <= result["количество"] <= 1000000):
                            raise ValueError()
                        payload = {"готово": True, "товар_id": result["товар_id"], "количество": result["количество"]}
                    else:
                        if not isinstance(result.get("причина"), str) or not 1 <= len(result["причина"]) <= 256:
                            raise ValueError()
                        payload = {"готово": False, "причина": result["причина"]}
                except Exception:
                    self._ответ(503, "Цифровая проверка временно недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return

            if path == "/api/orders/delivery-plan":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(params) != {"platform", "order_id"} or any(len(v) != 1 for v in params.values()):
                        raise ValueError
                    platform, order_id = params["platform"][0], params["order_id"][0]
                    if any(not v.strip() or len(v) > 256 or any(ord(c) < 32 or ord(c) == 127 for c in v)
                           for v in (platform, order_id)):
                        raise ValueError
                except (TypeError, ValueError):
                    self._ответ(400, "Параметры заказа некорректны".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                from services.delivery_plan import ТоварНеАктивен
                try:
                    plan = поставщик_плана_выдачи(platform, order_id) if поставщик_плана_выдачи else None
                    if plan is None:
                        payload = {"доступен": False, "причина": "Локальный план заказа недоступен."}
                    else:
                        methods = {"steam_trade", "key", "digital_material", "instructions", "supplier_api", "manual"}
                        if (not isinstance(plan, dict) or plan.get("способ") not in methods
                                or type(plan.get("требует_оператора")) is not bool
                                or plan["требует_оператора"] != (plan["способ"] == "manual")
                                or any(type(plan.get(k)) is not int or not 1 <= plan[k] <= 1000000000
                                       for k in ("ревизия_снимка", "количество", "единиц_на_товар"))):
                            raise RuntimeError("Некорректный план")
                        payload = {"доступен": True, **{k: plan[k] for k in (
                            "способ", "требует_оператора", "ревизия_снимка", "количество", "единиц_на_товар",
                        )}}
                except ТоварНеАктивен:
                    payload = {"доступен": False, "причина": "Активность товара в каталоге не подтверждена. Проверьте карточку товара."}
                except ValueError:
                    payload = {"доступен": False, "причина": "Условия выдачи не подтверждены. Проверьте оплату, товар и резерв."}
                except Exception:
                    self._ответ(503, "План выдачи временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return

            if path == "/api/orders/history":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_истории_заказа is None:
                    self._ответ(
                        503,
                        "История операций временно недоступна".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(params) != {"platform", "order_id", "limit"} or any(
                        len(values) != 1 for values in params.values()
                    ):
                        raise ValueError("Неоднозначные параметры истории заказа")
                    platform = params["platform"][0]
                    order_id = params["order_id"][0]
                    raw_limit = params["limit"][0]
                    for value in (platform, order_id):
                        if (
                            not value.strip()
                            or len(value) > 256
                            or any(ord(char) < 32 or ord(char) == 127 for char in value)
                        ):
                            raise ValueError("Идентификатор истории заказа не подтверждён")
                    if not raw_limit.isascii() or not raw_limit.isdigit() or len(raw_limit) > 2:
                        raise ValueError("Некорректный лимит истории заказа")
                    limit = int(raw_limit)
                    if not 1 <= limit <= 50:
                        raise ValueError("Лимит истории заказа вне допустимого диапазона")
                except (TypeError, ValueError):
                    self._ответ(
                        400,
                        "Параметры истории заказа заданы некорректно".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    events = поставщик_истории_заказа(platform, order_id, limit)
                    if events is not None and (
                        not isinstance(events, (tuple, list))
                        or len(events) > limit
                        or any(not isinstance(item, ЗаписьИсторииЗаказа) for item in events)
                    ):
                        raise ValueError("Источник вернул неподтверждённую историю заказа")
                    payload = {
                        "доступна": events is not None,
                        "история": [
                            {"дата_время": item.дата_время, "действие": item.действие}
                            for item in (events or ())
                        ],
                    }
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(
                        503,
                        "История операций временно недоступна".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/orders":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_заказов is None:
                    self._ответ(
                        503,
                        "Список заказов временно недоступен".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(params) - {"limit", "platform", "state", "order_id"} or any(
                        len(values) != 1 for values in params.values()
                    ):
                        raise ValueError("Неоднозначные параметры списка заказов")
                    raw_limit = params.get("limit", ["50"])[0]
                    if (
                        not raw_limit.isascii()
                        or not raw_limit.isdigit()
                        or len(raw_limit) > 3
                    ):
                        raise ValueError("Некорректный лимит списка заказов")
                    limit = int(raw_limit)
                    if not 1 <= limit <= _MAX_ORDERS_PER_RESPONSE:
                        raise ValueError("Лимит списка заказов вне допустимого диапазона")
                    platform = params.get("platform", [None])[0]
                    if platform is not None and (
                        not platform.strip()
                        or len(platform) > 256
                        or any(ord(char) < 32 or ord(char) == 127 for char in platform)
                    ):
                        raise ValueError("Фильтр площадки задан некорректно")
                    state = params.get("state", [None])[0]
                    if state is not None and state not in {item.value for item in СостояниеЗаказа}:
                        raise ValueError("Фильтр состояния задан некорректно")
                    order_id = params.get("order_id", [None])[0]
                    if order_id is not None and (
                        not order_id.strip()
                        or len(order_id) > 256
                        or any(ord(char) < 32 or ord(char) == 127 for char in order_id)
                    ):
                        raise ValueError("Фильтр номера заказа задан некорректно")
                except (TypeError, ValueError):
                    self._ответ(
                        400,
                        "Параметры списка заказов заданы некорректно".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    orders = (
                        поставщик_заказов(limit, platform, state, order_id)
                        if order_id is not None else поставщик_заказов(limit, platform, state)
                    )
                    if (
                        not isinstance(orders, (tuple, list))
                        or len(orders) > limit
                        or any(
                            not isinstance(item, ЗаписьСнимкаЗаказа)
                            or (order_id is not None and item.заказ_id != order_id)
                            for item in orders
                        )
                    ):
                        raise ValueError("Источник вернул неподтверждённый список заказов")
                    payload = {
                        "лимит": limit,
                        "заказы": [
                            {
                                "площадка": item.площадка,
                                "заказ_id": item.заказ_id,
                                "товар_id": item.товар_id,
                                "количество": item.количество,
                                "состояние": item.состояние,
                                "ревизия": item.ревизия,
                                "источник": item.источник,
                                "состояние_площадки": item.состояние_площадки,
                                "состояние_выдачи": item.состояние_выдачи,
                                "обновлено": item.обновлено,
                                "причина": item.причина,
                                "проверка_получателя": item.проверка_получателя,
                            }
                            for item in orders
                        ],
                    }
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(
                        503,
                        "Список заказов временно недоступен".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path in {"/api/catalog", "/api/catalog/bindings", "/api/catalog/summary"}:
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_каталога is None:
                    self._ответ(
                        503,
                        "Каталог товаров временно недоступен".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    allowed_params = {
                        "/api/catalog": {"limit", "offset", "q", "activity"},
                        "/api/catalog/bindings": {"limit", "platform", "offset", "q"},
                        "/api/catalog/summary": set(),
                    }[path]
                    if set(params) - allowed_params or any(len(values) != 1 for values in params.values()):
                        raise ValueError("Неоднозначные параметры каталога")
                    activity = params.get("activity", ["all"])[0]
                    states = {"active": True, "inactive": False, "unknown": None}
                    if activity != "all" and activity not in states:
                        raise ValueError("Неизвестный статус товара")
                    listing_platform = params.get("platform", [None])[0]
                    if listing_platform not in {None, "FunPay", "Playerok"}:
                        raise ValueError("Некорректная площадка привязки")
                    raw_query = params.get("q", [""])[0]
                    if len(raw_query) > 256 or any(ord(char) < 32 or ord(char) == 127 for char in raw_query):
                        raise ValueError("Некорректный поиск привязки")
                    listing_query = raw_query.strip().casefold()
                    raw_offset = params.get("offset", ["0"])[0]
                    if not raw_offset.isascii() or not raw_offset.isdigit() or len(raw_offset) > 6:
                        raise ValueError("Некорректное смещение списка привязок")
                    offset = int(raw_offset)
                    raw_limit = params.get("limit", ["50"])[0]
                    if not raw_limit.isascii() or not raw_limit.isdigit() or len(raw_limit) > 3:
                        raise ValueError("Некорректный лимит каталога")
                    limit = int(raw_limit)
                    if not 1 <= limit <= 100:
                        raise ValueError("Лимит каталога вне допустимого диапазона")
                except (TypeError, ValueError):
                    self._ответ(
                        400,
                        "Параметры каталога заданы некорректно".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    products = поставщик_каталога()
                    if products is None or not isinstance(products, (tuple, list)):
                        raise ValueError("Источник вернул неподтверждённый каталог")
                    products = tuple(products)
                    if any(not isinstance(item, Product) for item in products):
                        raise ValueError("Источник вернул неподтверждённый товар")
                    if len({item.product_id for item in products}) != len(products):
                        raise ValueError("Повторяющийся ID товара")
                    if path == "/api/catalog/summary":
                        body = json.dumps(catalog_activity(products), ensure_ascii=False).encode("utf-8")
                        self._ответ(200, body, "application/json; charset=utf-8")
                        return
                    ordered = sorted(products, key=lambda item: item.product_id)
                    if path == "/api/catalog/bindings":
                        bindings = []
                        for product in ordered:
                            for platform, listing_id, sets in (
                                ("FunPay", product.funpay_lot_id, product.funpay_sets_per_item),
                                ("Playerok", product.playerok_item_id, product.playerok_sets_per_item),
                            ):
                                if listing_id is None or (listing_platform is not None and platform != listing_platform):
                                    continue
                                if listing_query and not any(
                                    listing_query in value.casefold()
                                    for value in (listing_id, product.product_id, product.name)
                                ):
                                    continue
                                bindings.append({
                                    "площадка": platform, "лот_id": listing_id,
                                    "товар_id": product.product_id, "название": product.name,
                                    "комплектов": sets,
                                    "единиц": (product.funpay_units_per_item if platform == "FunPay"
                                               else product.playerok_units_per_item),
                                })
                        payload = {
                            "привязки": bindings[offset:offset + limit],
                            "обрезано": len(bindings) > offset + limit,
                            "всего": len(bindings),
                        }
                        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                        self._ответ(200, body, "application/json; charset=utf-8")
                        return
                    if activity != "all":
                        ordered = [item for item in ordered if item.catalog_active is states[activity]]
                    if listing_query:
                        ordered = [
                            item for item in ordered
                            if listing_query in " ".join((item.product_id, item.category, item.name)).casefold()
                        ]
                    rows = []
                    for product in ordered[offset:offset + limit]:
                        fields = (
                            (product.product_id, "ID товара", 256),
                            (product.category, "Категория", 128),
                            (product.name, "Название", 256),
                            (product.currency, "Валюта", 16),
                            (product.delivery_method, "Способ выдачи", 128),
                        )
                        safe_fields = []
                        for value, label, max_length in fields:
                            if (
                                not isinstance(value, str)
                                or not value.strip()
                                or len(value) > max_length
                                or any(ord(char) < 32 or ord(char) == 127 for char in value)
                            ):
                                raise ValueError(f"Поле каталога не подтверждено: {label}")
                            safe_fields.append(value.strip())
                        sale_price = product.sale_price
                        if (
                            not isinstance(sale_price, Decimal)
                            or not sale_price.is_finite()
                            or sale_price < 0
                            or len(str(sale_price)) > 64
                        ):
                            raise ValueError("Цена продажи каталога не подтверждена")
                        quantity = product.quantity
                        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0:
                            raise ValueError("Количество каталога не подтверждено")
                        rows.append({
                            "товар_id": safe_fields[0],
                            "категория": safe_fields[1],
                            "название": safe_fields[2],
                            "валюта": safe_fields[3],
                            "способ_выдачи": safe_fields[4],
                            "цена_продажи": format(sale_price, "f"),
                            "количество_каталога": quantity,
                        })
                        if "activity" in params:
                            rows[-1]["активен"] = product.catalog_active
                    payload = {
                        "лимит": limit,
                        "обрезано": len(ordered) > offset + limit,
                        "товары": rows,
                    }
                    if {"q", "activity", "offset"} & params.keys():
                        payload["всего"] = len(ordered)
                        payload["активность"] = catalog_activity(products)
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(
                        503,
                        "Каталог товаров временно недоступен".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/inventory":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_остатков_склада is None:
                    self._ответ(
                        503,
                        "Остатки склада временно недоступны".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(params) - {"limit"} or any(len(values) != 1 for values in params.values()):
                        raise ValueError("Неоднозначные параметры списка склада")
                    raw_limit = params.get("limit", ["100"])[0]
                    if not raw_limit.isascii() or not raw_limit.isdigit() or len(raw_limit) > 3:
                        raise ValueError("Некорректный лимит списка склада")
                    limit = int(raw_limit)
                    if not 1 <= limit <= _MAX_INVENTORY_PRODUCTS_PER_RESPONSE:
                        raise ValueError("Лимит списка склада вне допустимого диапазона")
                except (TypeError, ValueError):
                    self._ответ(
                        400,
                        "Параметры списка склада заданы некорректно".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    inventory = поставщик_остатков_склада(limit)
                    if (
                        not isinstance(inventory, (tuple, list))
                        or len(inventory) > limit
                        or any(not isinstance(item, ОстаткиТовараЯдра) for item in inventory)
                    ):
                        raise ValueError("Источник вернул неподтверждённые складские остатки")
                    rows = [{
                        "товар_id": item.товар_id,
                        "доступно": item.доступно,
                        "зарезервировано": item.зарезервировано,
                        "использовано": item.использовано,
                        "ручная_проверка": item.ручная_проверка,
                    } for item in inventory]
                    payload = {
                        "лимит": limit,
                        "предел_достигнут": len(inventory) == limit,
                        "остатки": rows,
                    }
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(
                        503,
                        "Остатки склада временно недоступны".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/inventory/history":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_истории_склада is None:
                    self._ответ(
                        503,
                        "История склада временно недоступна".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(params) - {"limit"} or any(len(values) != 1 for values in params.values()):
                        raise ValueError("Неоднозначные параметры истории склада")
                    raw_limit = params.get("limit", ["50"])[0]
                    if not raw_limit.isascii() or not raw_limit.isdigit() or len(raw_limit) > 3:
                        raise ValueError("Некорректный лимит истории склада")
                    limit = int(raw_limit)
                    if not 1 <= limit <= 100:
                        raise ValueError("Лимит истории склада вне допустимого диапазона")
                except (TypeError, ValueError):
                    self._ответ(
                        400,
                        "Параметры истории склада заданы некорректно".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    events = поставщик_истории_склада(limit)
                    if (
                        not isinstance(events, (tuple, list))
                        or len(events) > limit
                        or any(not isinstance(item, ЗаписьИсторииСклада) for item in events)
                    ):
                        raise ValueError("Источник вернул неподтверждённую историю склада")
                    payload = {
                        "лимит": limit,
                        "операции": [{
                            "дата_время": item.дата_время,
                            "действие": item.действие,
                            "товар_id": item.товар_id,
                            "количество": item.количество,
                        } for item in events],
                    }
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(
                        503,
                        "История склада временно недоступна".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/finance/turnover":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                if set(params) != {"period"} or len(params["period"]) != 1 or params["period"][0] not in {"7d", "30d", "90d"}:
                    self._ответ(400, "Выберите период 7, 30 или 90 дней".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    inputs = поставщик_данных_оборачиваемости() if поставщик_данных_оборачиваемости else None
                    records, valuations = inputs if inputs is not None else ((), None)
                    result = build_inventory_turnover(records, valuations, params["period"][0])
                except Exception:
                    self._ответ(503, "Данные оборачиваемости требуют проверки".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/finance":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_финансовых_записей is None:
                    self._ответ(
                        503,
                        "Финансовый отчёт временно недоступен".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(params) - {"period"} or any(len(values) != 1 for values in params.values()):
                        raise ValueError("Параметры финансового отчёта заданы некорректно")
                    period = params.get("period", ["all"])[0]
                    if period not in {"all", "7d", "30d", "90d"}:
                        raise ValueError("Период финансового отчёта не поддерживается")
                except ValueError:
                    self._ответ(
                        400,
                        "Параметры финансового отчёта заданы некорректно".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    records = поставщик_финансовых_записей()
                    if records is None:
                        raise ValueError("Источник финансовых записей не подтверждён")
                    payload = build_financial_dashboard_period_snapshot(records, period)
                    if поставщик_расходов_магазина is not None:
                        try:
                            expenses = поставщик_расходов_магазина()
                        except Exception:
                            expenses = {}
                        payload = attach_store_expenses(payload, expenses, period)
                    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(
                        503,
                        "Финансовый отчёт временно недоступен".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/market":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_рынка is None:
                    self._ответ(
                        503,
                        "Сохранённые снимки рынка временно недоступны".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    if set(params) - {"limit"} or any(len(values) != 1 for values in params.values()):
                        raise ValueError("Неоднозначные параметры рыночной сводки")
                    raw_limit = params.get("limit", ["50"])[0]
                    if not raw_limit.isascii() or not raw_limit.isdigit() or len(raw_limit) > 3:
                        raise ValueError("Некорректный лимит рыночной сводки")
                    limit = int(raw_limit)
                    if not 1 <= limit <= _MAX_MARKET_PRODUCTS_PER_RESPONSE:
                        raise ValueError("Лимит рыночной сводки вне допустимого диапазона")
                except (TypeError, ValueError):
                    self._ответ(
                        400,
                        "Параметры рыночной сводки заданы некорректно".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    payload = поставщик_рынка(limit)
                    if (
                        not isinstance(payload, dict)
                        or set(payload) != {"лимит", "обрезано", "товары"}
                        or isinstance(payload["лимит"], bool)
                        or not isinstance(payload["лимит"], int)
                        or payload["лимит"] != limit
                        or not isinstance(payload["обрезано"], bool)
                        or not isinstance(payload["товары"], (tuple, list))
                        or len(payload["товары"]) > limit
                    ):
                        raise ValueError("Источник вернул неподтверждённую сводку рынка")
                    rows = []
                    for row in payload["товары"]:
                        if not isinstance(row, dict) or set(row) != _MARKET_ROW_FIELDS:
                            raise ValueError("Источник вернул неподтверждённые поля рынка")
                        text_limits = {
                            "товар_id": 128, "название": 200, "валюта_продажи": 12,
                            "статус": 48, "позиция_цены": 128, "направление": 64,
                        }
                        safe_row = {}
                        for field, max_length in text_limits.items():
                            value = row[field]
                            if (
                                not isinstance(value, str) or not value.strip()
                                or len(value) > max_length
                                or any(ord(char) < 32 or ord(char) == 127 for char in value)
                            ):
                                raise ValueError("Текстовое поле рыночной сводки не подтверждено")
                            safe_row[field] = value.strip()
                        if safe_row["статус"] not in {
                            "нет_сохранённого_снимка", "есть_снимок", "нужна_проверка_истории",
                        }:
                            raise ValueError("Статус рыночной сводки не подтверждён")
                        for field in ("цена_продажи", "минимальная_цена"):
                            value = row[field]
                            if value is not None:
                                if not isinstance(value, str) or len(value) > 64:
                                    raise ValueError("Цена рыночной сводки не подтверждена")
                                amount = Decimal(value)
                                if not amount.is_finite() or amount < 0:
                                    raise ValueError("Цена рыночной сводки не подтверждена")
                            safe_row[field] = value
                        for field in ("валюта_рынка", "снимок_utc"):
                            value = row[field]
                            if value is not None and (
                                not isinstance(value, str) or not value.strip() or len(value) > 32
                                or any(ord(char) < 32 or ord(char) == 127 for char in value)
                            ):
                                raise ValueError("Дополнительное поле рыночной сводки не подтверждено")
                            safe_row[field] = value
                        if safe_row["снимок_utc"] is not None:
                            try:
                                datetime.strptime(safe_row["снимок_utc"], "%Y-%m-%dT%H:%M:%SZ")
                            except ValueError as exc:
                                raise ValueError("Время рыночного снимка не подтверждено") from exc
                        for field in ("предложений", "доступно"):
                            value = row[field]
                            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 1_000_000_000:
                                raise ValueError("Количество рыночной сводки не подтверждено")
                            safe_row[field] = value
                        rows.append(safe_row)
                    safe_payload = {"лимит": limit, "обрезано": payload["обрезано"], "товары": rows}
                    body = json.dumps(safe_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    if len(body) > 256 * 1024:
                        raise ValueError("Слишком большой ответ рыночной сводки")
                except Exception:
                    self._ответ(
                        503,
                        "Сохранённые снимки рынка временно недоступны".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/pricing-preview":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if поставщик_предпросмотра_цен is None:
                    self._ответ(
                        503,
                        "Предпросмотр цены временно недоступен".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
                    allowed = {"mode", "margin", "sale_fee", "supplier_fee", "max_change", "limit"}
                    if set(params) - allowed or any(len(values) != 1 for values in params.values()):
                        raise ValueError("Неоднозначные параметры сценария")
                    if not {"mode", "margin", "sale_fee", "supplier_fee", "max_change"} <= set(params):
                        raise ValueError("Не заданы все параметры сценария")
                    mode = params["mode"][0]
                    if mode not in {"safe", "competitive"}:
                        raise ValueError("Режим предпросмотра не поддерживается")
                    raw_limit = params.get("limit", ["50"])[0]
                    if not raw_limit.isascii() or not raw_limit.isdigit() or len(raw_limit) > 3:
                        raise ValueError("Некорректный лимит сценария")
                    limit = int(raw_limit)
                    if not 1 <= limit <= _MAX_MARKET_PRODUCTS_PER_RESPONSE:
                        raise ValueError("Лимит сценария вне диапазона")

                    scenario = {}
                    for field in ("margin", "sale_fee", "supplier_fee", "max_change"):
                        raw_value = params[field][0]
                        if not _допустимое_десятичное_значение(raw_value):
                            raise ValueError("Параметр сценария не является допустимым числом")
                        value = Decimal(raw_value)
                        if not is_within_monetary_range(value) or value < 0:
                            raise ValueError("Параметр сценария вне допустимого диапазона")
                        if field in {"margin", "sale_fee"} and value >= 1:
                            raise ValueError("Доля сценария должна быть меньше 1")
                        if field == "max_change" and value > 100:
                            raise ValueError("Предел изменения не может превышать 100 процентов")
                        scenario[field] = value
                    if scenario["margin"] + scenario["sale_fee"] >= 1:
                        raise ValueError("Маржа вместе с комиссией должна быть меньше 1")
                except (InvalidOperation, TypeError, ValueError):
                    self._ответ(
                        400,
                        "Параметры ценового сценария заданы некорректно".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                try:
                    payload = поставщик_предпросмотра_цен(
                        limit, mode, scenario["margin"], scenario["sale_fee"],
                        scenario["supplier_fee"], scenario["max_change"],
                    )
                    expected_top = {
                        "лимит", "обрезано", "режим", "целевая_маржа", "комиссия_продажи",
                        "комиссия_поставщика", "лимит_изменения_процентов", "товары",
                    }
                    if (
                        not isinstance(payload, dict) or set(payload) != expected_top
                        or isinstance(payload["лимит"], bool) or not isinstance(payload["лимит"], int)
                        or payload["лимит"] != limit
                        or not isinstance(payload["обрезано"], bool)
                        or payload["режим"] != mode
                        or not isinstance(payload["товары"], (tuple, list))
                        or len(payload["товары"]) > limit
                    ):
                        raise ValueError("Источник вернул неподтверждённый ценовой сценарий")
                    for field, query_field in (
                        ("целевая_маржа", "margin"),
                        ("комиссия_продажи", "sale_fee"),
                        ("комиссия_поставщика", "supplier_fee"),
                    ):
                        raw_value = payload[field]
                        if not isinstance(raw_value, str) or len(raw_value) > 64:
                            raise ValueError("Параметры ответа не подтверждены")
                        if Decimal(raw_value) != scenario[query_field]:
                            raise ValueError("Параметры ответа расходятся с запросом")
                    raw_change_limit = payload["лимит_изменения_процентов"]
                    if (
                        not isinstance(raw_change_limit, str) or len(raw_change_limit) > 64
                        or Decimal(raw_change_limit) != scenario["max_change"]
                    ):
                        raise ValueError("Предел изменения в ответе не подтверждён")

                    rows = []
                    text_limits = {"товар_id": 128, "название": 200, "валюта": 12, "статус": 24, "причина": 128}
                    amount_fields = {
                        "цена_сейчас": False, "себестоимость_сценария": False,
                        "минимальная_цена": False, "минимум_рынка": False,
                        "предложенная_цена": False, "прибыль_после_комиссии": True,
                        "изменение_процентов": True,
                    }
                    for row in payload["товары"]:
                        if not isinstance(row, dict) or set(row) != _PRICING_ROW_FIELDS:
                            raise ValueError("Источник вернул неподтверждённые поля ценового сценария")
                        safe_row = {}
                        for field, max_length in text_limits.items():
                            value = row[field]
                            if (
                                not isinstance(value, str) or not value.strip() or len(value) > max_length
                                or any(ord(char) < 32 or ord(char) == 127 for char in value)
                            ):
                                raise ValueError("Текст ценового сценария не подтверждён")
                            safe_row[field] = value.strip()
                        if safe_row["статус"] not in {"dry_run", "остановить"}:
                            raise ValueError("Статус сценария не подтверждён")
                        for field, allow_negative in amount_fields.items():
                            value = row[field]
                            if value is not None:
                                if not isinstance(value, str) or len(value) > 64:
                                    raise ValueError("Денежное значение сценария не подтверждено")
                                amount = Decimal(value)
                                if not amount.is_finite() or (not allow_negative and amount < 0):
                                    raise ValueError("Денежное значение сценария не подтверждено")
                            safe_row[field] = value
                        for field in ("валюта_рынка", "снимок_utc"):
                            value = row[field]
                            if value is not None and (
                                not isinstance(value, str) or not value.strip() or len(value) > 32
                                or any(ord(char) < 32 or ord(char) == 127 for char in value)
                            ):
                                raise ValueError("Снимок сценария не подтверждён")
                            safe_row[field] = value
                        if safe_row["снимок_utc"] is not None:
                            datetime.strptime(safe_row["снимок_utc"], "%Y-%m-%dT%H:%M:%SZ")
                        if safe_row["статус"] == "dry_run" and safe_row["предложенная_цена"] is None:
                            raise ValueError("Цена пробного сценария отсутствует")
                        rows.append(safe_row)
                    safe_payload = {
                        "лимит": limit, "обрезано": payload["обрезано"], "режим": mode,
                        "целевая_маржа": payload["целевая_маржа"],
                        "комиссия_продажи": payload["комиссия_продажи"],
                        "комиссия_поставщика": payload["комиссия_поставщика"],
                        "лимит_изменения_процентов": raw_change_limit,
                        "товары": rows,
                    }
                    body = json.dumps(safe_payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    if len(body) > 256 * 1024:
                        raise ValueError("Слишком большой ответ сценария")
                except Exception:
                    self._ответ(
                        503,
                        "Предпросмотр цены временно недоступен".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/settings":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query:
                    self._ответ(400, "Параметры настроек не поддерживаются".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                payload = {
                    "режим": режим_панели,
                    "источник": (
                        "синтетические данные"
                        if режим_панели == "demo"
                        else "явно указанный локальный каталог"
                    ),
                    "только_чтение": True,
                    "внешние_подключения": False,
                    "автовыдача": False,
                    "изменение_цен_и_лотов": False,
                }
                body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path != "/api/status":
                self._ответ(404, b"Not found", "text/plain; charset=utf-8")
                return
            if not self._авторизован():
                self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                return
            try:
                snapshot = поставщик_снимка()
                if not isinstance(snapshot, СнимокСостояния):
                    raise TypeError("Источник вернул неверный тип состояния")
                plugin_catalog = None
                if поставщик_манифестов is not None:
                    try:
                        plugin_catalog = build_plugin_catalog(поставщик_манифестов())
                    except Exception:
                        plugin_catalog = {
                            "доступность": "неизвестна",
                            "манифесты": [],
                            "скрыто": 0,
                        }
                installed_plugins = {"доступность": "не настроена", "модули": [], "скрыто": 0}
                if поставщик_установленных_модулей is not None:
                    try:
                        installed_plugins = build_installed_plugin_catalog(
                            поставщик_установленных_модулей()
                        )
                    except Exception:
                        installed_plugins = {
                            "доступность": "неизвестна", "модули": [], "скрыто": 0,
                        }
                playerok_notifications = None
                if поставщик_уведомлений_playerok is not None:
                    try:
                        playerok_notifications = _сводка_уведомлений_playerok(
                            поставщик_уведомлений_playerok()
                        )
                    except Exception:
                        playerok_notifications = None
                payload = {
                    "состояние": snapshot.состояние.value,
                    "очередь": snapshot.очередь,
                    "ошибки": snapshot.ошибки,
                    "доступные_сеты": snapshot.доступные_сеты,
                    "записи_заказов_funpay": snapshot.записи_заказов_funpay,
                    "сводка_склада_ядра": (
                        None
                        if snapshot.сводка_склада_ядра is None
                        else {
                            "доступно": snapshot.сводка_склада_ядра.доступно,
                            "зарезервировано": snapshot.сводка_склада_ядра.зарезервировано,
                            "использовано": snapshot.сводка_склада_ядра.использовано,
                            "ручная_проверка": snapshot.сводка_склада_ядра.ручная_проверка,
                        }
                    ),
                    "сводка_очереди": (
                        None
                        if snapshot.сводка_очереди is None
                        else {
                            "готово": snapshot.сводка_очереди.готово,
                            "отложено": snapshot.сводка_очереди.отложено,
                            "обрабатывается": snapshot.сводка_очереди.обрабатывается,
                            "ручная_проверка": snapshot.сводка_очереди.ручная_проверка,
                            "завершено": snapshot.сводка_очереди.завершено,
                        }
                    ),
                    "уведомления_playerok": playerok_notifications,
                    "обновлено": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "модули": plugin_catalog,
                    "установленные_модули": installed_plugins,
                    "компоненты": [
                        {
                            "имя": item.имя,
                            "состояние": item.состояние.value,
                            "задержка_мс": item.задержка_мс,
                            "подробности": item.подробности,
                        }
                        for item in snapshot.компоненты
                    ],
                }
            except Exception:
                # Не раскрываем детали исключений, пути и конфигурацию источника.
                self._ответ(
                    503,
                    "Состояние временно недоступно".encode("utf-8"),
                    "text/plain; charset=utf-8",
                )
                return
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self._ответ(200, body, "application/json; charset=utf-8")

        def _предпросмотр_перемещения_steam(self) -> None:
            mime = "text/plain; charset=utf-8"
            local = режим_панели == "local_read_only"
            preview = поставщик_предпросмотра_перемещения_steam
            if (not local and режим_панели != "demo") or not preview or not поставщик_аккаунтов_steam:
                self._ответ(503, "Предпросмотр недоступен".encode(), mime)
                return
            try:
                lengths = self.headers.get_all("Content-Length", [])
                if (self.headers.get_content_type() != "application/json" or len(lengths) != 1
                        or not re.fullmatch(r"[0-9]{1,4}", lengths[0]) or not 1 <= int(lengths[0]) <= 2048):
                    raise ValueError()
                data = json.loads(self.rfile.read(int(lengths[0])).decode(), object_pairs_hook=_json_unique_object)
                fields = {"профиль", "получатель"}
                if local:
                    fields.add("версия_получателя")
                if not isinstance(data, dict) or set(data) != fields:
                    raise ValueError()
                source, target = data["профиль"], data["получатель"]
                if (source == target or any(not isinstance(n, str) or not n or n.strip() != n or len(n) > 80
                        or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in n) for n in (source, target))):
                    raise ValueError()
            except (TypeError, ValueError, RecursionError):
                self._ответ(400, "Выберите два разных профиля".encode(), mime)
                return

            def read_pair():
                # Обе привязки должны относиться к одной версии файла профилей.
                profiles = _снимок_профилей_steam(поставщик_аккаунтов_steam(), режим_панели)["аккаунты"]
                pair = {p["имя"]: {"display_name": p["отображаемое_имя"], "asf_bot": p["asf_bot"],
                                  "steam_id": p["steam_id"]} for p in profiles}
                if len(pair) != len(profiles):
                    raise ValueError()
                first, second = pair[source], pair[target]
                if local and (self.headers.get_all("If-Match") != [f'"{_версия_привязки_steam(source, first)}"']
                              or data["версия_получателя"] != _версия_привязки_steam(target, second)):
                    raise ValueError()
                return first, second

            try:
                first, second = read_pair()
            except Exception:
                self._ответ(412, "Загрузите профили заново".encode(), mime)
                return
            failure = None
            try:
                if first["steam_id"] == second["steam_id"] or first["asf_bot"].casefold() == second["asf_bot"].casefold():
                    raise НеподтверждённаяПривязкаSteam()
                result = _итог_предпросмотра_steam(preview(source, first, second))
            except НеподтверждённаяПривязкаSteam:
                failure = (409, "Не удалось подтвердить оба аккаунта")
            except Exception:
                failure = (503, "Нет подтверждённых данных для предпросмотра")
            try:
                if local and read_pair() != (first, second):
                    raise ValueError()
            except Exception:
                self._ответ(412, "Загрузите профили заново".encode(), mime)
                return
            if failure:
                self._ответ(failure[0], failure[1].encode(), mime)
                return
            payload = {**data, "режим": режим_панели, "итог": result}
            if local:
                payload["версия_привязки"] = _версия_привязки_steam(source, first)
            self._ответ(200, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _прочитать_данные_профиля_steam(self, *, история: bool) -> None:
            mime = "text/plain; charset=utf-8"
            source = поставщик_истории_профиля_steam if история else поставщик_сверки_инвентаря_steam
            if source is None and not (история and поставщик_журнала_funpay_steam is not None):
                self._ответ(503, ("История недоступна" if история else "Сверка недоступна").encode(), mime)
                return
            try:
                lengths = self.headers.get_all("Content-Length", [])
                if (self.headers.get_content_type() != "application/json" or len(lengths) != 1
                        or not re.fullmatch(r"[0-9]{1,4}", lengths[0]) or not 1 <= int(lengths[0]) <= 1024):
                    raise ValueError()
                data = json.loads(self.rfile.read(int(lengths[0])).decode(), object_pairs_hook=_json_unique_object)
                name = data.get("профиль") if isinstance(data, dict) else None
                allowed = {"профиль", "только_проверка", "курсор", "попытки", "журнал_funpay"} if история else {"профиль"}
                if (not isinstance(name, str) or not set(data) <= allowed or not name.strip()
                        or len(name) > 80 or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in name)):
                    raise ValueError()
                review = data.get("только_проверка", False)
                attempts = data.get("попытки", False)
                legacy = data.get("журнал_funpay", False)
                if type(legacy) is not bool or (legacy and attempts):
                    raise ValueError()
                cursor = data.get("курсор")
                if type(review) is not bool or type(attempts) is not bool or ("курсор" in data and (
                        not isinstance(cursor, str) or not re.fullmatch(r"[a-f0-9]{32}", cursor))):
                    raise ValueError()
            except (TypeError, ValueError, RecursionError):
                self._ответ(400, "Некорректный запрос профиля".encode(), mime)
                return
            local = режим_панели != "demo"
            params = self._параметры_профиля(name, required=local)
            if params is None:
                return
            failure = None
            binding = params.get("binding")
            try:
                if история:
                    # Смещение в JSON применимо только к тому же снимку, включая результат сверки с ядром.
                    digest = None
                    if legacy:
                        if поставщик_журнала_funpay_steam is None:
                            raise ValueError("Журнал FunPay недоступен")
                        snapshot = поставщик_журнала_funpay_steam(name, binding)
                        digest = hashlib.sha256(repr(snapshot).encode()).digest()
                    scope = (name, self.headers.get("If-Match"), review, attempts, digest)
                    before = None
                    if cursor is not None:
                        with history_lock:
                            saved = history_cursors.get(cursor)
                        if saved is None or saved[0] != scope:
                            self._ответ(409, "Страница устарела. Загрузите операции заново.".encode(), mime)
                            return
                        before = saved[1]
                    if legacy:
                        offset = before or 0
                        result = _страница_журнала_funpay(snapshot, review, offset)
                        if result["сокращено"]:
                            if cursor is None:
                                result["начало"] = remember_history_position(scope, 0)
                            result["курсор"] = remember_history_position(scope, offset + 50)
                    else:
                        events = source(name, binding, 51, before, review, attempts)
                        result = _итог_истории_профиля_steam(events, attempts=attempts)
                    if not legacy and result["сокращено"]:
                        position = events[49].позиция
                        if position is None or (before is not None and position >= before):
                            raise ValueError("Некорректная позиция истории")
                        if cursor is None:
                            # При возврате «Новее» не сдвигаем первую страницу из-за новых записей.
                            first = events[0].позиция
                            if first is None or first <= position:
                                raise ValueError("Некорректное начало истории")
                            upper = first + 1 if first < 2**63 - 1 else None
                            result["начало"] = remember_history_position(scope, upper)
                        result["курсор"] = remember_history_position(scope, position)
                else:
                    result = _итог_сверки_steam(source(name, binding))
            except НеподтверждённаяПривязкаSteam:
                failure = (409, "Не удалось подтвердить владельца")
            except Exception:
                failure = (503, "История недоступна" if история else "Нет подтверждённых данных для сверки")
            # Смена привязки сбрасывает старый профиль даже при таймауте ASF.
            if local and self._параметры_профиля(name, required=True) is None:
                return
            if failure:
                self._ответ(failure[0], failure[1].encode(), mime)
                return
            payload = {"профиль": name, "режим": режим_панели, "итог": result}
            if local:
                payload["версия_привязки"] = _версия_привязки_steam(name, binding)
            self._ответ(200, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _пробный_импорт_steam(self, raw: bytes) -> None:
            plain = "text/plain; charset=utf-8"
            try:
                request = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_unique_object)
                if not isinstance(request, dict):
                    raise ValueError
                action, revision = request.get("действие"), request.get("версия")
                fields = {
                    "сравнить": {"действие"},
                    "добавить": {"действие", "версия"},
                    "отменить": {"действие", "версия"},
                    "изменить_метки": {"действие", "версия", "профиль", "группа", "роль"},
                    "сбросить_метки": {"действие", "версия", "профиль"},
                }
                if not isinstance(action, str) or set(request) != fields.get(action):
                    raise ValueError
                if action != "сравнить" and (not isinstance(revision, str) or not re.fullmatch("[a-f0-9]{32}", revision)):
                    raise ValueError
                result = пробный_импорт_steam(request)
            except (ValueError, RecursionError):
                self._ответ(400, "Недопустимый запрос пробного импорта".encode(), plain)
                return
            except Exception:
                self._ответ(503, "Не удалось проверить пробный импорт".encode(), plain)
                return
            if result is None:
                self._ответ(409, "Профили изменились. Сравните заново".encode(), plain)
                return
            self._ответ(200, json.dumps(result, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _черновики_steam(self) -> None:
            plain = "text/plain; charset=utf-8"
            if режим_панели != "local_read_only" or хранилище_черновиков_steam is None:
                self._ответ(404, "Черновики недоступны".encode(), plain)
                return
            length = self.headers.get("Content-Length", "")
            if (
                any(len(self.headers.get_all(k, [])) != 1 for k in ("Host", "Authorization", "Content-Length", "Content-Type"))
                or ("Origin" in self.headers and self.headers.get_all("Origin") != ["http://" + self.headers["Host"]])
                or "Transfer-Encoding" in self.headers or "Content-Encoding" in self.headers
                or self.headers.get_content_type() != "application/json"
                or not length.isascii() or not length.isdigit() or len(length) > 6
                or not 1 <= int(length) <= 140_000
            ):
                self._ответ(400, "Недопустимый запрос черновиков".encode(), plain)
                return
            try:
                raw = self.rfile.read(int(length))
                if len(raw) != int(length):
                    raise ValueError
                data = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_unique_object)
                if not isinstance(data, dict):
                    raise ValueError
                action = data.get("действие")
                if action == "snapshot" and set(data) == {"действие"}:
                    result = хранилище_черновиков_steam.snapshot()
                elif action == "import" and set(data) == {"действие", "файл", "выбраны", "версия"}:
                    if not isinstance(data["файл"], str) or not isinstance(data["выбраны"], list) or not isinstance(data["версия"], str):
                        raise ValueError
                    source = data["файл"].encode("utf-8")
                    if len(source) > импорт_steam.МАКСИМУМ_БАЙТ:
                        raise ValueError
                    try:
                        existing = поставщик_исходных_профилей_steam()
                    except Exception:
                        self._ответ(503, "Действующие профили недоступны для проверки".encode(), plain)
                        return
                    result = хранилище_черновиков_steam.import_selected(source, data["выбраны"], data["версия"], existing)
                elif action == "remove" and set(data) == {"действие", "имена", "версия"}:
                    if not isinstance(data["имена"], list) or not isinstance(data["версия"], str):
                        raise ValueError
                    result = хранилище_черновиков_steam.remove(data["имена"], data["версия"])
                elif action == "labels" and set(data) == {"действие", "имя", "группа", "роль", "версия"}:
                    if not all(isinstance(data[k], str) for k in ("имя", "группа", "роль", "версия")):
                        raise ValueError
                    result = хранилище_черновиков_steam.set_labels(data["имя"], data["группа"], data["роль"], data["версия"])
                else:
                    raise ValueError
            except DraftConflict:
                self._ответ(409, "Черновики или профили изменились. Повторите проверку".encode(), plain)
                return
            except (DraftStorageError, OSError):
                self._ответ(503, "Хранилище черновиков недоступно".encode(), plain)
                return
            except (DraftInputError, ValueError, TypeError, RecursionError):
                self._ответ(400, "Недопустимые данные черновиков".encode(), plain)
                return
            except Exception:
                self._ответ(503, "Не удалось обработать черновики".encode(), plain)
                return
            self._ответ(200, json.dumps(result, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _импорт_steam(self, *, пробный: bool) -> None:
            plain = "text/plain; charset=utf-8"
            if пробный and (режим_панели != "demo" or пробный_импорт_steam is None):
                self._ответ(404, "Пробный импорт недоступен".encode(), plain)
                return
            if режим_панели not in {"demo", "local_read_only"} or поставщик_исходных_профилей_steam is None:
                self._ответ(503, "Сравнение профилей недоступно".encode(), plain)
                return
            length = self.headers.get("Content-Length", "")
            origin = self.headers.get("Origin")
            if (
                any(len(self.headers.get_all(k, [])) != 1 for k in ("Host", "Authorization", "Content-Length", "Content-Type"))
                or (origin is not None and self.headers.get_all("Origin") != ["http://" + self.headers["Host"]])
                or "Transfer-Encoding" in self.headers or "Content-Encoding" in self.headers
                or self.headers.get_content_type() != "application/json"
                or not re.fullmatch(r"[0-9]{1,5}", length)
                or not 1 <= int(length) <= 99_999
            ):
                self._ответ(400, "Недопустимый запрос".encode(), plain)
                return
            if int(length) > (2048 if пробный else импорт_steam.МАКСИМУМ_БАЙТ):
                # Считываем только ограниченное объявленное тело, чтобы Windows не сбросила
                # соединение до получения клиентом ответа об отклонении.
                previous_timeout = self.connection.gettimeout()
                try:
                    self.connection.settimeout(2)
                    self.rfile.read(int(length))
                except OSError:
                    pass
                finally:
                    self.connection.settimeout(previous_timeout)
                self._ответ(400, "Недопустимый размер запроса".encode(), plain)
                return
            try:
                raw = self.rfile.read(int(length))
                if len(raw) != int(length):
                    raise импорт_steam.ОшибкаИмпорта()
                if пробный:
                    self._пробный_импорт_steam(raw)
                    return
                profiles = поставщик_исходных_профилей_steam()
                rows = импорт_steam.предпросмотр_импорта_steam(raw, profiles, демо=режим_панели == "demo")
            except импорт_steam.ОшибкаИмпорта:
                self._ответ(400, "Недопустимый файл профилей".encode(), plain)
                return
            except Exception:
                self._ответ(503, "Не удалось сверить текущие профили".encode(), plain)
                return
            result = {
                "режим": режим_панели, "источник": "нет_файла" if profiles is None else "загружен",
                "строки": rows,
            }
            if хранилище_черновиков_steam is not None:
                result["профили"] = [row.имя for row in импорт_steam._профили(импорт_steam._разобрать(raw))]
            self._ответ(200, json.dumps(result, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def do_POST(self) -> None:
            if not self._локальный_host():
                self._ответ(421, "Неверный адрес панели".encode("utf-8"), "text/plain; charset=utf-8")
                return
            path = urlsplit(self.path).path
            if path == "/api/system/listing-backups":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or резервирование_лотов is None:
                    self._ответ(503, b"Backup service unavailable", "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if (self.headers.get_content_type() != "application/json" or not re.fullmatch(r"[0-9]{1,4}", length)
                            or not 1 <= int(length) <= 8192):
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError()
                    action = data.get("action")
                    if action == "list" and set(data) == {"action"}:
                        result = {"entries": резервирование_лотов.list()}
                    elif ((action == "create" and set(data) == {"action", "phrase"})
                          or (action in ("verify", "restore") and set(data) == {"action", "phrase", "id"})):
                        result = резервирование_лотов.execute(action, data["phrase"], data.get("id"))
                    else:
                        raise ValueError()
                except Exception:
                    self._ответ(400, "Операция резервирования не выполнена".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path in ("/api/suppliers/gengine-preview", "/api/suppliers/gengine-staging"):
                mime = "text/plain; charset=utf-8"
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", mime)
                    return
                from sqlite3 import Error as SQLiteError
                try:
                    from services.gengine_catalog_preview import MAX_REQUEST_BYTES, preview_gengine_snapshot
                    lengths = self.headers.get_all("Content-Length", [])
                    if (urlsplit(self.path).query or self.headers.get_content_type() != "application/json"
                            or len(lengths) != 1 or self.headers.get("Transfer-Encoding") is not None
                            or not re.fullmatch(r"[0-9]{1,7}", lengths[0])
                            or not 1 <= int(lengths[0]) <= MAX_REQUEST_BYTES):
                        raise ValueError()
                    raw = self.rfile.read(int(lengths[0]))
                    if len(raw) != int(lengths[0]):
                        raise ValueError()
                    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_unique_object)
                    if path == "/api/suppliers/gengine-preview":
                        result = preview_gengine_snapshot(data)
                    else:
                        if хранилище_поставщиков is None or not isinstance(data, dict):
                            raise ValueError()
                        from services.gengine_catalog_staging import prepare_gengine_staging, save_gengine_staging
                        common = {"action", "snapshot", "currency", "external_id", "mapping"}
                        if data.get("action") == "preview" and set(data) == common:
                            result = prepare_gengine_staging(хранилище_поставщиков, data["snapshot"], data["currency"],
                                                             data["external_id"], data["mapping"])
                        elif data.get("action") == "save" and set(data) == common | {"revision", "confirm"}:
                            result = save_gengine_staging(хранилище_поставщиков, data["snapshot"], data["currency"],
                                                          data["external_id"], data["mapping"], data["revision"], confirm=data["confirm"])
                        else:
                            raise ValueError()
                except StagingConflict:
                    self._ответ(409, "Предложение изменилось или уже подготовлено".encode("utf-8"), mime)
                    return
                except SQLiteError:
                    self._ответ(503, "Хранилище подготовки недоступно".encode("utf-8"), mime)
                    return
                except (ValueError, TypeError, UnicodeError, RecursionError, OSError):
                    self._ответ(400, "Некорректный снимок или параметры".encode("utf-8"), mime)
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/suppliers/staging":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or хранилище_поставщиков is None:
                    self._ответ(503, "Подготовка каталога недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if (self.headers.get_content_type() != "application/json"
                            or not re.fullmatch(r"[0-9]{1,5}", length) or not 1 <= int(length) <= 65536):
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError()
                    action = data.get("action")
                    if action == "status" and set(data) == {"action"}:
                        records = хранилище_поставщиков.records()
                        result = {"sources": хранилище_поставщиков.sources(), "records": records,
                                  "balance_sources": хранилище_поставщиков.balance_sources(),
                                  "littlefox_sources": хранилище_поставщиков.littlefox_sources(),
                                  "products": [r["product"] for r in records if not r["archived"]]}
                    elif action == "balance" and set(data) == {"action", "source", "currency"}:
                        result = хранилище_поставщиков.balance(data["source"], data["currency"])
                    elif action == "supplier_history" and set(data) == {"action", "source", "kind", "page", "currency"}:
                        result = хранилище_поставщиков.supplier_history(
                            data["source"], data["kind"], data["page"], data["currency"])
                    elif action == "export" and set(data) == {"action"}:
                        result = хранилище_поставщиков.export()
                    elif action == "catalog" and set(data) == {"action", "source"}:
                        result = {"items": хранилище_поставщиков.catalog(data["source"])}
                    elif action == "preview" and set(data) == {"action", "source", "external_id", "mapping"}:
                        result = хранилище_поставщиков.preview(data["source"], data["external_id"], data["mapping"])
                    elif action == "save" and set(data) == {"action", "source", "external_id", "mapping", "revision"}:
                        result = хранилище_поставщиков.save(
                            data["source"], data["external_id"], data["mapping"], data["revision"])
                    elif action == "littlefox_preview" and set(data) == {"action", "source", "external_id", "mapping", "quantity"}:
                        result = хранилище_поставщиков.littlefox_preview(
                            data["source"], data["external_id"], data["mapping"], data["quantity"])
                    elif action == "littlefox_save" and set(data) == {"action", "source", "external_id", "mapping", "quantity", "revision", "confirm"}:
                        result = хранилище_поставщиков.littlefox_save(
                            data["source"], data["external_id"], data["mapping"], data["quantity"],
                            data["revision"], confirm=data["confirm"])
                    elif action == "preview_batch" and set(data) == {"action", "source", "entries"}:
                        result = хранилище_поставщиков.preview_batch(data["source"], data["entries"])
                    elif action == "save_batch" and set(data) == {"action", "source", "entries", "revision"}:
                        result = хранилище_поставщиков.save_batch(data["source"], data["entries"], data["revision"])
                    elif action == "history" and set(data) == {"action", "product_id"}:
                        result = {"history": хранилище_поставщиков.history(data["product_id"])}
                    elif action == "change" and set(data) == {"action", "product_id", "operation", "changes", "revision"}:
                        result = хранилище_поставщиков.change(
                            data["product_id"], data["operation"], data["changes"], data["revision"])
                    elif action == "listing_batch_preview" and set(data) == {"action", "entries", "options"}:
                        from services.supplier_listing_batch import preview_batch
                        if хранилище_правил_лотов is None:
                            raise RuntimeError()
                        result = preview_batch(хранилище_поставщиков, data["entries"], хранилище_правил_лотов.list(), data["options"])
                    elif action == "listing_batch_save" and set(data) == {"action", "entries", "options", "plan_revision"}:
                        from services.supplier_listing_batch import save_batch
                        if хранилище_правил_лотов is None:
                            raise RuntimeError()
                        result = save_batch(хранилище_поставщиков, data["entries"], хранилище_правил_лотов.list(),
                                            data["options"], data["plan_revision"])
                    elif action == "listing_preview" and set(data) == {"action", "product_id", "revision", "options"}:
                        if хранилище_правил_лотов is None:
                            raise RuntimeError()
                        result = хранилище_поставщиков.listing_preview(
                            data["product_id"], data["revision"], хранилище_правил_лотов.list(), data["options"])
                    elif action == "listing_save" and set(data) == {"action", "product_id", "revision", "options", "plan_revision"}:
                        if хранилище_правил_лотов is None:
                            raise RuntimeError()
                        result = хранилище_поставщиков.save_listing_preview(
                            data["product_id"], data["revision"], хранилище_правил_лотов.list(),
                            data["options"], data["plan_revision"])
                    elif action == "listing_history" and set(data) == {"action", "product_id"}:
                        result = {"entries": хранилище_поставщиков.listing_journal.list(data["product_id"])}
                    else:
                        raise ValueError()
                except MissingListingRules as exc:
                    message = "Создайте правила лотов для категорий: " + ", ".join(
                        item["source_category"] + " / " + item["platform"] for item in exc.missing)
                    self._ответ(409, message.encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except LittleFoxRequiresQuote as exc:
                    self._ответ(400, str(exc).encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except StagingConflict as exc:
                    self._ответ(409, str(exc).encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except SupplierBalanceRateLimit as exc:
                    self._ответ(429, str(exc).encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except (ValueError, TypeError, UnicodeError, RecursionError):
                    self._ответ(400, "Проверьте параметры и сопоставление товара".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except Exception:
                    self._ответ(503, "Каталог поставщика или локальное хранилище недоступны".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path in {"/api/listings/rules", "/api/listings/prepare"}:
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or хранилище_правил_лотов is None:
                    self._ответ(503, b"Listing rules unavailable", "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if self.headers.get_content_type() != "application/json" or not re.fullmatch(r"[0-9]{1,5}", length) or not 1 <= int(length) <= 32768:
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
                    if path.endswith("/rules"):
                        if not isinstance(data, dict) or set(data) != {"operation", "rule", "revision"} or data["operation"] not in ("save", "delete"):
                            raise ValueError()
                        result = хранилище_правил_лотов.change(data["rule"], data["revision"], delete=data["operation"] == "delete")
                    else:
                        if поставщик_каталога is None:
                            raise RuntimeError()
                        result = {"items": prepare_mapped_listings(поставщик_каталога(), хранилище_правил_лотов.list(), data)}
                except MissingListingRules as error:
                    body = json.dumps({"missing": error.missing}, ensure_ascii=False).encode("utf-8")
                    self._ответ(409, body, "application/json; charset=utf-8")
                    return
                except RuleConflict:
                    self._ответ(409, b"Listing rule changed", "text/plain; charset=utf-8")
                    return
                except (ValueError, TypeError, UnicodeError, RecursionError):
                    self._ответ(400, b"Invalid listing rules", "text/plain; charset=utf-8")
                    return
                except Exception:
                    self._ответ(503, b"Listing rules unavailable", "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/system/plugin-staging":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or хранилище_модулей is None:
                    self._ответ(503, "Проектное хранилище недоступно".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if self.headers.get_content_type() != "application/json" or not re.fullmatch(r"[0-9]{1,8}", length):
                        raise ValueError()
                    body_length = int(length)
                    if not 1 <= body_length <= _MAX_PLUGIN_IMPORT_BODY:
                        self._ответ(413, "Пакет превышает допустимый размер".encode("utf-8"), "text/plain; charset=utf-8")
                        return
                    body = self.rfile.read(body_length)
                    if len(body) != body_length:
                        raise ValueError()
                    data = json.loads(body.decode("utf-8"), object_pairs_hook=_json_unique_object)
                    if not isinstance(data, dict):
                        raise ValueError()
                    if data.get("action") == "settings_read":
                        if set(data) != {"action", "name", "version"} or body_length > 1024:
                            raise ValueError()
                        from services.plugin_settings import read_settings
                        result = read_settings(хранилище_модулей(), data["name"], data["version"])
                    elif data.get("action") == "settings_save":
                        if (set(data) != {"action", "name", "version", "values", "revision", "confirm"}
                                or body_length > 8192 or data["confirm"] is not True):
                            raise ValueError()
                        from services.plugin_settings import save_settings
                        result = save_settings(хранилище_модулей(), data["name"], data["version"],
                                               data["values"], data["revision"])
                    elif data.get("action") == "trust_audit":
                        if set(data) != {"action"} or body_length > 256:
                            raise ValueError()
                        result = хранилище_модулей().publisher_audit()
                    elif data.get("action") == "trust_add":
                        allowed_fields = {"action", "public_key_hex", "label", "source_evidence", "confirm"}
                        if (set(data) != allowed_fields or body_length > 4096 or data["confirm"] is not True
                                or not isinstance(data["public_key_hex"], str)
                                or not re.fullmatch(r"[0-9a-fA-F]{64}", data["public_key_hex"])
                                or not isinstance(data["label"], str)
                                or not isinstance(data["source_evidence"], str)):
                            raise ValueError()
                        хранилище_модулей().trust_publisher(
                            bytes.fromhex(data["public_key_hex"]), label=data["label"],
                            source_evidence=data["source_evidence"], confirm=True,
                        )
                        result = {"доверенные_издатели": хранилище_модулей().publishers.snapshot()}
                    elif data.get("action") == "trust_revoke":
                        if (set(data) != {"action", "fingerprint", "confirm"} or body_length > 1024
                                or data["confirm"] is not True or not isinstance(data["fingerprint"], str)):
                            raise ValueError()
                        хранилище_модулей().revoke_publisher(data["fingerprint"], confirm=True)
                        result = {"доверенные_издатели": хранилище_модулей().publishers.snapshot()}
                    elif data.get("action") == "import":
                        allowed_fields = {"action", "manifest", "package_base64", "signature_base64", "public_key_hex", "update"}
                        if set(data) != allowed_fields or type(data["update"]) is not bool:
                            raise ValueError()
                        if not isinstance(data["manifest"], dict) or not isinstance(data["package_base64"], str):
                            raise ValueError()
                        if not isinstance(data["signature_base64"], str) or not isinstance(data["public_key_hex"], str):
                            raise ValueError()
                        if not re.fullmatch(r"[0-9a-fA-F]{64}", data["public_key_hex"]):
                            raise ValueError()
                        if len(data["package_base64"]) > 13_981_016 or len(data["signature_base64"]) > 88:
                            raise ValueError()
                        from plugin_manager import МенеджерМодулей
                        manifest_json = json.dumps(data["manifest"], ensure_ascii=False)
                        if len(manifest_json.encode("utf-8")) > 65536:
                            raise ValueError()
                        manifest = МенеджерМодулей._manifest_from_json(manifest_json)
                        package = base64.b64decode(data["package_base64"], validate=True)
                        signature = base64.b64decode(data["signature_base64"], validate=True)
                        public_key = bytes.fromhex(data["public_key_hex"])
                        if not 1 <= len(package) <= 10 * 1024 * 1024 or len(signature) != 64 or len(public_key) != 32:
                            raise ValueError()
                        result = хранилище_модулей().import_signed(
                            manifest, package, signature, public_key, update=data["update"]
                        )
                    elif body_length <= 1024 and set(data) == {"name", "version", "enabled"}:
                        result = хранилище_модулей().change_state(data["name"], data["version"], data["enabled"])
                    elif body_length <= 1024 and set(data) == {"name", "version", "action"}:
                        if data["action"] == "preview":
                            result = {"preview": хранилище_модулей().preview(data["name"], data["version"])}
                        elif data["action"] == "replay":
                            result = хранилище_модулей().replay_events(data["name"], data["version"])
                        else:
                            result = хранилище_модулей().recover(data["name"], data["version"], data["action"])
                    elif body_length <= 1024 and set(data) == {"name", "version", "action", "key"} and data["action"] == "skip":
                        хранилище_модулей().skip_event(data["name"], data["version"], data["key"])
                        result = {"состояние": "пропущено"}
                    else:
                        raise ValueError()
                except (ValueError, TypeError, UnicodeError, RecursionError):
                    self._ответ(409, "Изменение отклонено. Проверьте версию, целостность и зависимости".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except Exception:
                    self._ответ(503, "Хранилище недоступно".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/system/plugin-subscriptions":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or подписки_модулей is None:
                    self._ответ(503, "Подписки недоступны".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if self.headers.get_content_type() != "application/json" or not re.fullmatch(r"[0-9]{1,4}", length) or not 1 <= int(length) <= 1024:
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
                    if (not isinstance(data, dict) or set(data) != {"name", "version", "action"}
                            or not isinstance(data["name"], str) or not isinstance(data["version"], str)
                            or data["action"] not in ("start", "stop")):
                        raise ValueError()
                    action = подписки_модулей.start if data["action"] == "start" else подписки_модулей.stop
                    action(data["name"], data["version"])
                    result = подписки_модулей.status()
                except (ValueError, TypeError, UnicodeError, RecursionError, OSError):
                    self._ответ(409, "Действие с подпиской отклонено".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except Exception:
                    self._ответ(503, "Подписки недоступны".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/system/panel-update-prepare":
                if not self._авторизован():
                    self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if urlsplit(self.path).query or подготовщик_обновления_панели is None:
                    self._ответ(503, "Подготовка недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if self.headers.get_content_type() != "application/json" or not re.fullmatch(r"[0-9]{1,4}", length) or not 1 <= int(length) <= 1024:
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
                    if (not isinstance(data, dict) or set(data) != {"version", "sha256"}
                            or not isinstance(data["version"], str) or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", data["version"])
                            or not isinstance(data["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", data["sha256"])):
                        raise ValueError()
                except (ValueError, UnicodeError, RecursionError):
                    self._ответ(400, "Некорректный запрос".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    result = подготовщик_обновления_панели(data["version"], data["sha256"])
                except Exception:
                    self._ответ(503, "Не удалось подготовить пакет".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/steam/asf-plugin-archive-review":
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                try:
                    from services.asf_plugin_archive_review import MAX_PLUGIN_ARCHIVE_BYTES, inspect_plugin_archive
                    required = ("Host", "Authorization", "Content-Type", "Content-Length",
                                "X-ASF-Plugin-Name", "X-ASF-Plugin-Version")
                    if (urlsplit(self.path).query or any(len(self.headers.get_all(k, [])) != 1 for k in required)
                            or self.headers.get("Transfer-Encoding") is not None
                            or self.headers.get("Content-Encoding") is not None
                            or self.headers.get_content_type() != "application/zip"):
                        raise ValueError()
                    length = self.headers.get("Content-Length", "")
                    name = self.headers.get("X-ASF-Plugin-Name", "")
                    version = self.headers.get("X-ASF-Plugin-Version", "")
                    if (not re.fullmatch(r"[0-9]{1,8}", length) or not 1 <= int(length) <= MAX_PLUGIN_ARCHIVE_BYTES
                            or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name)
                            or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,3}", version)):
                        raise ValueError()
                    data = self.rfile.read(int(length))
                    if len(data) != int(length):
                        raise ValueError()
                    result = inspect_plugin_archive(data, name, version)
                except (ValueError, TypeError, OSError, UnicodeError, RecursionError):
                    self._ответ(400, "Архив не подтверждён".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path in {"/api/steam/asf-plugin-update-plan", "/api/steam/asf-plugin-release"}:
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if self.headers.get_content_type() != "application/json" or not re.fullmatch(r"[0-9]{1,4}", length) or not 1 <= int(length) <= 1024:
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
                    if path.endswith("plugin-release"):
                        if not isinstance(data, dict) or set(data) != {"name"}:
                            raise ValueError()
                        from services.asf_plugin_update_plan import demo_plugin_release, fetch_plugin_release
                        result = (demo_plugin_release(data["name"]) if режим_панели == "demo"
                                  else fetch_plugin_release(data["name"]))
                    else:
                        if not isinstance(data, dict) or set(data) != {"name", "installed", "candidate", "asf_version"}:
                            raise ValueError()
                        from services.asf_plugin_update_plan import preview_plugin_update
                        result = preview_plugin_update(data["name"], data["installed"], data["candidate"], data["asf_version"])
                except (ValueError, TypeError, UnicodeError, RecursionError):
                    self._ответ(400, "Некорректный план обновления".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path in {"/api/steam/asf-command-preview", "/api/steam/asf-command-execute", "/api/steam/asf-farming-plan"}:
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", "text/plain; charset=utf-8")
                    return
                if центр_команд_asf is None:
                    self._ответ(503, b"Unavailable", "text/plain; charset=utf-8")
                    return
                try:
                    if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                        raise ValueError("Нужен JSON")
                    raw_length = self.headers.get("Content-Length", "")
                    if not raw_length.isascii() or not raw_length.isdigit() or not 1 <= int(raw_length) <= 2048:
                        raise ValueError("Некорректный размер")
                    data = json.loads(self.rfile.read(int(raw_length)).decode("utf-8"))
                    if not isinstance(data, dict):
                        raise ValueError("Некорректный запрос")
                    if path.endswith("farming-plan"):
                        if set(data) not in ({"action", "profiles"}, {"action", "group"},
                                             {"action", "profiles", "seconds"}, {"action", "group", "seconds"}):
                            raise ValueError("Некорректные параметры")
                        result = центр_команд_asf.preview_farming(data["action"], data.get("profiles"),
                                                                 group=data.get("group"), seconds=data.get("seconds"))
                    elif path.endswith("preview"):
                        if set(data) not in ({"command", "profiles"}, {"command", "group"}):
                            raise ValueError("Некорректные параметры")
                        result = центр_команд_asf.preview(data["command"], data.get("profiles"), group=data.get("group"))
                    else:
                        if set(data) not in ({"command", "profiles", "revision"}, {"command", "profiles", "group", "revision"}):
                            raise ValueError("Некорректные параметры")
                        result = центр_команд_asf.execute(data["command"], data["profiles"], group=data.get("group"), revision=data["revision"])
                except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
                    self._ответ(400, "Некорректный запрос команды ASF".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except Exception:
                    self._ответ(503, "Центр команд ASF недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path not in {
                "/api/steam/route-preview",
                "/api/steam/inventory-reconciliation",
                "/api/steam/account-import-preview",
                "/api/steam/profile-drafts",
                "/api/steam/account-import-demo",
                "/api/steam/profile-history",
                "/api/steam/move-preview",
                "/api/steam/inventory",
                "/api/steam/asf-status",
                "/api/steam/asf-identity-check",
                "/api/steam/asf-farming-status",
                "/api/steam/account-metadata",
                "/api/catalog/faq-preview",
                "/api/catalog/digital-binding-preview",
                "/api/orders/digital-review-staging",
                "/api/catalog/digital-binding-editor",
                "/api/catalog/activity-editor",
                "/api/catalog/faq-staging",
                "/api/catalog/ai-recommend",
                "/api/admin/question",
                "/api/listings/preview",
                "/api/system/asf-process-demo",
                "/api/system/asf-process",
            }:
                self._метод_запрещён()
                return
            if not self._авторизован():
                self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                return
            if urlsplit(self.path).query:
                self._ответ(400, "Параметры запроса не поддерживаются".encode("utf-8"), "text/plain; charset=utf-8")
                return
            if path == "/api/steam/profile-drafts":
                self._черновики_steam()
                return
            if path in {"/api/steam/account-import-preview", "/api/steam/account-import-demo"}:
                self._импорт_steam(пробный=path.endswith("-demo"))
                return
            if path in {"/api/steam/inventory-reconciliation", "/api/steam/profile-history"}:
                self._прочитать_данные_профиля_steam(история=path == "/api/steam/profile-history")
                return
            if path == "/api/steam/move-preview":
                self._предпросмотр_перемещения_steam()
                return
            if path == "/api/steam/route-preview":
                if режим_панели != "local_read_only":
                    self._ответ(404, b"Not found", "text/plain; charset=utf-8")
                    return
                if поставщик_предпросмотра_маршрута_steam is None:
                    self._ответ(503, "Предпросмотр маршрута Steam недоступен".encode("utf-8"),
                                "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if (
                        self.headers.get_content_type() != "application/json"
                        or not re.fullmatch(r"[0-9]{1,4}", length)
                        or not 1 <= int(length) <= 4096
                    ):
                        raise ValueError()
                    data = json.loads(
                        self.rfile.read(int(length)).decode("utf-8"),
                        object_pairs_hook=_json_unique_object,
                    )
                    if (
                        not isinstance(data, dict)
                        or set(data) != {"товар", "количество"}
                        or not isinstance(data["товар"], str)
                        or not data["товар"]
                        or len(data["товар"]) > 256
                        or type(data["количество"]) is not int
                        or not 1 <= data["количество"] <= 5
                    ):
                        raise ValueError()
                except (ValueError, TypeError, UnicodeError, RecursionError, json.JSONDecodeError):
                    self._ответ(400, "Некорректный запрос маршрута Steam".encode("utf-8"),
                                "text/plain; charset=utf-8")
                    return
                try:
                    result = поставщик_предпросмотра_маршрута_steam(
                        data["товар"], data["количество"],
                    )
                    if not isinstance(result, dict):
                        raise ValueError()
                    profile = result.get("профиль")
                    if profile is not None and (
                        not isinstance(profile, str)
                        or not profile
                        or len(profile) > 80
                        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in profile)
                        or re.fullmatch(r"[0-9]{17}", profile) is not None
                    ):
                        raise ValueError()
                    if (
                        not isinstance(result, dict)
                        or set(result) != {
                            "товар", "профиль", "доступно_наборов", "запрошено_наборов",
                            "доступно_карт", "требуется_карт", "резерв_создан",
                        }
                        or not isinstance(result["товар"], str)
                        or not result["товар"]
                        or len(result["товар"]) > 256
                        or type(result["резерв_создан"]) is not bool
                        or result["резерв_создан"] is not False
                        or any(
                            type(result[key]) is not int or not 0 <= result[key] <= 1_000_000
                            for key in (
                                "доступно_наборов", "запрошено_наборов",
                                "доступно_карт", "требуется_карт",
                            )
                        )
                        or result["запрошено_наборов"] != data["количество"]
                    ):
                        raise ValueError()
                    payload = {
                        "товар": result["товар"],
                        "профиль": profile,
                        "доступно_наборов": result["доступно_наборов"],
                        "запрошено_наборов": result["запрошено_наборов"],
                        "доступно_карт": result["доступно_карт"],
                        "требуется_карт": result["требуется_карт"],
                        "резерв_создан": False,
                    }
                    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                except Exception:
                    self._ответ(503, "Не удалось подтвердить маршрут Steam".encode("utf-8"),
                                "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/catalog/faq-staging":
                if хранилище_faq is None or поставщик_каталога is None:
                    self._ответ(503, "Подготовка FAQ недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if (self.headers.get_content_type() != "application/json" or
                            not re.fullmatch(r"[0-9]{1,6}", length) or not 1 <= int(length) <= 131072):
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
                    products = поставщик_каталога()
                    if not isinstance(products, (list, tuple)) or any(not isinstance(p, Product) for p in products):
                        raise ValueError()
                    ids = tuple(p.product_id for p in products)
                    baseline = поставщик_базы_ответов(ids) if поставщик_базы_ответов else None
                    result = хранилище_faq.operate(data, ids, baseline)
                except FaqConflict:
                    self._ответ(409, "Черновик изменился. Загрузите его заново.".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except (ValueError, TypeError, UnicodeError, RecursionError):
                    self._ответ(400, "Некорректные данные FAQ".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except Exception:
                    self._ответ(503, "Хранилище FAQ недоступно".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/admin/question":
                try:
                    length = self.headers.get("Content-Length", "")
                    if self.headers.get_content_type() != "application/json" or not re.fullmatch(r"[0-9]{1,4}", length) or not 1 <= int(length) <= 4096:
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
                    if (not isinstance(data, dict) or set(data) != {"вопрос", "источник"}
                            or not isinstance(data["вопрос"], str) or not 1 <= len(data["вопрос"].strip()) <= 500
                            or not data["вопрос"].strip().isprintable() or data["источник"] not in ("rules", "local_ai")):
                        raise ValueError()
                except (ValueError, UnicodeError, RecursionError):
                    self._ответ(400, "Некорректный вопрос".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if data["источник"] == "local_ai" and локальный_ии is None:
                    self._ответ(503, "Локальная модель не настроена".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    result = ответ_администратору(data["вопрос"], собрать_отчёт_помощника(),
                                                 локальный_ии if data["источник"] == "local_ai" else None)
                except Exception:
                    self._ответ(503, "Источники отчёта недоступны".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/listings/preview":
                if поставщик_каталога is None or поставщик_остатков_склада is None:
                    self._ответ(503, b"Local data unavailable", "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if self.headers.get_content_type() != "application/json" or not re.fullmatch(r"[0-9]{1,5}", length) or not 1 <= int(length) <= 65536:
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
                    if (not isinstance(data, dict) or "items" not in data or set(data) - {"items", "read_playerok", "read_funpay", "save_observations", "save_draft_revision"}
                            or not isinstance(data["items"], list)
                            or any(type(data.get(key, False)) is not bool for key in ("read_playerok", "read_funpay"))
                            or type(data.get("save_observations", False)) is not bool
                            or (data.get("save_observations") and not (data.get("read_playerok") or data.get("read_funpay")))
                            or ("save_draft_revision" in data and (
                                not isinstance(data["save_draft_revision"], str)
                                or not re.fullmatch(r"[0-9a-f]{64}", data["save_draft_revision"])
                                or data.get("read_playerok") or data.get("read_funpay") or data.get("save_observations")))
                            or (data.get("read_playerok") and data.get("read_funpay"))):
                        raise ValueError()
                except (ValueError, UnicodeError, RecursionError):
                    self._ответ(400, b"Invalid request", "text/plain; charset=utf-8")
                    return
                try:
                    products = поставщик_каталога()
                    inventory = поставщик_остатков_склада(100)
                    if products is None or inventory is None:
                        raise RuntimeError()
                except Exception:
                    self._ответ(503, b"Local data unavailable", "text/plain; charset=utf-8")
                    return
                try:
                    result = build_listing_preview(products, inventory, data["items"])
                except (ValueError, TypeError, RecursionError):
                    self._ответ(400, b"Invalid listing preview", "text/plain; charset=utf-8")
                    return
                local_plan = result
                if "save_draft_revision" in data:
                    if сохранитель_черновиков is None:
                        self._ответ(503, b"Draft journal unavailable", "text/plain; charset=utf-8")
                        return
                    if data["save_draft_revision"] != local_plan["revision"] or not all(row["ready"] for row in local_plan["rows"]):
                        self._ответ(409, b"Draft preview changed or invalid", "text/plain; charset=utf-8")
                        return
                try:
                    snapshots = поставщик_снимков_лотов() if поставщик_снимков_лотов else None
                    remote, ids = None, ()
                    if data.get("read_playerok", False):
                        from services.playerok_listing_reader import MAX_BOUND_ITEMS
                        ids = tuple(dict.fromkeys(row["binding"] for row in result["rows"]
                                                  if row["platform"] == "Playerok" and row["binding"]))
                        if not ids or len(ids) > MAX_BOUND_ITEMS:
                            self._ответ(400, b"Invalid Playerok bindings", "text/plain; charset=utf-8")
                            return
                        if поставщик_лотов_playerok is None:
                            raise RuntimeError()
                        remote = поставщик_лотов_playerok(ids)
                        if not isinstance(remote, ListingSnapshot) or remote.platform != "Playerok" or remote.complete:
                            raise ValueError()
                        snapshots = tuple(s for s in snapshots or () if s.platform != "Playerok") + (remote,)
                    if data.get("read_funpay", False):
                        from services.funpay_listing_reader import MAX_BOUND_ITEMS
                        ids = tuple(dict.fromkeys(row["binding"] for row in result["rows"]
                                                  if row["platform"] == "FunPay" and row["binding"]))
                        if not ids or len(ids) > MAX_BOUND_ITEMS:
                            self._ответ(400, b"Invalid FunPay bindings", "text/plain; charset=utf-8")
                            return
                        if поставщик_лотов_funpay is None:
                            raise RuntimeError()
                        remote = поставщик_лотов_funpay(ids)
                        if not isinstance(remote, ListingSnapshot) or remote.platform != "FunPay" or remote.complete:
                            raise ValueError()
                        snapshots = tuple(s for s in snapshots or () if s.platform != "FunPay") + (remote,)
                    saved = None
                    if data.get("save_observations", False):
                        if сохранитель_наблюдений_лотов is None or remote is None:
                            raise ValueError()
                        saved = сохранитель_наблюдений_лотов(remote, ids)
                    keys = tuple((row["platform"], row["binding"]) for row in result["rows"] if row["binding"])
                    observations = поставщик_наблюдений_лотов(keys) if поставщик_наблюдений_лотов else None
                    result = reconcile_listing_preview(result, snapshots, observations=observations)
                    if сохранитель_наблюдений_лотов is not None:
                        result["можно_сохранить_наблюдения"] = True
                    if data.get("read_playerok", False):
                        result["notice"] = "Привязки Playerok прочитаны по запросу. Сверка частичная, цена, валюта и количество не подтверждены. Данные не сохранены."
                    if data.get("read_funpay", False):
                        result["notice"] = "Привязки FunPay прочитаны по запросу. Сверка частичная, цена, валюта и количество не подтверждены. Данные не сохранены."
                    if saved is not None:
                        result["notice"] = f"Сохранено наблюдений в проекте: {saved}. Цена, валюта и количество не подтверждены."
                        if len(remote.listings) < len(ids):
                            result["notice"] += f" Не подтверждено привязок в ответе: {len(ids) - len(remote.listings)}."
                except Exception:
                    self._ответ(503, b"Listing snapshots unavailable", "text/plain; charset=utf-8")
                    return
                if сохранитель_черновиков is not None:
                    result["plan_revision"] = local_plan["revision"]
                if "save_draft_revision" in data:
                    try:
                        result["saved_draft"] = сохранитель_черновиков(local_plan, data["save_draft_revision"])
                    except Exception:
                        self._ответ(503, b"Draft journal unavailable", "text/plain; charset=utf-8")
                        return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/catalog/ai-recommend":
                if локальный_ии is None or поставщик_каталога is None:
                    self._ответ(503, b"Local AI unavailable", "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if self.headers.get_content_type() != "application/json" or not re.fullmatch(r"[0-9]{1,4}", length) or not 1 <= int(length) <= 8192:
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"))
                    if (not isinstance(data, dict) or set(data) != {"вопрос"} or not isinstance(data["вопрос"], str)
                            or not data["вопрос"].strip() or len(data["вопрос"]) > 1000):
                        raise ValueError()
                except (ValueError, UnicodeError, RecursionError):
                    self._ответ(400, b"Invalid request", "text/plain; charset=utf-8")
                    return
                try:
                    product = recommend_catalog_product(поставщик_каталога(), data["вопрос"], локальный_ии)
                    payload = {"название": product.name[:512] if product else None,
                               "активен": product.catalog_active if product else None}
                except Exception:
                    self._ответ(503, b"Unavailable", "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path in {"/api/system/asf-process-demo", "/api/system/asf-process"}:
                expected_mode = "demo" if path.endswith("-demo") else "local_read_only"
                if режим_панели != expected_mode or управление_процессом_asf is None:
                    self._метод_запрещён()
                    return
                try:
                    raw_length = self.headers.get("Content-Length", "")
                    if (
                        self.headers.get_content_type() != "application/json"
                        or not re.fullmatch(r"[0-9]{1,3}", raw_length)
                        or not 1 <= int(raw_length) <= 256
                    ):
                        raise ValueError("Некорректный запрос")
                    payload = json.loads(self.rfile.read(int(raw_length)).decode("utf-8"))
                    if not isinstance(payload, dict) or set(payload) not in (
                        {"экземпляр", "действие"}, {"экземпляр", "подтверждение"},
                    ):
                        raise ValueError("Некорректный запрос")
                    instance_id = payload.get("экземпляр")
                    action = payload.get("действие")
                    confirmation = payload.get("подтверждение")
                    if (
                        not isinstance(instance_id, str)
                        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", instance_id, re.ASCII)
                        or not (
                            isinstance(action, str) and action in {"start", "stop", "restart"}
                            if "действие" in payload
                            else isinstance(confirmation, str)
                            and re.fullmatch(r"[A-Za-z0-9_-]{32}", confirmation, re.ASCII)
                        )
                    ):
                        raise ValueError("Некорректный запрос")
                except ValueError:
                    self._ответ(400, "Некорректный запрос ASF".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    registry_listing = getattr(управление_процессом_asf, "список_экземпляров", None)
                    if callable(registry_listing):
                        registered_ids = {
                            item["ид"] for item in registry_listing()
                            if isinstance(item, dict) and set(item) == {"ид", "название"}
                        }
                        if instance_id not in registered_ids:
                            raise ValueError("Экземпляр ASF не зарегистрирован.")
                        result = управление_процессом_asf(payload)
                    else:
                        if instance_id != "default":
                            raise ValueError("Экземпляр ASF не зарегистрирован.")
                        result = управление_процессом_asf({
                            key: value for key, value in payload.items() if key != "экземпляр"
                        })
                except (ValueError, RuntimeError, OSError):
                    self._ответ(409, "Действие ASF недоступно".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                body = json.dumps(result, ensure_ascii=False).encode("utf-8")
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/steam/account-metadata":
                if (
                    режим_панели != "local_read_only"
                    or сохранитель_метаданных_аккаунта_steam is None
                    or поставщик_аккаунтов_steam is None
                ):
                    self._ответ(
                        409,
                        "В этом режиме метки профилей не сохраняются".encode("utf-8"),
                        "text/plain; charset=utf-8",
                    )
                    return
                content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                raw_length = self.headers.get("Content-Length", "")
                if (
                    content_type != "application/json"
                    or any(len(self.headers.get_all(k, [])) != 1 for k in ("Host", "Authorization", "Content-Length", "Content-Type"))
                    or "Transfer-Encoding" in self.headers or "Content-Encoding" in self.headers
                    or ("Origin" in self.headers and self.headers.get_all("Origin") != ["http://" + self.headers["Host"]])
                    or not raw_length.isascii()
                    or not raw_length.isdigit()
                    or len(raw_length) > 5
                ):
                    self._ответ(400, "Некорректный запрос меток профиля".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                length = int(raw_length)
                if not 1 <= length <= 2048:
                    self._ответ(400, "Некорректный размер запроса".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    raw = self.rfile.read(length)
                    if len(raw) != length:
                        raise ValueError
                    request_data = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_unique_object)
                    fields = {"профиль", "группа", "роль"}
                    if (not isinstance(request_data, dict)
                            or set(request_data) not in (fields, fields | {"подтвердить_старые_метки"})):
                        raise ValueError("Неожиданные поля запроса")
                    profile_name = request_data["профиль"]
                    group = request_data["группа"]
                    role = request_data["роль"]
                    accept_legacy = request_data.get("подтвердить_старые_метки", False)
                    if type(accept_legacy) is not bool:
                        raise ValueError("Подтверждение старых меток задано некорректно")
                    if (
                        not isinstance(profile_name, str)
                        or not profile_name.strip()
                        or len(profile_name) > 80
                        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in profile_name)
                        or not isinstance(group, str)
                        or len(group) > 64
                        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in group)
                        or not isinstance(role, str)
                        or len(role) > 48
                        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in role)
                    ):
                        raise ValueError("Недопустимое значение метки профиля")
                except (TypeError, ValueError, RecursionError):
                    self._ответ(400, "Некорректные данные профиля Steam".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    snapshot = _снимок_профилей_steam(
                        поставщик_аккаунтов_steam(), режим_панели,
                    )
                except Exception:
                    self._ответ(503, "Профили Steam временно недоступны".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                matched = [item for item in snapshot["аккаунты"] if item["имя"] == profile_name]
                if len(matched) != 1:
                    self._ответ(404, "Профиль Steam не найден".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                expected = версия_меток_steam(profile_name, matched[0])
                versions = self.headers.get_all("If-Match")
                if not versions:
                    self._ответ(428, "Сначала загрузите профили".encode(), "text/plain; charset=utf-8")
                    return
                try:
                    if versions != [f'"{expected}"']:
                        raise КонфликтМетокSteam("Профиль или метки изменились")
                    result = сохранитель_метаданных_аккаунта_steam(
                        profile_name, group, role, expected, accept_legacy,
                    )
                    if (
                        not isinstance(result, dict)
                        or set(result) != {"группа", "роль"}
                        or result.get("группа") != group.strip()
                        or result.get("роль") != role.strip()
                    ):
                        raise ValueError("Подтверждение сохранения меток не совпало")
                    body = json.dumps(
                        result, ensure_ascii=False, separators=(",", ":"),
                    ).encode("utf-8")
                    updated = {**matched[0], **result}
                    if accept_legacy:
                        updated["старые_метки"] = {}
                    revision = версия_меток_steam(profile_name, updated)
                except КонфликтМетокSteam:
                    self._ответ(412, "Профиль или метки изменились".encode(), "text/plain; charset=utf-8")
                    return
                except ValueError:
                    self._ответ(400, "Метки профиля не прошли проверку".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except Exception:
                    self._ответ(503, "Не удалось сохранить метки профиля".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8", etag=revision)
                return
            if path == "/api/orders/digital-review-staging":
                plain = "text/plain; charset=utf-8"
                if not self._авторизован():
                    self._ответ(401, b"Unauthorized", plain)
                    return
                if urlsplit(self.path).query or хранилище_ручной_сверки is None:
                    self._ответ(503, "Ручная сверка недоступна".encode(), plain)
                    return
                try:
                    lengths = self.headers.get_all("Content-Length", [])
                    if (any(len(self.headers.get_all(k, [])) != 1 for k in ("Host", "Authorization", "Content-Length", "Content-Type"))
                            or ("Origin" in self.headers and self.headers.get_all("Origin") != ["http://" + self.headers["Host"]])
                            or "Transfer-Encoding" in self.headers or "Content-Encoding" in self.headers
                            or self.headers.get_content_type() != "application/json" or len(lengths) != 1
                            or not re.fullmatch(r"[0-9]{1,4}", lengths[0]) or not 1 <= int(lengths[0]) <= 4096):
                        raise ValueError()
                    raw = self.rfile.read(int(lengths[0]))
                    if len(raw) != int(lengths[0]):
                        raise ValueError()
                    data = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_unique_object)
                    result = хранилище_ручной_сверки.operate(data)
                except ReviewConflict:
                    self._ответ(409, "Отметка изменилась".encode(), plain)
                    return
                except (ValueError, TypeError, UnicodeError):
                    self._ответ(400, "Проверьте данные ручной сверки".encode(), plain)
                    return
                except Exception:
                    self._ответ(503, "Хранилище отметок недоступно".encode(), plain)
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/catalog/activity-editor":
                if редактор_активности_каталога is None:
                    self._ответ(503, "Редактор активности недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    lengths = self.headers.get_all("Content-Length", [])
                    if (self.headers.get_content_type() != "application/json" or len(lengths) != 1
                            or self.headers.get("Transfer-Encoding") is not None
                            or not re.fullmatch(r"[0-9]{1,4}", lengths[0]) or not 1 <= int(lengths[0]) <= 4096):
                        raise BindingInputError()
                    data = json.loads(self.rfile.read(int(lengths[0])).decode("utf-8"), object_pairs_hook=_json_unique_object)
                    if not isinstance(data, dict):
                        raise BindingInputError()
                    if data.get("действие") == "read" and set(data) == {"действие", "товар_id"}:
                        result = редактор_активности_каталога.read(data["товар_id"])
                    elif (data.get("действие") == "save"
                          and set(data) == {"действие", "товар_id", "версия", "активен", "подтверждение"}
                          and data["подтверждение"] is True):
                        result = редактор_активности_каталога.save(data["товар_id"], data["активен"], data["версия"])
                    else:
                        raise BindingInputError()
                except BindingBusy:
                    self._ответ(423, "Хранилище занято".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except BindingConflict:
                    self._ответ(409, "Каталог изменился".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except (BindingInputError, ValueError, TypeError, UnicodeError, RecursionError):
                    self._ответ(400, "Проверьте товар и статус".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except (BindingStorageError, OSError):
                    self._ответ(503, "Каталог недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/catalog/digital-binding-editor":
                if редактор_цифровых_привязок is None:
                    self._ответ(503, "Редактор привязок недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    lengths = self.headers.get_all("Content-Length", [])
                    if (self.headers.get_content_type() != "application/json" or len(lengths) != 1
                            or self.headers.get("Transfer-Encoding") is not None
                            or not re.fullmatch(r"[0-9]{1,4}", lengths[0]) or not 1 <= int(lengths[0]) <= 4096):
                        raise BindingInputError()
                    data = json.loads(self.rfile.read(int(lengths[0])).decode("utf-8"), object_pairs_hook=_json_unique_object)
                    if not isinstance(data, dict):
                        raise BindingInputError()
                    action = data.get("действие")
                    common = {"действие", "площадка", "товар_id"}
                    if action == "read" and set(data) == common:
                        result = редактор_цифровых_привязок.read(data["площадка"], data["товар_id"])
                    elif action == "save" and set(data) == common | {"версия", "лот_id", "единиц", "подтверждение"}:
                        if data["подтверждение"] is not True:
                            raise BindingInputError()
                        result = редактор_цифровых_привязок.save(
                            data["площадка"], data["товар_id"], data["лот_id"], data["единиц"], data["версия"])
                    elif action == "remove" and set(data) == common | {"версия", "подтверждение"}:
                        if data["подтверждение"] is not True:
                            raise BindingInputError()
                        result = редактор_цифровых_привязок.remove(data["площадка"], data["товар_id"], data["версия"])
                    else:
                        raise BindingInputError()
                except BindingBusy:
                    self._ответ(423, "Хранилище занято. Остановите торговый сервис штатным способом и повторите.".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except BindingConflict:
                    self._ответ(409, "Каталог изменился. Загрузите привязку заново.".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except (BindingInputError, ValueError, TypeError, UnicodeError, RecursionError):
                    self._ответ(400, "Проверьте товар, площадку, ID и количество.".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                except (BindingStorageError, OSError):
                    self._ответ(503, "Не удалось безопасно прочитать или сохранить каталог.".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/catalog/digital-binding-preview":
                if поставщик_каталога is None:
                    self._ответ(503, "Каталог недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    length = self.headers.get("Content-Length", "")
                    if (self.headers.get_content_type() != "application/json"
                            or not re.fullmatch(r"[0-9]{1,4}", length) or not 1 <= int(length) <= 4096):
                        raise ValueError()
                    data = json.loads(self.rfile.read(int(length)).decode("utf-8"), object_pairs_hook=_json_unique_object)
                    if not isinstance(data, dict) or set(data) != {"площадка", "лот_id", "продаж"}:
                        raise ValueError()
                    purchase = ПодтверждённаяПокупка(data["площадка"], "PREVIEW", data["лот_id"], data["продаж"], True)
                    order = проецировать_цифровую_покупку(purchase, поставщик_каталога())
                    result = {"товар_id": order.товар_id, "единиц": order.количество, "продаж": purchase.продаж}
                except (ValueError, TypeError, UnicodeError, RecursionError):
                    self._ответ(400, "Проверьте ID, количество и активную универсальную привязку".encode("utf-8"),
                                "text/plain; charset=utf-8")
                    return
                except Exception:
                    self._ответ(503, "Каталог временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, json.dumps(result, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")
                return
            if path == "/api/catalog/faq-preview":
                if поставщик_каталога is None:
                    self._ответ(503, "Каталог товаров временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                raw_length = self.headers.get("Content-Length", "")
                if (
                    content_type != "application/json"
                    or not raw_length.isascii()
                    or not raw_length.isdigit()
                    or len(raw_length) > 5
                ):
                    self._ответ(400, "Некорректный запрос черновика ответа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                length = int(raw_length)
                if not 1 <= length <= 8192:
                    self._ответ(400, "Некорректный размер запроса".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    request_data = json.loads(self.rfile.read(length).decode("utf-8"))
                    product_id = request_data.get("товар_id") if isinstance(request_data, dict) else None
                    question = request_data.get("вопрос") if isinstance(request_data, dict) else None
                    source = request_data.get("источник") if isinstance(request_data, dict) else None
                    approved = source in ("approved", "local_ai")
                    if (
                        not isinstance(request_data, dict)
                        or (set(request_data) != {"товар_id", "вопрос"} and not (
                            source in ("catalog", "approved", "local_ai") and set(request_data) == {"товар_id", "вопрос", "источник", "язык"}
                            and request_data.get("язык") in ("ru", "en")
                        ))
                        or not isinstance(product_id, str)
                        or not product_id.strip()
                        or len(product_id) > 256
                        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in product_id)
                        or not isinstance(question, str)
                        or not question.strip()
                        or len(question) > 4096
                        or any(ord(char) < 32 and char not in "\r\n\t" for char in question)
                        or any(127 <= ord(char) <= 159 for char in question)
                    ):
                        raise ValueError("Некорректные поля запроса")
                except (UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
                    self._ответ(400, "Некорректный запрос черновика ответа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    products = поставщик_каталога()
                    if not isinstance(products, (tuple, list)) or any(not isinstance(item, Product) for item in products):
                        raise ValueError("Неподтверждённый каталог")
                    matches = [item for item in products if item.product_id == product_id]
                    if not matches:
                        self._ответ(404, "Товар не найден в локальном каталоге".encode("utf-8"), "text/plain; charset=utf-8")
                        return
                    if len(matches) != 1:
                        raise ValueError("Неоднозначный ID товара")
                    if approved:
                        ids = tuple(item.product_id for item in products)
                        knowledge = поставщик_базы_ответов(ids) if поставщик_базы_ответов else None
                        if knowledge is None:
                            knowledge = BuyerKnowledge({"version": 1, "entries": []}, ids)
                        if len(question) > 1000:
                            preview = BuyerAnswer(None, True, "question_too_long")
                        elif request_data["источник"] == "local_ai":
                            preview = suggest_buyer_answer(knowledge, product_id, question, request_data["язык"], локальный_ии)
                        else:
                            preview = preview_buyer_answer(knowledge, product_id, question, request_data["язык"])
                    else:
                        preview = preview_product_faq(matches[0], question, request_data.get("язык", "ru"))
                except Exception:
                    self._ответ(503, "Не удалось безопасно подготовить черновик ответа".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                if preview.handoff_required:
                    message = (
                        "Наличие на площадке не подтверждено каталогом. Передайте вопрос оператору; черновик не отправлен."
                        if preview.reason == "marketplace_stock_not_verified"
                        else "Вопрос слишком длинный для безопасного предпросмотра. Передайте его оператору; черновик не отправлен."
                        if preview.reason == "question_too_long"
                        else "В утверждённой базе нет однозначного ответа. Передайте вопрос оператору; черновик не отправлен."
                        if approved else "В локальном каталоге нет однозначного ответа. Передайте вопрос оператору; черновик не отправлен."
                    )
                    payload = {
                        "ответ": None,
                        "требуется_оператор": True,
                        "не_отправлено": True,
                        "сообщение": message,
                    }
                else:
                    payload = {
                        "ответ": preview.answer,
                        "требуется_оператор": False,
                        "не_отправлено": True,
                        "сообщение": (
                            "Ответ взят из утверждённой базы FAQ. Черновик не отправлен."
                            if approved else "Черновик составлен только по полям локального каталога. Черновик не отправлен; проверьте текст перед ручной отправкой."
                        ),
                    }
                body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/steam/asf-identity-check":
                if поставщик_проверки_steamid_asf is None:
                    self._ответ(503, "Проверка привязки ASF временно недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                raw_length = self.headers.get("Content-Length", "")
                if content_type != "application/json" or not raw_length.isascii() or not raw_length.isdigit():
                    self._ответ(400, "Некорректный запрос проверки ASF".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                length = int(raw_length)
                if not 1 <= length <= 1024:
                    self._ответ(400, "Некорректный размер запроса".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    request_data = json.loads(self.rfile.read(length).decode("utf-8"))
                    profile_name = request_data.get("профиль") if isinstance(request_data, dict) else None
                    if (
                        not isinstance(request_data, dict)
                        or set(request_data) != {"профиль"}
                        or not isinstance(profile_name, str)
                        or not profile_name
                        or len(profile_name) > 80
                        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in profile_name)
                    ):
                        raise ValueError("Некорректный профиль")
                    params = self._параметры_профиля(profile_name)
                    if params is None:
                        return
                    result = поставщик_проверки_steamid_asf(profile_name, **params)
                    if (
                        not isinstance(result, dict)
                        or set(result) != {"состояние", "подключено", "совпадает"}
                        or result.get("состояние") not in {"подтверждено", "не_совпадает", "не_подключен", "демо"}
                        or type(result.get("подключено")) is not bool
                        or not (
                            result.get("совпадает") is True
                            or result.get("совпадает") is False
                            or result.get("совпадает") is None
                        )
                        or (result["состояние"] == "подтверждено" and (not result["подключено"] or result["совпадает"] is not True))
                        or (result["состояние"] == "не_совпадает" and (not result["подключено"] or result["совпадает"] is not False))
                        or (result["состояние"] == "не_подключен" and (result["подключено"] or result["совпадает"] is not None))
                        or (result["состояние"] == "демо" and (result["подключено"] or result["совпадает"] is not None))
                    ):
                        raise ValueError("Некорректный результат проверки")
                    body = json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(503, "Проверка привязки ASF не выполнена".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/steam/asf-status":
                if поставщик_статуса_asf is None:
                    self._ответ(503, "Статус ASF временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                raw_length = self.headers.get("Content-Length", "")
                if content_type != "application/json" or not raw_length.isascii() or not raw_length.isdigit():
                    self._ответ(400, "Некорректный запрос статуса ASF".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                length = int(raw_length)
                if not 1 <= length <= 1024:
                    self._ответ(400, "Некорректный размер запроса".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    request_data = json.loads(self.rfile.read(length).decode("utf-8"))
                    profile_name = request_data.get("профиль") if isinstance(request_data, dict) else None
                    if (
                        not isinstance(request_data, dict)
                        or set(request_data) != {"профиль"}
                        or not isinstance(profile_name, str)
                        or not profile_name
                        or len(profile_name) > 80
                        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in profile_name)
                    ):
                        raise ValueError("Некорректный профиль")
                    result = поставщик_статуса_asf(profile_name)
                    if (
                        not isinstance(result, tuple) or len(result) != 2 or result[0] is not True
                        or not isinstance(result[1], str) or not result[1]
                        or len(result[1]) > 4000
                        or any(ord(char) < 32 and char not in "\r\n\t" for char in result[1])
                        or any(127 <= ord(char) <= 159 for char in result[1])
                    ):
                        raise ValueError("Некорректный ответ ASF")
                    body = json.dumps(
                        {"сообщение_asf": result[1], "связь_steamid64": "не подтверждена"},
                        ensure_ascii=False, separators=(",", ":"),
                    ).encode("utf-8")
                except Exception:
                    self._ответ(503, "Статус ASF временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if path == "/api/steam/asf-farming-status":
                if поставщик_сводки_фарма_asf is None:
                    self._ответ(503, "Сводка фарма ASF временно недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                raw_length = self.headers.get("Content-Length", "")
                if content_type != "application/json" or not raw_length.isascii() or not raw_length.isdigit():
                    self._ответ(400, "Некорректный запрос сводки ASF".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                length = int(raw_length)
                if not 1 <= length <= 1024:
                    self._ответ(400, "Некорректный размер запроса".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                try:
                    request_data = json.loads(self.rfile.read(length).decode("utf-8"))
                    profile_name = request_data.get("профиль") if isinstance(request_data, dict) else None
                    if (
                        not isinstance(request_data, dict)
                        or set(request_data) != {"профиль"}
                        or not isinstance(profile_name, str)
                        or not profile_name
                        or len(profile_name) > 80
                        or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in profile_name)
                    ):
                        raise ValueError("Некорректный профиль")
                    params = self._параметры_профиля(profile_name)
                    if params is None:
                        return
                    result = поставщик_сводки_фарма_asf(profile_name, **params)
                    if (
                        not isinstance(result, dict)
                        or not {
                            "профиль_asf", "подключено", "состояние_фарма",
                            "игр_сейчас", "игр_в_очереди",
                        }.issubset(result)
                        or not isinstance(result.get("профиль_asf"), str)
                        or not result["профиль_asf"]
                        or len(result["профиль_asf"]) > 128
                        or any(
                            ord(char) < 32 or 127 <= ord(char) <= 159
                            for char in result["профиль_asf"]
                        )
                        or type(result.get("подключено")) is not bool
                        or result.get("состояние_фарма") not in {
                            "активен", "приостановлен", "не активен", "не подтверждено", "демо",
                        }
                        or any(
                            value is not None and (
                                type(value) is not int or value < 0 or value > 100_000
                            )
                            for value in (result.get("игр_сейчас"), result.get("игр_в_очереди"))
                        )
                        or (
                            result["подключено"]
                            and result["состояние_фарма"] not in {"активен", "приостановлен", "не активен"}
                        )
                        or (
                            not result["подключено"]
                            and result["состояние_фарма"] not in {"не подтверждено", "демо"}
                        )
                        or (
                            not result["подключено"]
                            and result["состояние_фарма"] == "не подтверждено"
                            and (result["игр_сейчас"] is not None or result["игр_в_очереди"] is not None)
                        )
                    ):
                        raise ValueError("Некорректная сводка ASF")
                    safe_result = {
                        key: result[key]
                        for key in (
                            "профиль_asf", "подключено", "состояние_фарма",
                            "игр_сейчас", "игр_в_очереди",
                        )
                    }
                    if "текущие_игры" in result and (result["подключено"] or result["состояние_фарма"] == "демо"):
                        safe_result["текущие_игры"] = safe_asf_farming_games(result["текущие_игры"])
                    body = json.dumps(safe_result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                except Exception:
                    self._ответ(503, "Сводка фарма ASF временно недоступна".encode("utf-8"), "text/plain; charset=utf-8")
                    return
                self._ответ(200, body, "application/json; charset=utf-8")
                return
            if поставщик_инвентаря_steam is None:
                self._ответ(503, "Снимок ASF Inventory временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                return
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            raw_length = self.headers.get("Content-Length", "")
            if content_type != "application/json" or not raw_length.isascii() or not raw_length.isdigit():
                self._ответ(400, "Некорректный запрос снимка".encode("utf-8"), "text/plain; charset=utf-8")
                return
            length = int(raw_length)
            if not 1 <= length <= 1024:
                self._ответ(400, "Некорректный размер запроса".encode("utf-8"), "text/plain; charset=utf-8")
                return
            try:
                request_data = json.loads(self.rfile.read(length).decode("utf-8"))
                profile_name = request_data.get("профиль") if isinstance(request_data, dict) else None
                if (
                    not isinstance(request_data, dict)
                    or set(request_data) != {"профиль"}
                    or not isinstance(profile_name, str)
                    or not profile_name
                    or len(profile_name) > 80
                    or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in profile_name)
                ):
                    raise ValueError("Некорректное имя профиля")
                params = self._параметры_профиля(profile_name)
                if params is None:
                    return
                result = поставщик_инвентаря_steam(profile_name, **params)
                if not isinstance(result, dict):
                    raise ValueError("Некорректный снимок")
                cards = result.get("карточки")
                total = result.get("количество_карточек")
                display_name = result.get("отображаемое_имя")
                configured_steam_id = result.get("steam_id_из_конфигурации")
                bot_name = result.get("профиль_asf")
                if (
                    result.get("связь_steamid64") != "не подтверждена"
                    or result.get("профиль") != profile_name
                    or not isinstance(display_name, str) or not display_name or len(display_name) > 80
                    or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in display_name)
                    or not isinstance(configured_steam_id, str) or len(configured_steam_id) != 17
                    or not configured_steam_id.isascii() or not configured_steam_id.isdigit()
                    or not isinstance(bot_name, str) or not bot_name or len(bot_name) > 128
                    or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in bot_name)
                    or not isinstance(total, int) or isinstance(total, bool) or not 0 <= total <= 1_000_000
                    or result.get("полные_наборы") is not None
                    or result.get("доступность_наборов") != "не подтверждена"
                    or not isinstance(result.get("список_обрезан"), bool)
                    or not isinstance(cards, list) or len(cards) > 500
                ):
                    raise ValueError("Некорректный снимок")
                safe_cards = []
                for card in cards:
                    if (
                        not isinstance(card, dict)
                        or set(card) not in ({"игра", "карточка", "количество"},
                                             {"игра", "карточка", "количество", "обменивается"})
                        or ("обменивается" in card and type(card["обменивается"]) is not bool)
                        or not isinstance(card["игра"], str) or len(card["игра"]) > 256
                        or not isinstance(card["карточка"], str) or len(card["карточка"]) > 256
                        or not isinstance(card["количество"], int) or isinstance(card["количество"], bool)
                        or not 0 <= card["количество"] <= 1_000_000
                    ):
                        raise ValueError("Некорректная запись карточки")
                    safe_cards.append({"игра": card["игра"], "карточка": card["карточка"], "количество": card["количество"]})
                    if "обменивается" in card:
                        safe_cards[-1]["обменивается"] = card["обменивается"]
                exchange = _метки_обмена_steam(result.get("метки_обмена"), safe_cards, total, result["список_обрезан"])
                sets = result.get("наборы_по_правилам")
                safe_sets = None
                if sets is not None:
                    if (not isinstance(sets, dict) or set(sets) != {"строки", "обрезано"}
                            or type(sets["обрезано"]) is not bool or not isinstance(sets["строки"], list)
                            or len(sets["строки"]) > 100):
                        raise ValueError("Некорректная сводка наборов")
                    safe_rows = []
                    for row in sets["строки"]:
                        if (not isinstance(row, dict) or set(row) != {"название", "наборов"}
                                or not isinstance(row["название"], str) or not 1 <= len(row["название"]) <= 256
                                or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in row["название"])
                                or type(row["наборов"]) is not int or not 0 <= row["наборов"] <= total):
                            raise ValueError("Некорректная строка наборов")
                        safe_rows.append({"название": row["название"], "наборов": row["наборов"]})
                    safe_sets = {"строки": safe_rows, "обрезано": sets["обрезано"]}
                payload = {
                    "профиль": profile_name,
                    "отображаемое_имя": display_name,
                    "steam_id_из_конфигурации": configured_steam_id,
                    "профиль_asf": bot_name,
                    "связь_steamid64": "не подтверждена",
                    "количество_карточек": total,
                    "полные_наборы": None,
                    "доступность_наборов": "не подтверждена",
                    "наборы_по_правилам": safe_sets,
                    "список_обрезан": result["список_обрезан"],
                    "карточки": safe_cards,
                }
                if exchange is not None:
                    payload["метки_обмена"] = exchange
                body = _ответ_инвентаря_steam(payload)
            except Exception:
                self._ответ(503, "Снимок ASF Inventory временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                return
            self._ответ(200, body, "application/json; charset=utf-8")

        def do_PUT(self) -> None:
            if not self._локальный_host():
                self._ответ(421, "Неверный адрес панели".encode("utf-8"), "text/plain; charset=utf-8")
                return
            if urlsplit(self.path).path != "/api/system/asf-remote-config":
                self._метод_запрещён()
                return
            if not self._авторизован():
                self._ответ(401, "Требуется токен доступа".encode("utf-8"), "text/plain; charset=utf-8")
                return
            if режим_панели != "local_read_only" or хранилище_удалённых_asf is None:
                self._ответ(409, "Редактор удалённых ASF недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                return
            raw_length = self.headers.get("Content-Length", "")
            content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if (
                urlsplit(self.path).query
                or content_type != "application/json"
                or any(len(self.headers.get_all(k, [])) != 1 for k in ("Host", "Authorization", "Content-Length", "Content-Type"))
                or "Transfer-Encoding" in self.headers or "Content-Encoding" in self.headers
                or ("Origin" in self.headers and self.headers.get_all("Origin") != ["http://" + self.headers["Host"]])
                or re.fullmatch(r"[0-9]{1,5}", raw_length) is None
                or not 1 <= int(raw_length) <= 65536
            ):
                self._ответ(400, "Некорректный запрос реестра ASF".encode("utf-8"), "text/plain; charset=utf-8")
                return
            try:
                raw = self.rfile.read(int(raw_length))
                if len(raw) != int(raw_length):
                    raise ValueError
                data = json.loads(raw.decode("utf-8"), object_pairs_hook=_json_unique_object)
                if (
                    not isinstance(data, dict) or set(data) != {"версия", "экземпляры"}
                    or not isinstance(data["версия"], str)
                    or re.fullmatch(r"[0-9a-f]{64}", data["версия"]) is None
                    or not isinstance(data["экземпляры"], list) or len(data["экземпляры"]) > 16
                ):
                    raise ValueError
            except (ValueError, TypeError, RecursionError):
                self._ответ(400, "Некорректные данные реестра ASF".encode("utf-8"), "text/plain; charset=utf-8")
                return
            from services.asf_remote_store import ConflictRemoteAsfStore
            try:
                snapshot = безопасный_снимок_удалённых_asf(
                    хранилище_удалённых_asf.save(data["экземпляры"], data["версия"])
                )
                body = json.dumps(snapshot, ensure_ascii=False).encode("utf-8")
            except ConflictRemoteAsfStore:
                self._ответ(409, "Реестр изменился. Загрузите его заново.".encode("utf-8"), "text/plain; charset=utf-8")
                return
            except (ValueError, TypeError, RecursionError):
                self._ответ(400, "Некорректные данные реестра ASF".encode("utf-8"), "text/plain; charset=utf-8")
                return
            except Exception:
                self._ответ(503, "Реестр ASF временно недоступен".encode("utf-8"), "text/plain; charset=utf-8")
                return
            self._ответ(200, body, "application/json; charset=utf-8")

        def _метод_запрещён(self) -> None:
            self.send_response(405)
            self._заголовки("text/plain; charset=utf-8")
            self.send_header("Allow", "GET")
            self.send_header("Connection", "close")
            self.send_header("Content-Length", "0")
            self.end_headers()
            self.close_connection = True

        do_PATCH = _метод_запрещён
        do_DELETE = _метод_запрещён
        do_OPTIONS = _метод_запрещён

    return _Сервер((адрес, порт), _Обработчик)


def запустить_если_включена(
    поставщик_снимка: Callable[[], СнимокСостояния],
    *,
    поставщик_манифестов: Callable[[], tuple[dict[str, Any], ...] | list[dict[str, Any]]] | None = None,
    поставщик_установленных_модулей: Callable[[], dict[str, Any]] | None = None,
    поставщик_сравнения: Callable[[], str] | None = None,
    поставщик_заказов: Callable[..., tuple[ЗаписьСнимкаЗаказа, ...] | None] | None = None,
    поставщик_сводки_заказов: Callable[[], dict[str, int] | None] | None = None,
    поставщик_истории_заказа: Callable[[str, str, int], tuple[ЗаписьИсторииЗаказа, ...] | None] | None = None,
    поставщик_плана_выдачи: Callable[[str, str], dict | None] | None = None,
    поставщик_каталога: Callable[[], tuple[Product, ...] | list[Product] | None] | None = None,
    поставщик_остатков_склада: Callable[[int], tuple[ОстаткиТовараЯдра, ...] | list[ОстаткиТовараЯдра] | None] | None = None,
    поставщик_истории_склада: Callable[[int], tuple[ЗаписьИсторииСклада, ...] | list[ЗаписьИсторииСклада] | None] | None = None,
    поставщик_финансовых_записей: Callable[[], tuple[dict, ...] | list[dict] | None] | None = None,
    поставщик_расходов_магазина: Callable[[], dict | None] | None = None,
    поставщик_данных_оборачиваемости: Callable[[], tuple | None] | None = None,
    поставщик_рынка: Callable[[int], dict[str, Any]] | None = None,
    поставщик_предпросмотра_цен: Callable[[int, str, Decimal, Decimal, Decimal, Decimal], dict[str, Any]] | None = None,
    поставщик_аккаунтов_steam: Callable[[], dict[str, Any] | None] | None = None,
    поставщик_исходных_профилей_steam: Callable[[], dict[str, Any] | None] | None = None,
    поставщик_резервов_steam: _SteamHoldSource | None = None,
    окружение: dict[str, str] | None = None,
) -> ThreadingHTTPServer | None:
    """Подготовить выключенную по умолчанию панель из переменных окружения."""
    env = os.environ if окружение is None else окружение
    if env.get("DASHBOARD_ENABLED", "").strip() != "1":
        return None
    token = env.get("DASHBOARD_TOKEN", "")
    raw_port = env.get("DASHBOARD_PORT", "8765").strip()
    if not raw_port.isascii() or not raw_port.isdigit():
        raise ValueError("DASHBOARD_PORT должен быть целым числом от 1 до 65535")
    port = int(raw_port)
    if not 1 <= port <= 65535:
        raise ValueError("DASHBOARD_PORT должен быть целым числом от 1 до 65535")
    return создать_сервер(
        поставщик_снимка,
        token,
        поставщик_манифестов=поставщик_манифестов,
        поставщик_установленных_модулей=поставщик_установленных_модулей,
        поставщик_сравнения=поставщик_сравнения,
        поставщик_заказов=поставщик_заказов,
        поставщик_сводки_заказов=поставщик_сводки_заказов,
        поставщик_истории_заказа=поставщик_истории_заказа,
        поставщик_плана_выдачи=поставщик_плана_выдачи,
        поставщик_каталога=поставщик_каталога,
        поставщик_остатков_склада=поставщик_остатков_склада,
        поставщик_истории_склада=поставщик_истории_склада,
        поставщик_финансовых_записей=поставщик_финансовых_записей,
        поставщик_расходов_магазина=поставщик_расходов_магазина,
        поставщик_данных_оборачиваемости=поставщик_данных_оборачиваемости,
        поставщик_рынка=поставщик_рынка,
        поставщик_предпросмотра_цен=поставщик_предпросмотра_цен,
        поставщик_аккаунтов_steam=поставщик_аккаунтов_steam,
        поставщик_исходных_профилей_steam=поставщик_исходных_профилей_steam,
        поставщик_резервов_steam=поставщик_резервов_steam,
        адрес="127.0.0.1",
        порт=port,
    )


def запустить_в_потоке(сервер: ThreadingHTTPServer) -> threading.Thread:
    """Запустить локальный HTTP-сервер в фоновом daemon-потоке."""
    поток = threading.Thread(target=сервер.serve_forever, name="dashboard-web", daemon=True)
    поток.start()
    return поток
