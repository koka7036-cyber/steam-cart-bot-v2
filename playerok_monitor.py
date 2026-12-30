"""Optional read-only Playerok event monitor.

The upstream SDK is unofficial. This module imports it lazily and never performs
marketplace writes. In particular, it does not send messages, update deal states,
create/delete listings, or execute Steam trades.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import logging
import os
import random
import re
import threading
import time
from datetime import datetime
from _thread import RLock
from contextlib import nullcontext
from pathlib import Path
from typing import AbstractSet, Any, Callable, ContextManager
from urllib.parse import parse_qs, urlparse

from playerok_orders import (
    acknowledge_pending_event,
    event_spool_path_for_ledger,
    list_pending_events,
    load_orders,
    map_item_to_sets,
    normalize_platform_status,
    queue_pending_event,
    save_orders,
)


_TRADE_URL_RE = re.compile(
    r"https?://steamcommunity\.com/tradeoffer/new/\?[^\s<>\"'\\]+",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://[^\s<>]+", re.IGNORECASE)
_SECRET_RE = re.compile(
    r"\b(?:token|access_token|session|cookie|jwt)\s*[=:]\s*[^\s&<>]+",
    re.IGNORECASE,
)
_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36"
)
_PLAYEROK_READ_TIMEOUT_SECONDS = 20
_SYNC_PAGE_SIZE = 24
_SYNC_CURSOR_MAX_LENGTH = 4096
_SYNC_KNOWN_DEAL_STATUSES = {
    "PAID", "PENDING", "SENT", "CONFIRMED",
    "CONFIRMED_AUTOMATICALLY", "ROLLED_BACK",
}


def _callback_confirmed(result: Any) -> bool:
    """Подтвердить только явный успех или legacy-обработчик без результата."""
    return result is True or result is None


def _get(obj: Any, *names: str) -> Any:
    for name in names:
        try:
            value = getattr(obj, name, None)
        except Exception:
            value = None
        if value is not None:
            return value
    return None


def _listener_background_tasks(listener: Any) -> tuple[asyncio.Task, ...]:
    """Return the long-lived tasks exposed by the pinned PyPlayerokAPI listener."""
    task_refs = (
        _get(listener, "_forward_task"),
        _get(listener, "_dispatch_task"),
        _get(_get(listener, "_deal_watcher"), "_task"),
        _get(_get(listener, "_review_watcher"), "_task"),
        _get(_get(listener, "_websocket"), "_task"),
    )
    if any(not isinstance(task, asyncio.Task) for task in task_refs):
        # PyPlayerokAPI==1.1.5 has no public health API. A changed SDK task
        # layout must stop the monitor until its contract is reviewed.
        raise RuntimeError("PlayerokListenerTaskContractInvalid")
    return task_refs


def _safe_label(value: Any, limit: int = 140) -> str | None:
    if value is None:
        return None
    result = str(value)
    # Listing names are untrusted metadata; do not pass embedded URLs/tokens
    # into the event callback or persist them in the local order ledger.
    result = _URL_RE.sub("[URL скрыта]", result)
    result = _SECRET_RE.sub("[секрет скрыт]", result)
    result = " ".join(result.split()).strip()
    return result[:limit] or None


def _safe_sync_id(value: Any) -> str | None:
    """Строго нормализовать внешний ID по тем же границам, что и callback."""
    if isinstance(value, bool) or not isinstance(value, (str, int)) or not value:
        return None
    deal_id = str(value)
    if (
        len(deal_id) > 128
        or deal_id != deal_id.strip()
        or deal_id.lower() in {"none", "null"}
        or _URL_RE.search(deal_id)
        or _SECRET_RE.search(deal_id)
        or any(
            ord(char) < 32
            or 0x7F <= ord(char) <= 0x9F
            or char in "\u2028\u2029"
            or 0xD800 <= ord(char) <= 0xDFFF
            for char in deal_id
        )
    ):
        return None
    return deal_id


def _has_trade_url(text: str) -> bool:
    candidates = set()
    for candidate in _TRADE_URL_RE.findall(html.unescape(text)):
        candidate = candidate.rstrip(".,;:!?)]}\"'")
        parsed = urlparse(candidate)
        query = parse_qs(parsed.query)
        partners = query.get("partner", [])
        tokens = query.get("token", [])
        if (
            parsed.scheme.lower() == "https"
            and parsed.hostname == "steamcommunity.com"
            and parsed.path.rstrip("/") == "/tradeoffer/new"
            and len(partners) == 1 and partners[0].isascii() and partners[0].isdigit()
            and len(tokens) == 1 and tokens[0]
        ):
            candidates.add(candidate)
    return len(candidates) == 1



class PlayerokMonitor:
    """Runs an opt-in, read-only event listener on its own asyncio thread."""

    def __init__(
        self,
        *,
        token: str | None,
        key_auth: bool = False,
        user_agent: str | None = None,
        one_set_item_id: str | None = None,
        five_set_item_id: str | None = None,
        on_event: Callable[[dict], bool | None] | None = None,
        on_status: Callable[[dict], None] | None = None,
        recovery_ledger: tuple[str | os.PathLike[str], RLock] | None = None,
        recovery_operation: Callable[[], ContextManager[None]] = nullcontext,
    ) -> None:
        self._token = (token or "").strip()
        self._key_auth = key_auth
        self._user_agent = (user_agent or _DEFAULT_USER_AGENT).strip()
        self.one_set_item_id = (one_set_item_id or "").strip()
        self.five_set_item_id = (five_set_item_id or "").strip()
        self._on_event = on_event or (lambda _event: None)
        self._on_status = on_status or (lambda _status: None)
        self._recovery_ledger = recovery_ledger
        self._recovery_operation = recovery_operation
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._task: asyncio.Task | None = None
        self._stop_requested = threading.Event()
        self._state = {
            "state": "not_configured" if not self._token else "stopped",
            "username": None,
            "last_event_at": None,
            "last_sync_at": None,
            "last_sync_count": 0,
            "last_sync_error": None,
            "last_error": None,
        }

    def status(self) -> dict:
        with self._lock:
            state = dict(self._state)
        state["configured"] = bool(self._token)
        state["auth_mode"] = "api_key" if self._key_auth else "legacy"
        state["one_set_mapping_ready"] = bool(self.one_set_item_id)
        state["five_set_mapping_ready"] = bool(self.five_set_item_id)
        state["mappings_distinct"] = bool(
            self.one_set_item_id
            and self.five_set_item_id
            and self.one_set_item_id != self.five_set_item_id
        )
        state["auto_delivery"] = False
        return state

    def _set_status(self, state: str, *, username: str | None = None, error: str | None = None) -> None:
        with self._lock:
            previous = dict(self._state)
            self._state["state"] = state
            if username is not None:
                self._state["username"] = _safe_label(username, 80)
            self._state["last_error"] = error
            current = dict(self._state)
        if previous != current:
            try:
                self._on_status(current)
            except Exception:
                logging.exception("Не удалось обработать уведомление о состоянии Playerok")

    async def _deliver_event(self, event: dict) -> bool:
        """Persist a redacted event before applying it through the legacy handler."""
        event_id = None
        if self._recovery_ledger is not None:
            path, lock = self._recovery_ledger
            spool_path = event_spool_path_for_ledger(path)
            with self._recovery_operation(), lock:
                event_id = queue_pending_event(event, spool_path)
        result = await asyncio.to_thread(self._on_event, event)
        if not _callback_confirmed(result):
            return False
        if event_id is not None:
            path, lock = self._recovery_ledger
            with self._recovery_operation(), lock:
                # Another identical callback may already have acknowledged it.
                acknowledge_pending_event(event_id, event_spool_path_for_ledger(path))
        return True

    async def _replay_pending_events(self) -> str | None:
        if self._recovery_ledger is None:
            return None
        path, lock = self._recovery_ledger
        spool_path = event_spool_path_for_ledger(path)
        try:
            with lock:
                pending = list_pending_events(spool_path)
        except Exception as exc:
            return type(exc).__name__
        for event_id, event in pending:
            try:
                result = await asyncio.to_thread(self._on_event, event)
                if not _callback_confirmed(result):
                    return "PendingEventProcessingFailed"
                with self._recovery_operation(), lock:
                    if not acknowledge_pending_event(event_id, spool_path):
                        return "PendingEventAcknowledgementFailed"
            except Exception as exc:
                return type(exc).__name__
        return None

    def start(self) -> bool:
        if not self._token:
            self._set_status("not_configured")
            return False
        with self._lock:
            if self._thread and self._thread.is_alive():
                return not self._stop_requested.is_set()
            self._stop_requested.clear()
            self._thread = threading.Thread(
                target=self._thread_main,
                name="PlayerokReadOnlyMonitor",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self, timeout: float = 10.0) -> bool:
        """Stop the listener on its event loop and wait for its thread to exit."""
        with self._lock:
            thread = self._thread
            if thread is None or not thread.is_alive():
                return True
            cancel_task = not self._stop_requested.is_set()
            self._stop_requested.set()
            loop = self._loop
            task = self._task

        if (
            cancel_task
            and loop is not None
            and loop.is_running()
            and task is not None
            and not task.done()
        ):
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                pass
        if thread is threading.current_thread():
            return False
        thread.join(timeout=max(0.0, float(timeout)))
        return not thread.is_alive()

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run())
        except asyncio.CancelledError:
            if self._stop_requested.is_set():
                self._set_status("stopped")
            else:
                self._set_status("error", error="CancelledError")
        except Exception as exc:
            # Do not log the SDK exception text; it can contain request headers
            # or session data. The exception type is enough for initial diagnosis.
            self._set_status("error", error=type(exc).__name__)
            logging.error("Монитор Playerok остановлен (%s)", type(exc).__name__)
        finally:
            with self._lock:
                self._thread = None
                self._loop = None
                self._task = None

    async def _recover_known_deals(self, account: Any, blocked_ids: set[str]) -> str | None:
        if self._recovery_ledger is None:
            return None
        ledger_path, lock = self._recovery_ledger
        path = Path(ledger_path)
        try:
            with lock:
                snapshots = [
                    record for record in load_orders(path, migrate=False)["orders"].values()
                    if record.get("core_snapshot_sync_pending") is True or (
                        record["platform_status"] in {"paid", "pending"}
                        and record["fulfillment_status"] in {"awaiting_trade_url", "needs_review", "manual_review"}
                    ) or (
                        record["platform_status"] == "sent"
                        and record["fulfillment_status"] in {"sent", "needs_review", "manual_review"}
                    )
                ]
        except (OSError, ValueError):
            return "RecoveryLedgerReadFailed"

        get_deal = getattr(account, "get_deal", None)
        if snapshots and not callable(get_deal):
            blocked_ids.update(snapshot["deal_id"] for snapshot in snapshots)
            return "RecoveryLookupUnavailable"
        issue = "RecoveryDealLimitReached" if len(snapshots) > 10 else None
        candidates = random.sample(snapshots, 10) if len(snapshots) > 10 else snapshots
        for snapshot in candidates:
            deal_id = snapshot["deal_id"]
            # Only a valid no-op or a successful write permits the list fallback.
            blocked_ids.add(deal_id)
            if snapshot.get("core_snapshot_sync_pending") is True:
                relay_error = self._relay_recovered_snapshot(snapshot, path, lock)
                if relay_error is not None:
                    issue = relay_error
                    continue
                blocked_ids.discard(deal_id)
                continue
            try:
                with lock:
                    before_get = path.stat()
            except OSError:
                return "RecoveryLedgerReadFailed"
            # The SDK can raise a plain Exception on transport failure. Keep that
            # outcome local to the GET and never expose its exception text.
            (deal,) = await asyncio.gather(
                asyncio.wait_for(get_deal(deal_id), timeout=3), return_exceptions=True,
            )
            if isinstance(deal, asyncio.CancelledError):
                raise deal
            if isinstance(deal, Exception):
                issue = "RecoveryLookupFailed"
                continue
            direction = _get(deal, "direction")
            item_id = _get(_get(deal, "item"), "id")
            if (
                _get(deal, "id") != deal_id
                or getattr(direction, "name", direction) != "OUT"
                or (snapshot["item_id"] and item_id is not None and item_id != snapshot["item_id"])
            ):
                issue = "RecoveryDealNeedsReview"
                continue

            status = _get(deal, "status")
            name = getattr(status, "name", status)
            target = normalize_platform_status(name)
            logs = _get(deal, "logs")
            has_problem = _get(deal, "has_problem")
            if (
                not isinstance(name, str)
                or name not in {"PAID", "PENDING", "SENT", "CONFIRMED", "CONFIRMED_AUTOMATICALLY", "ROLLED_BACK"}
                or (has_problem is not None and has_problem is not False)
                or (logs is not None and not isinstance(logs, list))
                or any(
                    (event := getattr(raw_event, "name", raw_event)) not in (
                        "PAID", "SENT", "DEAL_CONFIRMED", "DEAL_ROLLED_BACK",
                    )
                    or (event == "SENT" and target == "pending")
                    or (event in ("DEAL_CONFIRMED", "DEAL_ROLLED_BACK") and normalize_platform_status(event) != target)
                    for raw_event in (_get(log, "event") for log in (logs or []))
                )
            ):
                issue = "RecoveryDealNeedsReview"
                continue

            previous = snapshot["platform_status"]
            if previous == "sent" and target in {"paid", "pending"}:
                issue = "RecoveryDealNeedsReview"
                continue
            if target == previous or target in {"paid", "pending"}:
                blocked_ids.discard(deal_id)
                continue

            try:
                with self._recovery_operation(), lock:
                    ledger = load_orders(path, migrate=False)
                    current = ledger["orders"].get(deal_id)
                    after_get = path.stat()
                    if (
                        current is None or current != snapshot
                        or not os.path.samestat(before_get, after_get)
                        or before_get.st_mtime_ns != after_get.st_mtime_ns
                    ):
                        issue = "RecoveryRecordChanged"
                        continue
                    current["platform_status"] = target
                    if current["fulfillment_status"] not in {"needs_review", "manual_review"}:
                        current["fulfillment_status"] = target
                    current["updated_at"] = int(time.time())
                    current["core_snapshot_sync_pending"] = True
                    save_orders(ledger, path)
                    recovered_snapshot = dict(current)
            except (OSError, ValueError):
                return "RecoveryLedgerUpdateFailed"
            relay_error = self._relay_recovered_snapshot(recovered_snapshot, path, lock)
            if relay_error is not None:
                issue = relay_error
                continue
            blocked_ids.discard(deal_id)
        return issue

    def _relay_recovered_snapshot(self, snapshot: dict, path: Path, lock: RLock) -> str | None:
        """Durably relay a recovered status into the core before clearing its outbox marker."""
        event = {
            "event_type": "DEAL_STATUS_CHANGED",
            "deal_id": snapshot["deal_id"],
            "status": snapshot["platform_status"],
            "item_id": snapshot.get("item_id"),
            "sets": snapshot.get("sets"),
            "is_recovery_sync": True,
        }
        try:
            if not _callback_confirmed(self._on_event(event)):
                return "RecoveryEventProcessingFailed"
        except Exception:
            return "RecoveryEventProcessingFailed"

        try:
            with self._recovery_operation(), lock:
                ledger = load_orders(path, migrate=False)
                current = ledger["orders"].get(snapshot["deal_id"])
                if (
                    not isinstance(current, dict)
                    or current.get("core_snapshot_sync_pending") is not True
                    or current.get("platform_status") != snapshot.get("platform_status")
                    or current.get("item_id") != snapshot.get("item_id")
                    or current.get("sets") != snapshot.get("sets")
                ):
                    return "RecoveryRecordChanged"
                current["core_snapshot_sync_pending"] = False
                current["updated_at"] = int(time.time())
                save_orders(ledger, path)
        except (OSError, ValueError):
            return "RecoveryLedgerUpdateFailed"
        return None

    async def _sync_open_deals(
        self, account: Any, blocked_ids: AbstractSet[str] = frozenset(),
    ) -> tuple[int, str | None]:
        """Reconcile known seller deal statuses without marketplace writes."""
        try:
            from PyPlayerokAPI.types.enums import ItemDealDirections
        except ImportError:
            return 0, "DealStatusTypesUnavailable"

        seen_ids = set()
        снимки_сделок = {}
        seen_cursors = set()
        scanned = 0
        cursor = None
        expected_total = None
        try:
            while True:
                page = await asyncio.wait_for(
                    account.get_deals(
                        count=_SYNC_PAGE_SIZE,
                        # Include terminal statuses so missed callbacks do not
                        # leave old deals absent from the local ledger.
                        statuses=None,
                        direction=ItemDealDirections.OUT,
                        after_cursor=cursor,
                    ),
                    timeout=_PLAYEROK_READ_TIMEOUT_SECONDS,
                )
                deals = _get(page, "deals")
                if not isinstance(deals, list) or len(deals) > _SYNC_PAGE_SIZE:
                    return scanned, "IncompleteDealPage"
                page_total = _get(page, "total_count", "totalCount")
                if (
                    isinstance(page_total, bool)
                    or not isinstance(page_total, int)
                    or page_total < 0
                ):
                    return scanned, "IncompleteDealCount"
                # PyPlayerokAPI 1.1.5 models total_count as a required integer.
                # Do not claim a complete reconciliation when an SDK/API payload
                # fails to provide the count used to verify the cursor walk.
                if expected_total is None:
                    expected_total = page_total
                elif expected_total != page_total:
                    return scanned, "InconsistentDealCount"
                missing_id = False
                for deal in deals:
                    deal_id = _safe_sync_id(_get(deal, "id"))
                    if deal_id is None:
                        missing_id = True
                        continue
                    direction = _get(deal, "direction")
                    direction = getattr(direction, "name", direction)
                    raw_status = _get(deal, "status")
                    raw_status = getattr(raw_status, "name", raw_status)
                    if direction != "OUT" or raw_status not in _SYNC_KNOWN_DEAL_STATUSES:
                        return scanned, "UnexpectedDealInSync"
                    item = _get(deal, "item")
                    chat = _get(deal, "chat")
                    raw_item_id = _get(item, "id")
                    raw_chat_id = _get(chat, "id")
                    item_id = _safe_sync_id(raw_item_id) if raw_item_id is not None else None
                    нормализованный_chat_id = (
                        _safe_sync_id(raw_chat_id) if raw_chat_id is not None else None
                    )
                    if (
                        raw_item_id is not None and item_id is None
                    ) or (
                        raw_chat_id is not None and нормализованный_chat_id is None
                    ):
                        missing_id = True
                        continue
                    нормализованный_item_id = item_id
                    item_name = _safe_label(_get(item, "name") or _get(item, "title"))
                    снимок_сделки = (
                        normalize_platform_status(raw_status),
                        нормализованный_item_id,
                        item_name,
                        нормализованный_chat_id,
                        map_item_to_sets(item_id, self.one_set_item_id, self.five_set_item_id),
                    )
                    if deal_id in seen_ids:
                        if снимки_сделок[deal_id] != снимок_сделки:
                            return scanned, "ConflictingDuplicateDeal"
                        continue
                    seen_ids.add(deal_id)
                    снимки_сделок[deal_id] = снимок_сделки
                    if expected_total is not None and len(seen_ids) > expected_total:
                        return scanned, "IncompleteDealCount"
                    if deal_id in blocked_ids:
                        continue
                    payload = {
                        "event_type": "INITIAL_SYNC",
                        "deal_id": deal_id,
                        "status": снимок_сделки[0],
                        "item_id": нормализованный_item_id,
                        "item_name": item_name,
                        "chat_id": нормализованный_chat_id,
                        "sets": снимок_сделки[4],
                        "has_trade_url": False,
                        "is_initial_sync": True,
                        "seen_at": int(time.time()),
                    }
                    # The callback stores only safe fields and deduplicates by deal ID.
                    if not await self._deliver_event(payload):
                        return scanned, "EventProcessingFailed"
                    scanned += 1

                if missing_id:
                    return scanned, "IncompleteDealPage"
                page_info = _get(page, "page_info", "pageInfo")
                has_next = _get(page_info, "has_next_page", "hasNextPage")
                if not isinstance(has_next, bool):
                    return scanned, "IncompleteDealPage"
                if not has_next:
                    if expected_total is not None and len(seen_ids) != expected_total:
                        return scanned, "IncompleteDealCount"
                    return scanned, None
                next_cursor = _get(page_info, "end_cursor", "endCursor")
                if (
                    not isinstance(next_cursor, str)
                    or not next_cursor
                    or len(next_cursor) > _SYNC_CURSOR_MAX_LENGTH
                    or next_cursor == cursor
                    or next_cursor in seen_cursors
                ):
                    return scanned, "IncompletePagination"
                if not deals:
                    return scanned, "IncompleteDealPage"
                if expected_total is not None and len(seen_ids) >= expected_total:
                    return scanned, "IncompleteDealCount"
                seen_cursors.add(next_cursor)
                cursor = next_cursor
        except Exception as exc:
            # Report incomplete reconciliation; _run() must stop before listener.start().
            return scanned, type(exc).__name__

    async def _poll_key_deals(self, account, seen, initial):
        """Полная проверенная страница снимка до передачи изменений ядру."""
        from PyPlayerokAPI.types.enums import ItemDealDirections
        cursor, total, snapshots, cursors = None, None, {}, set()
        for _ in range(100):
            page = await account.get_deals(count=_SYNC_PAGE_SIZE, direction=ItemDealDirections.OUT,
                                           statuses=None, after_cursor=cursor)
            if total is None:
                total = page.total_count
            if type(total) is not int or total < 0 or page.total_count != total:
                raise RuntimeError("IncompleteDealCount")
            for deal in page.deals:
                identity = _safe_sync_id(deal.id)
                status = getattr(deal.status, "name", None)
                item_id = _safe_sync_id(_get(deal.item, "id"))
                if (not identity or identity in snapshots or not item_id
                        or getattr(deal.direction, "name", None) != "OUT"
                        or status not in _SYNC_KNOWN_DEAL_STATUSES
                        or type(_get(deal, "has_problem")) is not bool):
                    raise RuntimeError("UnexpectedDealInSync")
                # Спор имеет приоритет над статусом оплаты, даже если статус не изменился.
                if deal.has_problem:
                    status = "HAS_PROBLEM"
                snapshots[identity] = (status, item_id, _safe_label(_get(deal.item, "name")),
                                       _safe_sync_id(_get(deal.chat, "id")))
            more = page.page_info.has_next_page
            if type(more) is not bool:
                raise RuntimeError("IncompleteDealPage")
            if not more:
                if len(snapshots) != total:
                    raise RuntimeError("IncompleteDealCount")
                break
            following = page.page_info.end_cursor
            if not page.deals or not isinstance(following, str) or not following or following in cursors:
                raise RuntimeError("IncompletePagination")
            cursors.add(following)
            cursor = following
        else:
            raise RuntimeError("DealPageLimitReached")
        for identity in set(seen) - set(snapshots):
            del seen[identity]
        for identity, snapshot in snapshots.items():
            if seen.get(identity) == snapshot:
                continue
            status, item_id, name, chat_id = snapshot
            resolved = (not initial and seen.get(identity, (None,))[0] == "HAS_PROBLEM"
                        and status in {"PAID", "PENDING", "AWAITING_SEND"})
            event = {
                "event_type": "INITIAL_SYNC" if initial else (
                    "DEAL_HAS_PROBLEM" if status == "HAS_PROBLEM" else
                    "DEAL_PROBLEM_RESOLVED" if resolved else "DEAL_STATUS_CHANGED"),
                "deal_id": identity, "status": "problem_resolved" if resolved else normalize_platform_status(status),
                "item_id": item_id, "item_name": name, "chat_id": chat_id,
                "sets": map_item_to_sets(item_id, self.one_set_item_id, self.five_set_item_id),
                "has_trade_url": False, "is_initial_sync": initial, "seen_at": int(time.time()),
            }
            if not await self._deliver_event(event):
                raise RuntimeError("EventProcessingFailed")
            seen[identity] = snapshot
        return len(snapshots)

    async def _poll_key_messages(self, account, snapshots, owner_id):
        """Читаем новые сообщения только для однозначно связанной оплаченной сделки."""
        active = {}
        for deal_id, (status, item_id, name, chat_id) in snapshots.items():
            if status != "PAID" or not chat_id:
                continue
            if chat_id in active:
                raise RuntimeError("AmbiguousDealChat")
            active[chat_id] = (deal_id, item_id, name)
        if len(active) > 100:
            raise RuntimeError("ChatReviewLimitReached")
        for chat_id in set(self._key_chat_seen) - set(active):
            del self._key_chat_seen[chat_id]
        for chat_id, (deal_id, item_id, name) in active.items():
            page = await account.get_chat_messages(chat_id, count=24)
            rows, ids = [], set()
            for message in page.messages:
                identity = _safe_sync_id(message.id)
                try:
                    date = datetime.fromisoformat(message.created_at.replace("Z", "+00:00"))
                    if date.tzinfo is None:
                        raise ValueError()
                    stamp = date.timestamp()
                except (AttributeError, TypeError, ValueError, OverflowError):
                    raise RuntimeError("IncompleteChatHistory") from None
                if message.chat_id != chat_id or not identity or identity in ids:
                    raise RuntimeError("IncompleteChatHistory")
                ids.add(identity)
                rows.append((stamp, identity, message))
            previous = self._key_chat_seen.get(chat_id)
            if previous is not None:
                old_ids, watermark = previous
                if old_ids and not ids.intersection(old_ids):
                    raise RuntimeError("ChatHistoryNeedsReview")
                for stamp, identity, message in sorted(rows, key=lambda row: (row[0], row[1])):
                    sender = _safe_sync_id(_get(message.user, "id"))
                    if (identity in old_ids or stamp < watermark or not sender or sender == owner_id
                            or any(_get(message, field) is not None
                                   for field in ("event", "event_by_user", "event_to_user"))):
                        continue
                    event = {
                        "event_type": "NEW_MESSAGE", "deal_id": deal_id, "status": "paid",
                        "item_id": item_id, "item_name": name, "chat_id": chat_id,
                        "sets": map_item_to_sets(item_id, self.one_set_item_id, self.five_set_item_id),
                        "has_trade_url": _has_trade_url(str(message.text or "")),
                        "message_id_digest": hashlib.sha256(identity.encode("utf-8")).hexdigest(),
                        "seen_at": int(time.time()),
                    }
                    if not await self._deliver_event(event):
                        raise RuntimeError("EventProcessingFailed")
            latest = max((row[0] for row in rows), default=previous[1] if previous else 0)
            self._key_chat_seen[chat_id] = (ids, latest)

    async def _run_key(self):
        from services.playerok_key_client import PlayerokAccessError, PlayerokKeyClient
        try:
            account = PlayerokKeyClient(self._token)
        except ImportError:
            self._set_status("missing_dependency", error="PlayerokKeySdkNotInstalled")
            return
        seen, initial, failures = {}, True, 0
        self._key_chat_seen = {}
        try:
            while True:
                try:
                    profile = await account.get_me()
                    break
                except PlayerokAccessError as exc:
                    if "отозван" in exc.code or "запретил" in exc.code:
                        raise
                    failures += 1
                    self._set_status("error", error=exc.code)
                    await asyncio.sleep(exc.retry_after or min(300, 15 * 2 ** min(failures - 1, 4)))
            failures = 0
            blocked = set()
            recovery_error = await self._recover_known_deals(account, blocked)
            if recovery_error or blocked:
                raise RuntimeError("RecoveryNeedsReview")
            while not self._stop_requested.is_set():
                try:
                    count = await self._poll_key_deals(account, seen, initial)
                    await self._poll_key_messages(account, seen, profile.id)
                    initial, failures = False, 0
                    with self._lock:
                        self._state.update(last_sync_at=int(time.time()), last_sync_count=count,
                                           last_sync_error=None)
                    self._set_status("listening", username=profile.username)
                    delay = 60
                except PlayerokAccessError as exc:
                    if "отозван" in exc.code or "запретил" in exc.code:
                        self._set_status("error", error=exc.code)
                        return
                    failures += 1
                    self._set_status("error", error=exc.code)
                    delay = exc.retry_after or min(300, 15 * 2 ** min(failures - 1, 4))
                except Exception as exc:
                    failures += 1
                    self._set_status("error", error=type(exc).__name__)
                    delay = min(300, 15 * 2 ** min(failures - 1, 4))
                await asyncio.sleep(delay)
        except PlayerokAccessError as exc:
            self._set_status("error", error=exc.code)
        finally:
            await account.close()
            if self._stop_requested.is_set():
                self._set_status("stopped")

    async def _run(self) -> None:
        with self._lock:
            self._loop = asyncio.get_running_loop()
            self._task = asyncio.current_task()
        if self._stop_requested.is_set():
            self._set_status("stopped")
            return
        self._set_status("connecting")
        spool_error = await self._replay_pending_events()
        if spool_error is not None:
            with self._lock:
                self._state["last_sync_error"] = spool_error
            self._set_status("error", error=spool_error)
            return

        if self._key_auth:
            await self._run_key()
            return

        try:
            from PyPlayerokAPI.account import AccountClient
            from PyPlayerokAPI.stream import PlayerokAccountListener
        except ImportError:
            self._set_status("missing_dependency", error="OptionalSdkNotInstalled")
            return

        account = AccountClient(token=self._token, user_agent=self._user_agent)
        profile = await asyncio.wait_for(
            account.me,
            timeout=_PLAYEROK_READ_TIMEOUT_SECONDS,
        )
        username = _get(profile, "username")
        account_id = _safe_sync_id(_get(profile, "id"))
        if not username:
            raise RuntimeError("Playerok account profile unavailable")

        blocked_ids: set[str] = set()
        recovery_error = await self._recover_known_deals(account, blocked_ids)
        try:
            sync_count, sync_error = await self._sync_open_deals(account, blocked_ids)
        except Exception as exc:
            sync_count, sync_error = 0, type(exc).__name__
        sync_error_text = ", ".join(filter(None, (recovery_error, sync_error))) or None
        with self._lock:
            self._state["last_sync_at"] = int(time.time())
            self._state["last_sync_count"] = sync_count
            self._state["last_sync_error"] = sync_error_text

        # Do not accept live events while startup reconciliation is incomplete.
        # The ledger may be missing an existing paid/pending deal, so continuing
        # would weaken restart safety and could create an unsafe partial view.
        if sync_error_text is not None:
            self._set_status("error", error=sync_error_text)
            return

        listener = PlayerokAccountListener(account)
        # SDK 1.1.5 exposes its router as _router (some releases/documentation
        # expose router publicly). Prefer public API if present, then fall back.
        router = getattr(listener, "router", None) or getattr(listener, "_router", None)
        if router is None:
            raise RuntimeError("Playerok listener has no supported event router")

        async def publish(event_type: str, event: Any, event_account: Any = None) -> None:
            deal = _get(event, "deal")
            chat = _get(event, "chat")
            message = _get(event, "message")
            if deal is None and message is not None:
                deal = _get(message, "deal")

            sender = _get(message, "user")
            sender_id = _safe_sync_id(_get(sender, "id"))
            if event_type == "NEW_MESSAGE" and account_id is not None and sender_id == account_id:
                return

            # Only a boolean leaves this adapter; raw message text and the URL/token
            # are never passed to callbacks or written to logs.
            message_text = _get(message, "text") or ""
            has_trade_url = (
                event_type == "NEW_MESSAGE"
                and _has_trade_url(str(message_text))
            )
            if event_type == "NEW_MESSAGE" and (account_id is None or sender_id is None):
                # Без обеих идентичностей сообщение нельзя считать вводом
                # покупателя: этот маркер меняет состояние заказа.
                has_trade_url = False
            deal_id = _get(deal, "id")
            if not deal_id and event_type != "NEW_MESSAGE":
                return
            item = _get(deal, "item")
            raw_status = _get(deal, "status")
            status = normalize_platform_status(raw_status)
            if status == "unknown":
                status = normalize_platform_status(event_type)
            item_id = _get(item, "id") or _get(deal, "item_id")
            item_name = _safe_label(_get(item, "name") or _get(item, "title"))
            chat_id = _get(chat, "id") or _get(_get(deal, "chat"), "id") or _get(_get(message, "chat"), "id")
            sets = map_item_to_sets(item_id, self.one_set_item_id, self.five_set_item_id)
            message_id = _safe_sync_id(_get(message, "id")) if event_type == "NEW_MESSAGE" else None
            payload = {
                "event_type": event_type,
                "deal_id": str(deal_id) if deal_id else None,
                "status": status,
                "item_id": str(item_id) if item_id else None,
                "item_name": item_name,
                "chat_id": str(chat_id) if chat_id else None,
                "sets": sets,
                "has_trade_url": has_trade_url,
                "seen_at": int(time.time()),
            }
            if message_id is not None:
                # Persist only a digest so repeated delivery of the same chat
                # message stays idempotent without retaining its raw ID.
                payload["message_id_digest"] = hashlib.sha256(message_id.encode("utf-8")).hexdigest()
            delivered = await self._deliver_event(payload)
            if not delivered:
                # A failed ledger write must stop the listener rather than
                # acknowledging an event that was not durably recorded.
                raise RuntimeError("EventProcessingFailed")
            with self._lock:
                self._state["last_event_at"] = payload["seen_at"]

        event_routes = (
            ("on_item_paid", "ITEM_PAID"),
            ("on_new_deal", "NEW_DEAL"),
            ("on_new_message", "NEW_MESSAGE"),
            ("on_item_sent", "ITEM_SENT"),
            ("on_deal_confirmed", "DEAL_CONFIRMED"),
            ("on_deal_confirmed_automatically", "DEAL_CONFIRMED_AUTOMATICALLY"),
            ("on_deal_rolled_back", "DEAL_ROLLED_BACK"),
            ("on_deal_has_problem", "DEAL_HAS_PROBLEM"),
            ("on_deal_problem_resolved", "DEAL_PROBLEM_RESOLVED"),
            ("on_deal_status_changed", "DEAL_STATUS_CHANGED"),
        )
        installed = 0
        for method_name, event_type in event_routes:
            register = getattr(router, method_name, None)
            if not callable(register):
                continue

            def decorate(callback, route_name=event_type):
                return register()(callback)

            async def handler(event_account, event, route_name=event_type):
                await publish(route_name, event, event_account)

            decorate(handler)
            installed += 1

        if installed == 0:
            raise RuntimeError("Playerok listener exposes no supported event routes")

        await self._serve_listener(listener, str(username))

    async def _serve_listener(self, listener: Any, username: str) -> None:
        """Keep the SDK listener alive and always close its async resources."""
        try:
            # The SDK start() is async and must be awaited inside this loop.
            await listener.start()
            tasks = _listener_background_tasks(listener)
            self._set_status("listening", username=username)
            # The pinned SDK owns reconnects, but exposes no public worker
            # health API. Stop the adapter if any required worker ends.
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if not self._stop_requested.is_set():
                for task in done:
                    if not task.cancelled():
                        # Retrieve the exception without logging untrusted SDK
                        # text, which may contain session or request details.
                        task.exception()
                raise RuntimeError("PlayerokListenerWorkerStopped")
        finally:
            await listener.stop()
            if self._stop_requested.is_set():
                self._set_status("stopped")


def monitor_enabled_from_environment() -> bool:
    from services.playerok_credentials import playerok_настроен
    return playerok_настроен()
