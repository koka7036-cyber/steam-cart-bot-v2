"""Small, dependency-free order ledger helpers for the FunPay watcher.

The ledger deliberately stores no Steam trade URL, passwords, or session data.
It records only the minimum data required to match payment notifications and
keep one reservation per order.
"""
from __future__ import annotations

import copy
import hashlib
import html
import json
import os
import re
import time
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

from delivery_reconciliation import (
    DeliveryReconciliationError,
    validate_admin_audit_log,
)
from asset_release import AssetReleaseError, validate_asset_release_audit
from operation_guard import require_production_operation
from steam_accounts import is_account_cache_name


OPEN_STATUSES = {"awaiting_input", "input_received", "reserved", "review", "retry_required", "sending", "delivery_uncertain", "refund_review", "identity_review"}
FUNPAY_LEDGER_INIT_CONTENT = "funpay-order-ledger-v1\n"
VOUCHER_RESERVATIONS_INIT_CONTENT = "voucher-reservations-v1\n"


class FunPayOrderLedgerError(RuntimeError):
    """Raised when an existing FunPay order ledger cannot be trusted."""


def _validate_funpay_order_ledger(data: object) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("orders"), dict):
        raise FunPayOrderLedgerError(
            "Журнал заказов FunPay имеет некорректную структуру."
        )

    for record in data["orders"].values():
        if not isinstance(record, dict):
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay содержит некорректную запись."
            )
        if "status" in record and not isinstance(record["status"], str):
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay содержит некорректный статус заказа."
            )
        if "delivered_asset_ids" in record:
            delivered = record["delivered_asset_ids"]
            if (
                not isinstance(delivered, list)
                or not delivered
                or any(
                    not isinstance(asset, (str, int))
                    or isinstance(asset, bool)
                    or not str(asset).isdigit()
                    for asset in delivered
                )
                or len({str(asset) for asset in delivered}) != len(delivered)
            ):
                raise FunPayOrderLedgerError(
                    "Журнал заказов FunPay содержит некорректную историю переданных карточек."
                )
        reservation = record.get("reservation")
        if reservation is None:
            continue
        if not isinstance(reservation, dict):
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay содержит некорректный резерв."
            )
        asset_ids = reservation.get("asset_ids")
        if not isinstance(asset_ids, list) or not asset_ids:
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay содержит неполный резерв карточек."
            )
        normalized_ids = [str(asset_id) for asset_id in asset_ids]
        if any(
            not isinstance(asset_id, (str, int))
            or isinstance(asset_id, bool)
            or not str(asset_id).strip()
            for asset_id in asset_ids
        ) or len(normalized_ids) != len(set(normalized_ids)):
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay содержит некорректные ID карточек в резерве."
            )
        locations = reservation.get("asset_locations")
        if locations is not None and not isinstance(locations, list):
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay содержит некорректные позиции резерва."
            )
        if locations:
            location_ids = []
            for location in locations:
                if (
                    not isinstance(location, dict)
                    or not isinstance(location.get("game"), str)
                    or not location["game"].strip()
                    or not isinstance(location.get("card"), str)
                    or not location["card"].strip()
                    or not isinstance(location.get("asset_id"), (str, int))
                    or isinstance(location.get("asset_id"), bool)
                ):
                    raise FunPayOrderLedgerError(
                        "Журнал заказов FunPay содержит некорректную позицию резерва."
                    )
                location_ids.append(str(location["asset_id"]))
            if (
                len(location_ids) != len(set(location_ids))
                or set(location_ids) != set(normalized_ids)
            ):
                raise FunPayOrderLedgerError(
                    "Журнал заказов FunPay содержит несогласованные позиции резерва."
                )

    refunds = data.get("refunds", {})
    if not isinstance(refunds, dict) or any(
        not isinstance(value, (dict, str, int, float, bool))
        for value in refunds.values()
    ):
        raise FunPayOrderLedgerError(
            "Журнал заказов FunPay содержит некорректную историю возвратов."
        )
    try:
        validate_admin_audit_log(data)
        validate_asset_release_audit(data)
    except DeliveryReconciliationError as exc:
        raise FunPayOrderLedgerError(
            "Журнал административной сверки повреждён; операции с заказами заблокированы."
        ) from exc
    except AssetReleaseError as exc:
        raise FunPayOrderLedgerError(
            "Журнал освобождения активов повреждён; операции с заказами заблокированы."
        ) from exc
    return data


def _unique_ledger_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay содержит повторяющиеся поля."
            )
        result[key] = value
    return result


def _ensure_initialized_marker(
    marker_path: Path, content: str, subject: str, *, create: bool = True
) -> None:
    try:
        marker_content = marker_path.read_text(encoding="ascii")
        if marker_content != content:
            raise FunPayOrderLedgerError(
                f"Маркер инициализации {subject} повреждён."
            )
        return
    except FileNotFoundError as exc:
        if not create:
            raise FunPayOrderLedgerError(
                f"Маркер инициализации {subject} отсутствует."
            ) from exc
    except (OSError, UnicodeError) as exc:
        raise FunPayOrderLedgerError(
            f"Не удалось проверить маркер {subject} ({type(exc).__name__})."
        ) from exc

    try:
        with marker_path.open("x", encoding="ascii", newline="\n") as marker_file:
            marker_file.write(content)
            marker_file.flush()
            os.fsync(marker_file.fileno())
    except FileExistsError:
        _ensure_initialized_marker(marker_path, content, subject)
    except OSError as exc:
        raise FunPayOrderLedgerError(
            f"Не удалось сохранить маркер {subject} ({type(exc).__name__})."
        ) from exc


def _has_existing_runtime_data(directory: Path, legacy_paths: tuple[str | Path, ...]) -> bool:
    if any(os.path.lexists(path) for path in legacy_paths):
        return True
    try:
        return any(is_account_cache_name(entry.name) for entry in directory.iterdir())
    except FileNotFoundError:
        return False


