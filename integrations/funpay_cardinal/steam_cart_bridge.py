"""Optional, file-based FunPay Cardinal metadata bridge.

Install this module as a Cardinal plugin separately. It only writes a small
order/lot candidate event to the shared CARDBOT_DATA_DIR; it never performs delivery.
"""

from __future__ import annotations

import errno
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path

NAME = "Steam Cart order metadata bridge"
VERSION = "0.1.1"
DESCRIPTION = "Spools unverified FunPay order and lot candidates for local preview."
CREDITS = "Steam Cart Bot v2"
UUID = "26fd9029-d82e-451a-8ee1-402d4cb52313"
SETTINGS_PAGE = False
BIND_TO_DELETE = None

SCHEMA_VERSION = 1
MAX_EVENT_BYTES = 4096
ORDER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,24}$", re.ASCII)
LOT_ID_RE = re.compile(r"^[0-9]{1,32}$", re.ASCII)
_EVENT_FIELDS = frozenset({
    "schema_version", "order_id", "subcategory_id", "lot_id",
    "candidate_count", "created_at",
})
_EVENT_INTEGER_FIELDS = ("schema_version", "subcategory_id", "candidate_count", "created_at")
_STORE_SNAPSHOT_LOCK_NAME = ".cardbot-store-snapshot.lock"