def load_funpay_order_ledger(
    path: str | Path,
    legacy_state_paths: tuple[str | Path, ...] = (),
    *,
    read_only: bool = False,
    initialize: Callable[[dict], None] | None = None,
) -> dict:
    """Load the ledger; first-run creation requires a WAL-backed initializer."""
    ledger_path = Path(path)
    marker_path = ledger_path.with_name(f".{ledger_path.name}.initialized")

    try:
        with ledger_path.open("r", encoding="utf-8") as ledger_file:
            data = json.load(ledger_file, object_pairs_hook=_unique_ledger_object)
    except FileNotFoundError:
        try:
            ledger_path.lstat()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise FunPayOrderLedgerError(
                f"Не удалось проверить журнал FunPay ({type(exc).__name__})."
            ) from exc
        else:
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay существует, но недоступен."
            )
        try:
            marker_exists = marker_path.exists()
            legacy_state_exists = _has_existing_runtime_data(ledger_path.parent, legacy_state_paths)
        except OSError as exc:
            raise FunPayOrderLedgerError(
                f"Не удалось проверить состояние журнала FunPay ({type(exc).__name__})."
            ) from exc
        if marker_exists:
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay был инициализирован ранее, но теперь отсутствует."
            )
        if legacy_state_exists:
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay отсутствует в уже настроенной установке."
            )
        initial_ledger = {"orders": {}}
        if initialize is not None and not read_only:
            initialize(initial_ledger)
            if not ledger_path.is_file():
                raise FunPayOrderLedgerError(
                    "Инициализатор FunPay не создал журнал заказов."
                )
            return load_funpay_order_ledger(
                ledger_path,
                legacy_state_paths,
                initialize=initialize,
            )
        raise FunPayOrderLedgerError(
            "Создание журнала FunPay требует WAL-инициализатора."
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise FunPayOrderLedgerError(
            f"Не удалось прочитать журнал заказов FunPay ({type(exc).__name__})."
        ) from exc

    _validate_funpay_order_ledger(data)
    _ensure_initialized_marker(
        marker_path, FUNPAY_LEDGER_INIT_CONTENT, "журнала заказов FunPay",
        create=not read_only,
    )
    return data


def load_voucher_database(
    path: str | Path,
    legacy_state_paths: tuple[str | Path, ...] = (),
    *,
    initialize: Callable[[dict], None] | None = None,
) -> dict:
    """Load vouchers; first-run creation requires a WAL-backed initializer."""
    data_path = Path(path)
    marker_path = data_path.with_name(f".{data_path.name}.initialized")

    try:
        with data_path.open("r", encoding="utf-8") as data_file:
            data = json.load(data_file)
    except FileNotFoundError:
        try:
            marker_exists = marker_path.exists()
            legacy_state_exists = _has_existing_runtime_data(data_path.parent, legacy_state_paths)
        except OSError as exc:
            raise FunPayOrderLedgerError(
                f"Не удалось проверить состояние базы кодов ({type(exc).__name__})."
            ) from exc
        if marker_exists:
            raise FunPayOrderLedgerError(
                "База кодов и резервов была инициализирована ранее, но теперь отсутствует."
            )
        if legacy_state_exists:
            raise FunPayOrderLedgerError(
                "База кодов и резервов отсутствует в уже настроенной установке."
            )
        initial_data = {"admin_id": None, "vouchers": {}}
        if initialize is not None:
            initialize(initial_data)
            if not data_path.is_file():
                raise FunPayOrderLedgerError(
                    "Инициализатор базы кодов не создал файл."
                )
            return load_voucher_database(
                data_path, legacy_state_paths, initialize=initialize
            )
        raise FunPayOrderLedgerError(
            "Создание базы кодов требует WAL-инициализатора."
        )
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise FunPayOrderLedgerError(
            f"Не удалось прочитать базу кодов ({type(exc).__name__})."
        ) from exc

    if not isinstance(data, dict):
        raise FunPayOrderLedgerError(
            "База кодов имеет некорректную структуру."
        )
    admin_id = data.get("admin_id")
    if admin_id is not None and (
        not isinstance(admin_id, int)
        or isinstance(admin_id, bool)
        or admin_id <= 0
    ):
        raise FunPayOrderLedgerError(
            "ID администратора должен быть положительным Telegram user ID."
        )
    vouchers = data.get("vouchers", {})
    if not isinstance(vouchers, dict) or any(
        not isinstance(voucher, dict) for voucher in vouchers.values()
    ):
        raise FunPayOrderLedgerError(
            "База кодов содержит некорректные записи резервов."
        )
    _ensure_initialized_marker(
        marker_path, VOUCHER_RESERVATIONS_INIT_CONTENT, "базы кодов"
    )
    return data


def load_voucher_reservations(
    path: str | Path,
    legacy_state_paths: tuple[str | Path, ...] = (),
    *,
    initialize: Callable[[dict], None] | None = None,
) -> dict:
    """Load only the voucher map after strictly validating its persisted database."""
    return load_voucher_database(
        path, legacy_state_paths, initialize=initialize
    ).get("vouchers", {})


def count_cancelled_orders(orders) -> int:
    """Count cancelled/refunded FunPay orders once, including legacy refund flags."""
    if isinstance(orders, dict):
        values = orders.values()
    elif isinstance(orders, (list, tuple)):
        values = orders
    else:
        return 0
    return sum(
        1 for order in values
        if isinstance(order, dict) and (
            order.get("status") in {"cancelled", "refunded", "refunded_cancelled"}
            or order.get("funpay_refunded") is True
        )
    )




def restore_reserved_assets(cache: dict, reservation: dict) -> dict | None:
    """Return a safely restored cache, or None without mutating input on invalid data.

    The reservation must contain unique asset IDs and a matching location for
    every ID. Validation completes before a copy is changed, so malformed data
    can never partially restore stock.
    """
    if not isinstance(cache, dict) or not isinstance(reservation, dict):
        return None
    games = cache.get("games")
    if not isinstance(games, dict) or not games:
        return None

    asset_ids = reservation.get("asset_ids")
    locations = reservation.get("asset_locations")
    if not isinstance(asset_ids, list) or not asset_ids:
        return None
    if not isinstance(locations, list) or not locations or len(asset_ids) != len(locations):
        return None

    normalized_ids = []
    for asset_id in asset_ids:
        value = str(asset_id)
        if not value.isdigit() or value in normalized_ids:
            return None
        normalized_ids.append(value)

    normalized_locations = []
    location_ids = []
    for item in locations:
        if not isinstance(item, dict):
            return None
        game = item.get("game")
        card = item.get("card")
        asset_id = str(item.get("asset_id", ""))
        if not isinstance(game, str) or not game.strip():
            return None
        if not isinstance(card, str) or not card.strip():
            return None
        if not asset_id.isdigit() or asset_id in location_ids:
            return None
        location_ids.append(asset_id)
        normalized_locations.append({"game": game, "card": card, "asset_id": asset_id})

    if set(normalized_ids) != set(location_ids):
        return None

    requested_ids = set(normalized_ids)
    if not isinstance(games, dict):
        return None
    existing_locations = {asset_id: [] for asset_id in requested_ids}
    for existing_game, cards in games.items():
        if not isinstance(cards, dict):
            return None
        for existing_card, card_assets in cards.items():
            if not isinstance(card_assets, list):
                return None
            for existing_asset in card_assets:
                asset_id = str(existing_asset)
                if asset_id in requested_ids:
                    existing_locations[asset_id].append((existing_game, existing_card))
    for item in normalized_locations:
        found = existing_locations[item["asset_id"]]
        if found and found != [(item["game"], item["card"])]:
            return None

    restored = copy.deepcopy(cache)
    restored_games = restored["games"]
    for item in normalized_locations:
        game_cards = restored_games.get(item["game"], {})
        if item["game"] in restored_games and not isinstance(game_cards, dict):
            return None
        if item["card"] in game_cards and not isinstance(game_cards[item["card"]], list):
            return None

    for item in normalized_locations:
        game_cards = restored_games.setdefault(item["game"], {})
        card_assets = game_cards.setdefault(item["card"], [])
        if item["asset_id"] not in [str(value) for value in card_assets]:
            card_assets.append(item["asset_id"])

    restored["total_cards"] = sum(
        len(asset_ids)
        for cards in restored_games.values()
        if isinstance(cards, dict)
        for asset_ids in cards.values()
        if isinstance(asset_ids, list)
    )
    return restored


STEAM_TRADE_URL_RE = re.compile(
    r"https?://steamcommunity\.com/tradeoffer/new/\?[^\s<>\"'\\]+",
    re.IGNORECASE,
)
_ALLOWED_TEXT_EXTENSIONS = {".txt", ".text", ".csv", ".log"}
_MAX_TEXT_ATTACHMENT_BYTES = 64 * 1024


def extract_steam_trade_url(text: str) -> str | None:
    """Extract exactly one valid Steam Trade URL; reject off-host or ambiguous input."""
    candidates = STEAM_TRADE_URL_RE.findall(html.unescape(text or ""))
    normalized = []
    for candidate in candidates:
        candidate = candidate.rstrip(".,;:!?)]}\"'")
        parsed = urlparse(candidate)
        query = parse_qs(parsed.query)
        if (
            parsed.scheme == "https"
            and parsed.hostname == "steamcommunity.com"
            and parsed.path.rstrip("/") == "/tradeoffer/new"
            and query.get("partner", [""])[0].isdigit()
            and query.get("token", [""])[0]
        ):
            normalized.append(candidate)
    unique = list(dict.fromkeys(normalized))
    return unique[0] if len(unique) == 1 else None


def _is_text_filename(value: str) -> bool:
    if not value:
        return False
    path = urlparse(value).path
    return any(path.lower().endswith(ext) for ext in _ALLOWED_TEXT_EXTENSIONS)


def _is_trusted_funpay_url(value: str) -> bool:
    parsed = urlparse(value)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and (host == "funpay.com" or host.endswith(".funpay.com"))


_SERVICE_PATH_PREFIXES = ("/users/", "/orders/", "/lots/", "/account", "/support")


def _is_funpay_service_href(href: str) -> bool:
    """Profile, order and navigation links inside a message are never file attachments."""
    path = urlparse(html.unescape(href or "").strip()).path.lower()
    return not path or path.rstrip("/") == "/chat" or path.startswith(_SERVICE_PATH_PREFIXES)


class _AttachmentLinkParser(HTMLParser):
    """Collect only download links that look like in-chat file attachments."""

    _VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._stack = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = {key.lower(): (value or "") for key, value in attrs}
        class_tokens = (attrs.get("class", "") + " " + attrs.get("data-type", "")).lower()
        label = " ".join(attrs.get(key, "") for key in ("title", "aria-label", "data-name", "data-filename", "download"))
        href = attrs.get("href", "")
        inherited_context = any(item[1] for item in self._stack)
        own_context = bool(re.search(r"(?:attachment|chat-msg-file|file-upload|file-attachment|chat-msg-item)", class_tokens))
        filename_hint = _is_text_filename(label) or _is_text_filename(href)
        is_file_link = tag.lower() == "a" and bool(href) and not _is_funpay_service_href(href) and (
            inherited_context or own_context or filename_hint or "download" in attrs
        )
        if is_file_link:
            self.links.append((href, label or href))
        if tag.lower() not in self._VOID_TAGS:
            self._stack.append((tag.lower(), inherited_context or own_context))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag.lower() not in self._VOID_TAGS:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        tag = tag.lower()
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                del self._stack[index:]
                return


class _FunPaySystemAlertParser(HTMLParser):
    """Extract standalone FunPay system alert blocks, including alerts outside chat-msg wrappers."""

    _VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._parts = None
        self._depth = 0
        self.fragments = []

    @staticmethod
    def _is_system_alert(tag, attrs):
        if tag.lower() not in {"div", "section"}:
            return False
        values = {key.lower(): (value or "") for key, value in attrs}
        if values.get("role", "").lower() == "alert":
            return True
        classes = set(values.get("class", "").split())
        return {"alert-with-icon", "alert-info"}.issubset(classes)

    def handle_starttag(self, tag, attrs):
        raw = self.get_starttag_text() or ""
        if self._parts is None and self._is_system_alert(tag, attrs):
            self._parts = [raw]
            self._depth = 0 if tag.lower() in self._VOID_TAGS else 1
            if self._depth == 0:
                self.fragments.append(raw)
                self._parts = None
            return
        if self._parts is not None:
            self._parts.append(raw)
            if tag.lower() not in self._VOID_TAGS:
                self._depth += 1

    def handle_startendtag(self, tag, attrs):
        raw = self.get_starttag_text() or ""
        if self._parts is None and self._is_system_alert(tag, attrs):
            self.fragments.append(raw)
        elif self._parts is not None:
            self._parts.append(raw)

    def handle_endtag(self, tag):
        if self._parts is None:
            return
        self._parts.append(f"</{tag}>")
        self._depth -= 1
        if self._depth <= 0:
            self.fragments.append("".join(self._parts))
            self._parts = None
            self._depth = 0

    def handle_data(self, data):
        if self._parts is not None:
            self._parts.append(data)

    def handle_entityref(self, name):
        if self._parts is not None:
            self._parts.append(f"&{name};")

    def handle_charref(self, name):
        if self._parts is not None:
            self._parts.append(f"&#{name};")

    def handle_comment(self, data):
        if self._parts is not None:
            self._parts.append(f"<!--{data}-->")


def extract_funpay_system_alert_fragments(html_document: str) -> list[str]:
    """Return trusted role=alert / FunPay alert-with-icon blocks from a chat page."""
    parser = _FunPaySystemAlertParser()
    try:
        parser.feed(html_document or "")
        parser.close()
    except Exception:
        return []
    return list(parser.fragments)


class _LastChatMessageParser(HTMLParser):
    """Extract the most recent top-level FunPay chat message without mixing old text into a new attachment."""

    _VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
    _MESSAGE_CLASSES = {"chat-msg", "chat-msg-item", "chat-msg-container", "chat-msg-wrapper"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self._depth = 0
        self._parts = None
        self.messages = []

    def handle_starttag(self, tag, attrs):
        raw = self.get_starttag_text() or ""
        class_value = ""
        for key, value in attrs:
            if key.lower() == "class":
                class_value = value or ""
                break
        classes = set(class_value.split())
        is_message = (
            tag.lower() in {"div", "li"} and bool(classes & self._MESSAGE_CLASSES)
        ) or _FunPaySystemAlertParser._is_system_alert(tag, attrs)

        if self._parts is None and is_message:
            self._parts = [raw]
            self._depth = 0 if tag.lower() in self._VOID_TAGS else 1
            if self._depth == 0:
                self.messages.append(raw)
                self._parts = None
            return

        if self._parts is not None:
            self._parts.append(raw)
            if tag.lower() not in self._VOID_TAGS:
                self._depth += 1

    def handle_startendtag(self, tag, attrs):
        raw = self.get_starttag_text() or ""
        class_value = ""
        for key, value in attrs:
            if key.lower() == "class":
                class_value = value or ""
                break
        classes = set(class_value.split())
        is_message = (
            tag.lower() in {"div", "li"} and bool(classes & self._MESSAGE_CLASSES)
        ) or _FunPaySystemAlertParser._is_system_alert(tag, attrs)
        if self._parts is None and is_message:
            self.messages.append(raw)
        elif self._parts is not None:
            self._parts.append(raw)

    def handle_endtag(self, tag):
        if self._parts is None:
            return
        self._parts.append(f"</{tag}>")
        self._depth -= 1
        if self._depth <= 0:
            self.messages.append("".join(self._parts))
            self._parts = None
            self._depth = 0

    def handle_data(self, data):
        if self._parts is not None:
            self._parts.append(data)

    def handle_entityref(self, name):
        if self._parts is not None:
            self._parts.append(f"&{name};")

    def handle_charref(self, name):
        if self._parts is not None:
            self._parts.append(f"&#{name};")

    def handle_comment(self, data):
        if self._parts is not None:
            self._parts.append(f"<!--{data}-->")



def extract_chat_message_fragments(html_document: str) -> list[str]:
    """Return all top-level chat message wrappers in chronological page order."""
    parser = _LastChatMessageParser()
    try:
        parser.feed(html_document or "")
        parser.close()
    except Exception:
        return []
    return list(parser.messages)


def parse_funpay_history_payload(
    payload: dict, expected_chat_id: str | None = None, seller_id: int | str | None = None
) -> dict:
    """Parse the official FunPay chat/history JSON response using numeric authors.

    Identify the private-chat peer from the participant IDs and authenticated
    seller ID. Never infer a buyer from CSS classes or message wording alone.
    """
    if not isinstance(payload, dict):
        raise ValueError("FunPay chat/history response is not a JSON object.")
    chat = payload.get("chat")
    if not isinstance(chat, dict):
        raise ValueError("FunPay chat/history response has no chat object.")
    node = chat.get("node")
    if not isinstance(node, dict):
        raise ValueError("FunPay chat/history response has no chat node.")
    if expected_chat_id is not None:
        returned_node_id = node.get("id")
        if returned_node_id is not None and str(returned_node_id) != str(expected_chat_id):
            raise ValueError("FunPay returned a different chat node.")

    node_name = str(node.get("name") or "")
    name_parts = node_name.split("-")
    buyer_id = None
    seller_text = str(seller_id) if seller_id is not None else ""
    if seller_text.isascii() and seller_text.isdigit() and int(seller_text) > 0:
        participants = {
            int(part) for part in name_parts
            if part.isascii() and part.isdigit() and int(part) > 0
        }
        seller_number = int(seller_text)
        if seller_number in participants:
            peers = participants - {seller_number}
            if len(peers) == 1:
                buyer_id = peers.pop()

    raw_messages = chat.get("messages")
    if not isinstance(raw_messages, list):
        raise ValueError("FunPay chat history messages are missing or invalid.")

    messages = []
    for raw in raw_messages:
        if not isinstance(raw, dict):
            continue
        try:
            author_id = int(raw.get("author"))
        except (TypeError, ValueError):
            author_id = None
        message_id_raw = raw.get("id")
        try:
            message_id = int(message_id_raw)
        except (TypeError, ValueError):
            message_id = None
        fragment = raw.get("html")
        if not isinstance(fragment, str):
            fragment = ""
        text = compact_funpay_text(fragment)
        messages.append({
            "id": message_id,
            "author_id": author_id,
            "html": fragment,
            "text": text,
            "is_system": author_id == 0,
            "is_buyer": buyer_id is not None and author_id == buyer_id,
        })

    # FunPayAPI preserves the API's message order; sorting numeric IDs makes
    # the newest-event decision explicit and protects against reordered JSON.
    if messages and all(item["id"] is not None for item in messages):
        messages.sort(key=lambda item: item["id"])

    system_events = [
        item for item in messages
        if item["is_system"] and item["text"]
    ]
    latest = messages[-1] if messages else None
    latest_buyer = latest if latest and latest["is_buyer"] else None
    # Consecutive buyer messages at the end of the chat, oldest first.
    trailing_buyer_messages = []
    for item in reversed(messages):
        if not item["is_buyer"]:
            break
        trailing_buyer_messages.append(item)
    trailing_buyer_messages.reverse()

    return {
        "chat_id": str(expected_chat_id) if expected_chat_id is not None else str(node.get("id") or ""),
        "node_name": node_name,
        "buyer_id": buyer_id,
        "messages": messages,
        "system_events": system_events,
        "latest_message": latest,
        "latest_buyer_message": latest_buyer,
        "trailing_buyer_messages": trailing_buyer_messages,
    }


def extract_last_customer_message_fragment(html_document: str) -> str | None:
    """Return the latest timeline event only when it was authored by the buyer.

    A system alert at the end of the chat must not cause an older buyer URL or
    attachment to be replayed as if it were a new message.
    """
    fragments = extract_chat_message_fragments(html_document)
    if not fragments:
        return None
    latest = fragments[-1]
    return None if is_funpay_system_message(latest) else latest


def compact_funpay_text(value: str, max_chars: int | None = None) -> str:
    """Convert an HTML fragment to compact visible text without layout whitespace."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", value or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if max_chars is not None and max_chars >= 0 and len(text) > max_chars:
        suffix = "… [сообщение сокращено]"
        text = text[:max(0, max_chars - len(suffix))].rstrip() + suffix
    return text


def download_text_attachment(session, attachment_url: str,
                            max_bytes: int = _MAX_TEXT_ATTACHMENT_BYTES) -> str:
    """Download one small, trusted FunPay text attachment and decode it safely.

    Redirects outside FunPay, HTML/login pages, oversized files and binary data
    are rejected before a trade URL can be extracted from the content.
    """
    if not _is_trusted_funpay_url(attachment_url):
        raise ValueError("Ссылка на вложение находится вне домена FunPay.")

    require_production_operation("FunPay attachment download")
    response = session.get(attachment_url, timeout=10, stream=True)
    try:
        response.raise_for_status()
        final_url = getattr(response, "url", attachment_url) or attachment_url
        if not _is_trusted_funpay_url(final_url):
            raise ValueError("FunPay перенаправил скачивание на недоверенный домен.")

        headers = getattr(response, "headers", {}) or {}
        content_type = str(headers.get("Content-Type", "")).lower()
        if "text/html" in content_type:
            raise ValueError("FunPay вернул HTML вместо текстового файла.")

        content_length = str(headers.get("Content-Length", "")).strip()
        if content_length.isdigit() and int(content_length) > max_bytes:
            raise ValueError(f"Текстовый файл превышает лимит {max_bytes} байт.")

        payload = bytearray()
        iterator = getattr(response, "iter_content", None)
        if callable(iterator):
            chunks = iterator(chunk_size=8192)
        else:
            chunks = (getattr(response, "content", b""),)

        for chunk in chunks:
            if not chunk:
                continue
            payload.extend(chunk)
            if len(payload) > max_bytes:
                raise ValueError(f"Текстовый файл превышает лимит {max_bytes} байт.")

        return decode_text_attachment(bytes(payload), max_bytes=max_bytes)
    finally:
        close = getattr(response, "close", None)
        if callable(close):
            close()


def extract_last_chat_message_fragment(html_document: str) -> str | None:
    """Return only the newest chat message wrapper, so an older URL cannot trigger delivery for a newer file."""
    parser = _LastChatMessageParser()
    try:
        parser.feed(html_document or "")
        parser.close()
    except Exception:
        return None
    return parser.messages[-1] if parser.messages else None



def extract_paid_order_events(html_document: str) -> list[tuple[str, str]]:
    """Return authenticated system payment alerts, whether or not they use chat-msg wrappers.

    FunPay can render its grey payment notification as a standalone alert block
    outside the normal chat message wrappers. Include those alerts but never
    infer payment from ordinary buyer-authored message text.
    """
    candidates = extract_chat_message_fragments(html_document)
    candidates.extend(extract_funpay_system_alert_fragments(html_document))
    events = []
    seen_text = set()
    for fragment in candidates:
        if not is_funpay_system_message(fragment):
            continue
        text = html.unescape(re.sub(r"<[^>]+>", " ", fragment))
        text = re.sub(r"\s+", " ", text).strip()
        signature = text.casefold()
        if text and signature not in seen_text:
            seen_text.add(signature)
            events.append((fragment, text))
    return events

def extract_text_attachment_href(html_fragment: str, base_url: str) -> str | None:
    """Return one trusted FunPay-hosted text attachment URL from message HTML.

    A single matching attachment is required. External hosts, unrelated links,
    and ambiguous multiple attachments are rejected.
    """
    parser = _AttachmentLinkParser()
    try:
        parser.feed(html_fragment or "")
        parser.close()
    except Exception:
        return None
    candidates = []
    for href, _label in parser.links:
        resolved = urljoin(base_url, html.unescape(href.strip()))
        if _is_trusted_funpay_url(resolved):
            candidates.append(resolved)
    unique = list(dict.fromkeys(candidates))
    return unique[0] if len(unique) == 1 else None


def decode_text_attachment(data: bytes, max_bytes: int = _MAX_TEXT_ATTACHMENT_BYTES) -> str:
    """Decode a small plain-text attachment; reject oversized or binary files."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("Вложение не является двоичными данными.")
    if not data:
        raise ValueError("Текстовый файл пуст.")
    if len(data) > max_bytes:
        raise ValueError(f"Текстовый файл превышает лимит {max_bytes} байт.")
    payload = bytes(data)
    # UTF-16 must be detected by its BOM; otherwise CP1251's single-byte decoder
    # can parse UTF-16/incorrect binary bytes into plausible-looking gibberish.
    if payload.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ("utf-16",)
    else:
        # Do not guess UTF-16 without a BOM; arbitrary binary bytes can decode as gibberish.
        encodings = ("utf-8-sig", "cp1251")
    last_error = None
    for encoding in encodings:
        try:
            text = payload.decode(encoding)
        except UnicodeDecodeError as exc:
            last_error = exc
            continue
        if "\x00" in text:
            continue
        bad_controls = sum(1 for char in text if ord(char) < 32 and char not in "\r\n\t")
        if bad_controls:
            continue
        if text.strip():
            return text
    raise ValueError("Не удалось прочитать файл как обычный текст UTF-8/UTF-16/Windows-1251.") from last_error


def reserved_asset_owners(orders: dict, vouchers: dict) -> dict[str, str]:
    """Map reserved asset IDs to their unique order/voucher owner or fail on conflicts."""
    if not isinstance(orders, dict) or not isinstance(vouchers, dict):
        raise FunPayOrderLedgerError(
            "Нельзя проверить владельцев резервов Steam: данные имеют некорректную структуру."
        )

    owners: dict[str, str] = {}

    def add_reservation(asset_ids, owner: str) -> None:
        if not isinstance(asset_ids, list):
            raise FunPayOrderLedgerError(
                f"Резерв Steam для {owner} имеет некорректный список карточек."
            )
        normalized = [str(asset_id) for asset_id in asset_ids]
        if any(
            not isinstance(asset_id, (str, int))
            or isinstance(asset_id, bool)
            or not str(asset_id).strip()
            for asset_id in asset_ids
        ):
            raise FunPayOrderLedgerError(
                f"Резерв Steam для {owner} содержит некорректный ID карточки."
            )
        if len(normalized) != len(set(normalized)):
            raise FunPayOrderLedgerError(
                f"Резерв Steam для {owner} содержит повторяющиеся ID карточек."
            )
        for asset_id in normalized:
            previous_owner = owners.get(asset_id)
            if previous_owner is not None and previous_owner != owner:
                raise FunPayOrderLedgerError(
                    f"Steam asset {asset_id} назначен нескольким активным резервам."
                )
            owners[asset_id] = owner

    for key, record in orders.items():
        if not isinstance(record, dict):
            raise FunPayOrderLedgerError(
                "Журнал заказов FunPay содержит некорректную запись."
            )
        if "delivered_asset_ids" in record:
            add_reservation(record["delivered_asset_ids"], f"FunPay {key}")
        if record.get("status") == "cancelled":
            continue
        reservation = record.get("reservation")
        if reservation is None:
            continue
        if not isinstance(reservation, dict):
            raise FunPayOrderLedgerError(
                f"Резерв Steam для заказа {key} имеет некорректную структуру."
            )
        add_reservation(reservation.get("asset_ids"), f"FunPay {key}")

    for key, voucher in vouchers.items():
        if not isinstance(voucher, dict):
            raise FunPayOrderLedgerError(
                f"Резерв Steam для кода {key} имеет некорректную структуру."
            )
        asset_ids = voucher.get("reserved_asset_ids")
        if asset_ids:
            add_reservation(asset_ids, f"код {key}")
        elif asset_ids is not None and not isinstance(asset_ids, list):
            raise FunPayOrderLedgerError(
                f"Резерв Steam для кода {key} имеет некорректную структуру."
            )

    return owners


def filter_reserved_assets(cache_data: dict, orders: dict | None = None,
                          vouchers: dict | None = None) -> dict:
    """Return a stock cache with assets belonging to pending/uncertain offers removed."""
    if not isinstance(cache_data, dict):
        return {}
    owners = reserved_asset_owners(orders or {}, vouchers or {})
    reserved_ids = set(owners)

    filtered = dict(cache_data)
    filtered_games = {}
    games = cache_data.get("games", {})
    if isinstance(games, dict):
        seen_assets = set()
        for game_name, cards in games.items():
            if not isinstance(cards, dict):
                continue
            filtered_cards = {}
            for card_name, asset_ids in cards.items():
                if not isinstance(asset_ids, list):
                    continue
                available_assets = []
                for asset_id in asset_ids:
                    normalized_id = str(asset_id)
                    if normalized_id in reserved_ids or normalized_id in seen_assets:
                        continue
                    seen_assets.add(normalized_id)
                    available_assets.append(normalized_id)
                filtered_cards[card_name] = available_assets
            filtered_games[game_name] = filtered_cards
    filtered["games"] = filtered_games
    filtered["total_cards"] = sum(
        len(asset_ids) for cards in filtered_games.values() for asset_ids in cards.values()
    )
    return filtered


def voucher_redemption_block_reason(voucher: dict) -> str | None:
    """Reject another redemption if a prior Steam offer may already exist."""
    if not isinstance(voucher, dict):
        return "Запись кода повреждена; автоматическая выдача небезопасна."
    state = str(voucher.get("delivery_state") or "").lower()
    if voucher.get("platform", "funpay") == "funpay" and state in {
        "delivery_uncertain", "offer_pending_confirmation", "completed", "unknown",
    }:
        return "Выдача кода требует ручной сверки; повторная отправка запрещена."
    if voucher.get("platform", "funpay") == "funpay" and voucher.get("delivery_outcome") in {
        "unknown", "created_unconfirmed", "sent",
    }:
        return "Результат предыдущей выдачи требует ручной сверки; повторная отправка запрещена."
    if voucher.get("trade_offer_id") or (
        voucher.get("platform", "funpay") == "funpay" and voucher.get("steam_trade_offer_id")
    ) or state in {
        "sending", "uncertain", "sent", "created_unconfirmed"
    }:
        return (
            "У кода есть созданное или потенциально созданное Steam-предложение. "
            "Повторная выдача заблокирована, чтобы не отправить карточки дважды; проверь историю Steam."
        )
    if voucher.get("platform", "funpay") == "funpay" and state == "failed" and (
        voucher.get("delivery_outcome") != "failed"
        or not voucher.get("delivery_attempt_id")
        or voucher.get("delivery_pre_send_failure_attempt_id") != voucher.get("delivery_attempt_id")
        or not voucher.get("delivery_attempt_finished_at")
        or not voucher.get("reserved_asset_ids")
    ):
        return "Результат предыдущей попытки или её резерв не подтверждён; требуется ручная проверка Steam."
    if voucher.get("reserved_asset_ids") and state != "failed":
        return (
            "У кода есть зарезервированные карточки. Сначала проверь состояние предыдущей операции в Steam."
        )
    return None


def voucher_reset_block_reason(voucher: dict) -> str | None:
    """Reject a manual code reset when a Steam offer may already exist or the code is consumed."""
    offer_block = voucher_redemption_block_reason(voucher)
    if offer_block:
        return offer_block
    if voucher.get("platform", "funpay") == "funpay" and voucher.get("reserved_asset_ids"):
        return "Резерв кода нельзя сбросить автоматически; требуется ручная проверка."
    if voucher.get("used"):
        return (
            "Код уже отмечен использованным. Автоматический сброс запрещён: сначала вручную "
            "убедись, что предложение не создавалось и карточки вернулись в инвентарь."
        )
    return None


def funpay_cold_start_blockers(orders: dict) -> list[tuple[str, str]]:
    """Return unresolved FunPay orders that must stay in the journal to protect reservations."""
    blockers = []
    if not isinstance(orders, dict):
        return [("unknown", "invalid_ledger")]
    for key, record in orders.items():
        if not isinstance(record, dict):
            blockers.append((str(key), "invalid_record"))
            continue
        status = str(record.get("status", "unknown"))
        if (
            status not in {"completed", "cancelled", "refunded", "refund_assets_released", "delivery_failed_assets_released"}
            or record.get("reservation")
            or "delivered_asset_ids" in record
        ):
            blockers.append((str(key), status))
    return blockers


def inventory_cache_freshness_error(cache_data: dict, now: float | None = None,
                                    max_age_seconds: int = 6 * 60 * 60) -> str | None:
    """Fail closed when available-card counts come from a missing, future or stale cache."""
    if not isinstance(cache_data, dict):
        return "Кэш склада повреждён. Обнови кэш склада перед выдачей."
    updated_at = cache_data.get("updated_at")
    if not isinstance(updated_at, (int, float)) or isinstance(updated_at, bool) or updated_at <= 0:
        return "У кэша склада нет достоверного времени обновления. Нажми «🔄 Обновить кэш склада»."
    current_time = time.time() if now is None else float(now)
    age = current_time - float(updated_at)
    if age < -300:
        return "Время кэша склада выглядит некорректным. Обнови кэш склада перед выдачей."
    if age > max_age_seconds:
        hours = age / 3600
        return (
            f"Кэш склада устарел ({hours:.1f} ч). Выдача остановлена, чтобы не использовать "
            "устаревшие asset ID. Нажми «🔄 Обновить кэш склада»."
        )
    return None


def is_funpay_system_message(html_fragment: str) -> bool:
    """Trust payment text only inside FunPay's alert block used for system-authored messages."""
    if not html_fragment:
        return False
    if re.search(r"<[^>]+\brole\s*=\s*(['\"])alert\1", html_fragment, re.IGNORECASE):
        return True
    # HTML class order is not significant; require both trusted FunPay alert classes.
    for match in re.finditer(
        r"<[^>]+\bclass\s*=\s*(['\"])(.*?)\1",
        html_fragment,
        re.IGNORECASE | re.DOTALL,
    ):
        classes = set(match.group(2).split())
        if {"alert-with-icon", "alert-info"}.issubset(classes):
            return True
    return False

def extract_order_number(text: str) -> str | None:
    """Extract a FunPay order identifier.

    Unmarked identifiers must contain at least one digit to avoid
    treating ordinary words as order numbers.
    Explicitly marked identifiers may contain letters only, except known payment words.
    """
    match = re.search(
        r"(?:заказ(?:у|а|ом)?|order)\s*([№#]?)\s*([A-Z0-9]{4,24})(?![A-Z0-9])",
        text or "",
        re.IGNORECASE,
    )
    if not match:
        return None

    marker = match.group(1)
    order_number = match.group(2).upper()

    if order_number in {"PAYMENT", "PAID", "STEAM", "FUNPAY"}:
        return None
    if not marker and not any(char.isdigit() for char in order_number):
        return None

    return order_number

def payment_key(node_id: str, text: str) -> str:
    """Return a stable fallback key for payment messages without an order number."""
    order_no = extract_order_number(text)
    if order_no:
        return f"fp-order-{order_no}"
    normalized = " ".join((text or "").lower().split())
    digest = hashlib.sha256(f"{node_id}|{normalized}".encode("utf-8")).hexdigest()[:16]
    return f"fp-chat-{node_id}-{digest}"




def funpay_input_signature(
    node_id: str,
    sender_name: str,
    message_fragment: str,
    message_text: str = "",
    message_id: int | str | None = None,
) -> str:
    """Stable, non-reversible fingerprint for one incoming chat message.

    Include the rendered message fragment (which normally includes sender/time metadata)
    so the same URL sent in a new message is distinct, while polling the same message
    does not re-trigger delivery. The original URL is never stored by this helper.
    """
    raw_fragment = message_fragment or ""
    visible_fragment = html.unescape(re.sub(r"<[^>]+>", " ", raw_fragment))
    visible_fragment = re.sub(r"\s+", " ", visible_fragment).strip()
    text = re.sub(r"\s+", " ", (message_text or "").strip())
    stable_id_match = re.search(r"\bdata-(?:message-)?id\s*=\s*(['\"])(.*?)\1", raw_fragment, re.IGNORECASE)
    stable_id = str(message_id) if message_id is not None else (stable_id_match.group(2) if stable_id_match else "")
    digest = hashlib.sha256(f"{node_id}|{sender_name}|{stable_id}|{visible_fragment}|{text}".encode("utf-8", errors="replace")).hexdigest()
    return digest


def message_signature(sender_name: str, preview: str) -> str:
    """Create a stable signature without storing the message preview itself."""
    source = f"{sender_name or ''}:{preview or ''}".encode("utf-8", errors="replace")
    return hashlib.sha256(source).hexdigest()

def register_payment(orders: dict, *, node_id: str, buyer: str, text: str,
                     sets_per_item: int, quantity: int,
                     buyer_id: str | int | None = None) -> tuple[dict, bool]:
    """Create exactly one record for a payment notification.

    Returns ``(record, created)``. A repeated FunPay notification reuses the
    existing record and can never create a second inventory reservation.
    """
    key = payment_key(node_id, text)
    existing = orders.get(key)
    if isinstance(existing, dict):
        normalized_buyer_id = str(buyer_id).strip() if buyer_id is not None else None
        existing_buyer_id = existing.get("buyer_id")
        if (
            normalized_buyer_id is not None
            and existing_buyer_id is not None
            and str(existing_buyer_id) != normalized_buyer_id
        ):
            existing["buyer_identity_conflict"] = True
            return existing, False
        if existing.get("buyer_identity_conflict"):
            return existing, False
        # The order number is the stable FunPay identity. If FunPay exposes the
        # same still-unfulfilled payment under a new chat node, follow that
        # authenticated system event so the buyer's subsequent trade URL can match.
        if (
            existing.get("status") in {"awaiting_input", "input_received", "reserved", "review", "retry_required"}
            and not existing.get("steam_trade_offer_id")
            and str(existing.get("node_id")) != str(node_id)
        ):
            # The order number alone does not establish who owns the new chat.
            if (
                not normalized_buyer_id
                or not normalized_buyer_id.isascii()
                or not normalized_buyer_id.isdigit()
                or not normalized_buyer_id.strip("0")
                or str(existing_buyer_id) != normalized_buyer_id
            ):
                return existing, False
            if existing.get("payment_message_id") and existing.get("node_id"):
                existing.setdefault("payment_chat_id", str(existing["node_id"]))
            existing["node_id"] = str(node_id)
            existing["buyer"] = buyer
            existing["updated_at"] = int(time.time())
        if existing_buyer_id is None and normalized_buyer_id:
            if not re.fullmatch(r"[0-9]{1,30}", normalized_buyer_id) or int(normalized_buyer_id) <= 0:
                return existing, False
            previous_name = " ".join(str(existing.get("buyer") or "").casefold().split())
            event_name = " ".join(str(buyer or "").casefold().split())
            if not previous_name or previous_name != event_name:
                existing["buyer_identity_conflict"] = True
                return existing, False
            existing["buyer_id"] = normalized_buyer_id
            existing["updated_at"] = int(time.time())
        return existing, False

    now = int(time.time())
    record = {
        "key": key,
        "funpay_order_number": extract_order_number(text),
        "node_id": str(node_id),
        "buyer": buyer,
        "sets_per_item": int(sets_per_item),
        "quantity": int(quantity),
        "sets_total": int(sets_per_item) * int(quantity),
        "status": "awaiting_input",
        "reservation": None,
        "input_kind": None,
        "input_received_at": None,
        "updated_at": now,
        "created_at": now,
        "notes": [],
    }
    if buyer_id is not None and str(buyer_id).strip():
        normalized_buyer_id = str(buyer_id).strip()
        if not re.fullmatch(r"[0-9]{1,30}", normalized_buyer_id) or int(normalized_buyer_id) <= 0:
            raise FunPayOrderLedgerError("Invalid buyer identity in payment event.")
        record["buyer_id"] = normalized_buyer_id
    orders[key] = record
    return record, True



def open_orders_for_chat(orders: dict, node_id: str) -> list[dict]:
    """Return all open orders for a chat in stable oldest-first order.

    The caller must not guess between multiple candidates; this list is used to
    present an explicit admin disambiguation choice.
    """
    candidates = [
        item for item in orders.values()
        if isinstance(item, dict)
        and str(item.get("node_id")) == str(node_id)
        and item.get("status") in OPEN_STATUSES
    ]
    return sorted(candidates, key=lambda item: (int(item.get("created_at", 0) or 0), str(item.get("key", ""))))


def find_open_order_for_chat(orders: dict, node_id: str) -> dict | None:
    """Return an order only when exactly one candidate exists in this chat.

    If multiple open orders exist, an incoming file/link cannot be reliably
    assigned to one of them from the chat id alone. Returning ``None`` forces
    manual review instead of silently attaching the input to the wrong order.
    """
    candidates = [
        item for item in orders.values()
        if isinstance(item, dict)
        and str(item.get("node_id")) == str(node_id)
        and item.get("status") in OPEN_STATUSES
    ]
    return candidates[0] if len(candidates) == 1 else None


def summarize_funpay_chat_diagnostics(timeline: dict, orders: dict, node_id: str) -> dict:
    """Build a read-only, URL-redacted summary of one live FunPay chat.

    The function never returns message text, attachment URLs, access tokens, or
    raw trade URLs. It is intended for an admin diagnostic command only.
    """
    if not isinstance(timeline, dict):
        raise ValueError("Invalid FunPay timeline.")
    orders = orders if isinstance(orders, dict) else {}
    latest = timeline.get("latest_message")
    latest_buyer = timeline.get("latest_buyer_message")

    if not isinstance(latest, dict):
        latest_summary = {
            "message_id": None,
            "author_id": None,
            "author_kind": "empty",
        }
    else:
        if latest.get("is_system"):
            author_kind = "system"
        elif latest.get("is_buyer"):
            author_kind = "buyer"
        elif latest.get("author_id") is None:
            author_kind = "unknown"
        else:
            author_kind = "other"
        latest_summary = {
            "message_id": latest.get("id"),
            "author_id": latest.get("author_id"),
            "author_kind": author_kind,
        }

    input_summary = {
        "message_id": None,
        "has_trade_url": False,
        "has_text_attachment": False,
    }
    if isinstance(latest_buyer, dict):
        fragment = str(latest_buyer.get("html") or "")
        text = str(latest_buyer.get("text") or "")
        input_summary = {
            "message_id": latest_buyer.get("id"),
            "has_trade_url": bool(
                extract_steam_trade_url(text) or extract_steam_trade_url(fragment)
            ),
            "has_text_attachment": bool(
                extract_text_attachment_href(
                    fragment,
                    f"https://funpay.com/chat/?node={node_id}",
                )
            ),
        }

    system_event_summaries = []
    for event in timeline.get("system_events", []):
        if not isinstance(event, dict):
            continue
        event_text = str(event.get("text") or "")
        order_number = extract_order_number(event_text)
        key = f"fp-order-{order_number}" if order_number else None
        record = orders.get(key) if key else None
        system_event_summaries.append({
            "message_id": event.get("id"),
            "order_number": order_number,
            "order_status": record.get("status") if isinstance(record, dict) else None,
            "order_node_matches": (
                str(record.get("node_id")) == str(node_id)
                if isinstance(record, dict) else False
            ),
            "author_id": event.get("author_id"),
        })

    chat_orders = [
        {
            "order_number": item.get("funpay_order_number") or item.get("key"),
            "status": item.get("status"),
            "sets_total": item.get("sets_total"),
            "has_reservation": isinstance(item.get("reservation"), dict),
        }
        for item in open_orders_for_chat(orders, node_id)
    ]

    return {
        "chat_id": str(node_id),
        "buyer_id": timeline.get("buyer_id"),
        "message_count": len(timeline.get("messages", [])),
        "latest": latest_summary,
        "latest_buyer_input": input_summary,
        "system_events": system_event_summaries,
        "open_orders": chat_orders,
    }


def mark_input_received(record: dict, input_kind: str) -> None:
    """Mark that input arrived without storing its sensitive contents."""
    # Repeated events must not overwrite the first input or move an order
    # backwards from review/delivered/cancelled to input_received.
    if record.get("status") not in {"awaiting_input", "reserved"}:
        return
    record["input_kind"] = input_kind
    record["input_received_at"] = int(time.time())
    record["updated_at"] = int(time.time())
    record["status"] = "input_received"


def prepare_seller_identity_correction(record: dict, history: dict, seller_id: str) -> dict:
    """Return a corrected copy; callers must persist under the ledger transaction lock.

    History must come from an authenticated FunPay request for this seller.
    Keep identity_review and the exact reservation until delivery reconciliation.
    """
    seller = str(seller_id)
    if not re.fullmatch(r"[0-9]{1,30}", seller) or int(seller) <= 0:
        raise FunPayOrderLedgerError("Invalid authenticated seller identity.")
    if record.get("status") != "identity_review" or str(record.get("buyer_id")) != seller:
        raise FunPayOrderLedgerError("Order is not a legacy seller identity conflict.")
    timeline = parse_funpay_history_payload(history, expected_chat_id=str(record["node_id"]), seller_id=seller)
    buyer = timeline["buyer_id"]
    if buyer is None or str(buyer) == seller:
        raise FunPayOrderLedgerError("Buyer identity is ambiguous.")
    events = [m for m in timeline["system_events"] if str(m["id"]) == str(record.get("payment_message_id"))]
    if len(events) != 1 or not record.get("funpay_order_number"):
        raise FunPayOrderLedgerError("Original payment evidence is missing.")
    event = events[0]
    if extract_order_number(event["text"]) != record["funpay_order_number"]:
        raise FunPayOrderLedgerError("Payment order number does not match.")
    profile_ids = set(re.findall(r'/users/([0-9]+)(?:/|[?\"\'])', html.unescape(event["html"])))
    if str(buyer) not in profile_ids or seller in profile_ids:
        raise FunPayOrderLedgerError("Payment buyer profile is not unambiguous.")
    corrected = copy.deepcopy(record)
    corrected["buyer_id"] = str(buyer)
    corrected["buyer_identity_conflict"] = False
    corrected["identity_correction"] = {
        "kind": "seller_id_saved_as_buyer",
        "previous_buyer_id": seller,
        "verified_buyer_id": str(buyer),
        "payment_message_id": str(event["id"]),
        "chat_id": str(record["node_id"]),
        "evidence_sha256": hashlib.sha256(event["html"].encode("utf-8")).hexdigest(),
        "corrected_at": int(time.time()),
        "delivery_reconciliation_required": True,
    }
    return corrected