def _acquire_store_snapshot_lock(data_dir):
    """Use the shared runtime lock without depending on the bot's import path.

    This plugin is copied as one standalone file into Cardinal's plugins folder.
    Keep the lock filename and OS locking semantics aligned with
    ``runtime.process_guards.acquire_store_snapshot_guard``.
    """
    root = Path(data_dir).resolve(strict=True)
    path = root / _STORE_SNAPSHOT_LOCK_NAME
    try:
        previous = path.lstat()
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(previous.st_mode) or (
            getattr(previous, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise OSError("store snapshot lock is not a regular file")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    stream = os.fdopen(os.open(path, flags, 0o600), "r+b", buffering=0)
    try:
        opened = os.fstat(stream.fileno())
        current = path.lstat()
        if not (
            stat.S_ISREG(current.st_mode)
            and not getattr(current, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and os.path.samestat(opened, current)
        ):
            raise OSError("store snapshot lock changed during open")
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        stream.close()
        if exc.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:
            return None
        raise
    except BaseException:
        stream.close()
        raise
    return stream


def _valid_id(value, pattern, label):
    value = str(value) if value is not None else ""
    if not pattern.fullmatch(value):
        raise ValueError(f"invalid {label}")
    if pattern is ORDER_ID_RE:
        return value.upper()
    if pattern is LOT_ID_RE:
        if int(value) <= 0:
            raise ValueError(f"invalid {label}")
        return str(int(value))
    return value


def _candidate_text(lot):
    parts = (getattr(lot, "server", None), getattr(lot, "side", None), getattr(lot, "description", None))
    return ", ".join(str(part).strip() for part in parts if part is not None and str(part).strip())


def unique_lot_match(order_description, candidates):
    """Return a lot ID only for one full composite-description match."""
    haystack = str(order_description or "").casefold()
    matches = []
    for candidate in candidates:
        phrase = _candidate_text(candidate)
        if phrase and phrase.casefold() in haystack:
            matches.append(candidate)
    if len(matches) != 1:
        return None, len(matches)
    try:
        lot_id = _valid_id(getattr(matches[0], "id", None), LOT_ID_RE, "lot id")
    except ValueError:
        return None, 1
    return lot_id, 1


def build_order_event(order_id, subcategory_id, lot_id, candidate_count, *, created_at=None):
    order_id = _valid_id(order_id, ORDER_ID_RE, "order id")
    for value in (subcategory_id, candidate_count):
        if isinstance(value, int) and not isinstance(value, bool):
            continue
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value):
            raise ValueError("invalid event values")
    try:
        subcategory_id = int(subcategory_id)
        candidate_count = int(candidate_count)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("invalid event values") from exc
    if subcategory_id < 0 or candidate_count < 0 or candidate_count > 10000:
        raise ValueError("invalid event values")
    if lot_id is not None:
        lot_id = _valid_id(lot_id, LOT_ID_RE, "lot id")
    if (candidate_count == 1) != (lot_id is not None):
        raise ValueError("lot id must exist only for a unique match")
    return {"schema_version": SCHEMA_VERSION, "order_id": order_id,
            "subcategory_id": subcategory_id, "lot_id": lot_id,
            "candidate_count": candidate_count,
            "created_at": int(time.time() if created_at is None else created_at)}


def write_order_event(inbox, event):
    inbox = Path(inbox)
    if (
        not isinstance(event, dict)
        or set(event) != _EVENT_FIELDS
        or any(type(event.get(field)) is not int for field in _EVENT_INTEGER_FIELDS)
        or event["schema_version"] != SCHEMA_VERSION
    ):
        raise ValueError("invalid event schema")
    validated = build_order_event(event.get("order_id"), event.get("subcategory_id"),
                                  event.get("lot_id"), event.get("candidate_count"),
                                  created_at=event.get("created_at"))
    if validated != event:
        raise ValueError("invalid event schema")
    inbox.mkdir(parents=True, exist_ok=True)
    target = inbox / f"{validated['order_id']}.json"
    payload = json.dumps(validated, sort_keys=True, separators=(",", ":"))
    if len(payload.encode("utf-8")) > MAX_EVENT_BYTES:
        raise ValueError("event file exceeds the supported size")
    fd, temp_name = tempfile.mkstemp(prefix=target.name + ".", suffix=".tmp", dir=inbox)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temp_name, target)
        except FileExistsError:
            existing = read_order_event(inbox, validated["order_id"])
            replay_fields = ("order_id", "subcategory_id", "lot_id", "candidate_count")
            if any(existing[field] != validated[field] for field in replay_fields):
                raise ValueError("conflicting replay for order")
        return target
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def read_order_event(inbox, order_id):
    order_id = _valid_id(order_id, ORDER_ID_RE, "order id")
    path = Path(inbox) / f"{order_id}.json"
    def unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate event field")
            result[key] = value
        return result
    with path.open("rb") as stream:
        contents = stream.read(MAX_EVENT_BYTES + 1)
    if len(contents) > MAX_EVENT_BYTES:
        raise ValueError("event file exceeds the supported size")
    event = json.loads(contents.decode("utf-8"), object_pairs_hook=unique_object)
    if (
        not isinstance(event, dict)
        or set(event) != _EVENT_FIELDS
        or any(type(event.get(field)) is not int for field in _EVENT_INTEGER_FIELDS)
        or event["schema_version"] != SCHEMA_VERSION
    ):
        raise ValueError("invalid event schema")
    expected = build_order_event(event.get("order_id"), event.get("subcategory_id"),
                                 event.get("lot_id"), event.get("candidate_count"),
                                 created_at=event.get("created_at"))
    if expected != event or event["order_id"] != order_id:
        raise ValueError("event path/payload mismatch")
    return event


def on_new_order(cardinal, event):
    """Spool order metadata; the Cardinal lot ID remains an unverified candidate."""
    order = getattr(event, "order", None)
    if order is None:
        raise ValueError("missing order")
    order_id = _valid_id(getattr(order, "id", None), ORDER_ID_RE, "order id")
    subcategory = getattr(order, "subcategory", None)
    subcategory_id = getattr(subcategory, "id", subcategory)
    raw_lot_id = getattr(event, "lot_id", None)
    lot_shortcut = getattr(event, "lot_shortcut", None)
    shortcut_lot_id = getattr(lot_shortcut, "id", None)
    try:
        explicit_ids = {
            _valid_id(value, LOT_ID_RE, "lot id")
            for value in (raw_lot_id, shortcut_lot_id) if value is not None
        }
    except ValueError:
        explicit_ids = set()
    lot_id, count = None, 0
    if len(explicit_ids) == 1:
        lots_by_category = cardinal.profile.get_sorted_lots(2)
        candidates = lots_by_category.get(subcategory, {}).values()
        candidate_lot_id, candidate_count = unique_lot_match(
            getattr(order, "description", ""), candidates
        )
        if candidate_count == 1 and candidate_lot_id in explicit_ids:
            lot_id, count = candidate_lot_id, 1
    data_dir = os.getenv("CARDBOT_DATA_DIR", "").strip()
    if not data_dir:
        raise ValueError("CARDBOT_DATA_DIR must be configured for the shared spool")
    root = Path(data_dir).expanduser().resolve()
    inbox = root / "funpay_cardinal_inbox"
    snapshot_lock = _acquire_store_snapshot_lock(root)
    if snapshot_lock is None:
        raise RuntimeError("Во время резервного копирования очередь событий FunPay временно недоступна.")
    with snapshot_lock:
        return write_order_event(inbox, build_order_event(order_id, subcategory_id, lot_id, count))


def _atomic_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, sort_keys=True, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def load_lot_mapping(path):
    path = Path(path)
    if not path.exists():
        return {"schema_version": SCHEMA_VERSION, "enabled": False, "lots": {}}
    config = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or set(config) != {"schema_version", "enabled", "lots"}:
        raise ValueError("invalid lot mapping schema")
    if config["schema_version"] != SCHEMA_VERSION or type(config["enabled"]) is not bool:
        raise ValueError("invalid lot mapping schema")
    if not isinstance(config["lots"], dict):
        raise ValueError("invalid lot mapping")
    normalized = {"schema_version": SCHEMA_VERSION, "enabled": False, "lots": {}}
    for lot_id, sets in config["lots"].items():
        normalized = set_lot_mapping(normalized, lot_id, sets)
    normalized["enabled"] = config["enabled"]
    if config["enabled"] and not normalized["lots"]:
        raise ValueError("cannot enable without lot mapping")
    return normalized


def save_lot_mapping(path, config):
    validated = load_lot_mapping(path) if Path(path).exists() else {"schema_version": SCHEMA_VERSION, "enabled": False, "lots": {}}
    if not isinstance(config, dict) or config.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("invalid lot mapping schema")
    validated = {"schema_version": SCHEMA_VERSION, "enabled": False, "lots": {}}
    for lot_id, sets in config.get("lots", {}).items():
        validated = set_lot_mapping(validated, lot_id, sets)
    validated["enabled"] = config.get("enabled") is True
    if config.get("enabled") not in (True, False) or (validated["enabled"] and not validated["lots"]):
        raise ValueError("cannot enable without lot mapping")
    _atomic_json(path, validated)


def set_lot_mapping(config, lot_id, sets_per_item):
    lot_id = _valid_id(lot_id, LOT_ID_RE, "lot id")
    if type(sets_per_item) is not int or sets_per_item not in (1, 5):
        raise ValueError("sets per lot must be 1 or 5")
    result = {"schema_version": SCHEMA_VERSION, "enabled": config.get("enabled") is True,
              "lots": dict(config.get("lots", {}))}
    result["lots"][lot_id] = sets_per_item
    return result


def set_mapping_enabled(config, enabled):
    if type(enabled) is not bool:
        raise ValueError("enabled must be boolean")
    result = {"schema_version": SCHEMA_VERSION, "enabled": False, "lots": dict(config.get("lots", {}))}
    for lot_id, sets in result["lots"].items():
        _valid_id(lot_id, LOT_ID_RE, "lot id")
        if type(sets) is not int or sets not in (1, 5):
            raise ValueError("invalid mapping")
    if enabled and not result["lots"]:
        raise ValueError("cannot enable without mapping")
    result["enabled"] = enabled
    return result


def mapped_sets_for_order(order_id, record, event, config):
    """Fail closed until FunPay supplies a verified order-to-lot identity.

    The bridge event's lot ID is derived from description matching and is only
    suitable for an explicitly unverified read-only preview. Retain this
    compatibility helper, but never let that candidate choose delivery size.
    """
    return None


def diagnose_catalog_mapping_for_order(order_id, record, event, products):
    """Return an unverified preview and a bounded reason. Never authorize delivery."""
    try:
        order_id = _valid_id(order_id, ORDER_ID_RE, "order id")
    except ValueError:
        return None, "order_mismatch"
    if not isinstance(record, dict) or not isinstance(event, dict):
        return None, "source_invalid"
    if (type(event.get("schema_version")) is not int
            or event.get("schema_version") != SCHEMA_VERSION
            or event.get("order_id") != order_id):
        return None, "source_invalid"
    if (type(event.get("candidate_count")) is not int
            or event.get("candidate_count") != 1
            or not event.get("lot_id")):
        return None, "lot_ambiguous"
    if str(record.get("funpay_order_number")) != order_id:
        return None, "order_mismatch"
    if record.get("status") not in {"awaiting_input", "input_received", "review"}:
        return None, "order_not_pending"
    if record.get("payment_terms_mismatch") is not None and record.get("payment_terms_mismatch") is not False:
        return None, "order_requires_review"
    if record.get("manual_review_reason") not in (None, "funpay_lot_unverified"):
        return None, "order_requires_review"
    if record.get("reservation") is not None or any(record.get(key) for key in (
        "offer_id", "steam_offer_id", "steam_trade_offer_id", "delivery_attempt_id"
    )):
        return None, "delivery_exists"
    sets_per_item = record.get("sets_per_item")
    if type(sets_per_item) is not int or sets_per_item not in (1, 5):
        return None, "quantity_invalid"
    try:
        lot_id = _valid_id(event["lot_id"], LOT_ID_RE, "lot id")
        matches = [product for product in products if getattr(product, "funpay_lot_id", None) == lot_id]
    except (KeyError, TypeError, ValueError):
        return None, "source_invalid"
    if not matches:
        return None, "product_missing"
    if len(matches) != 1:
        return None, "product_conflict"
    product = matches[0]
    product_sets = getattr(product, "funpay_sets_per_item", None)
    product_id = getattr(product, "product_id", None)
    if type(product_sets) is not int or product_sets != sets_per_item:
        return None, "quantity_mismatch"
    if not isinstance(product_id, str) or not product_id:
        return None, "product_invalid"
    return (product_id, product_sets), None


def preview_catalog_mapping_for_order(order_id, record, event, products):
    """Return a local product candidate without mutating or authorizing delivery."""
    candidate, _ = diagnose_catalog_mapping_for_order(order_id, record, event, products)
    return candidate


# FunPay Cardinal discovers event handlers by this conventional module global.
BIND_TO_NEW_ORDER = [on_new_order]
