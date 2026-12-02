"""Optional read-only Playerok event monitor.

The upstream SDK is unofficial. This module imports it lazily and never performs
marketplace writes. In particular, it does not send messages, update deal states,
create/delete listings, or execute Steam trades.
"""
from __future__ import annotations

import asyncio
import html
import inspect
import logging
import os
import re
import threading
import time
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from playerok_orders import _safe_id, map_item_to_sets, normalize_platform_status
from operation_guard import OperationBlockedError, require_production_operation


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
_SYNC_INTERVAL_SECONDS = 300
_SYNC_TIMEOUT_SECONDS = 60
_SYNC_PAGE_SIZE = 24
_SYNC_CURSOR_MAX_LENGTH = 4096
_LISTENER_CHECK_SECONDS = 30
_RECONNECT_INITIAL_DELAY_SECONDS = 5
_RECONNECT_MAX_DELAY_SECONDS = 300
_RECONNECT_RESET_AFTER_SECONDS = 300


class PlayerokListenerStopped(RuntimeError):
    """The SDK stopped one of its event-processing tasks."""


def _is_playerok_auth_error(error: Exception) -> bool:
    error_type = type(error)
    return (
        error_type.__name__ == "UnauthorizedError"
        and error_type.__module__ == "PyPlayerokAPI.types.exceptions"
    )


def _check_listener_tasks(listener: Any) -> None:
    tasks = [
        _get(listener, "_forward_task"),
        _get(listener, "_dispatch_task"),
        _get(_get(listener, "_websocket"), "_task"),
        _get(_get(listener, "_deal_watcher"), "_task"),
    ]
    stopped = False
    for task in tasks:
        if task is not None and callable(getattr(task, "done", None)) and task.done():
            if isinstance(task, asyncio.Task) and not task.cancelled():
                task.exception()
            stopped = True
    if stopped:
        raise PlayerokListenerStopped("Playerok listener task stopped")


def _get(obj: Any, *names: str) -> Any:
    for name in names:
        try:
            value = getattr(obj, name, None)
        except Exception:
            value = None
        if value is not None:
            return value
    return None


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


def _has_trade_url(text: str) -> bool:
    candidates = set()
    for candidate in _TRADE_URL_RE.findall(html.unescape(text)):
        candidate = candidate.rstrip(".,;:!?)]}\"'")
        parsed = urlparse(candidate)
        query = parse_qs(parsed.query, keep_blank_values=True)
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


def _deal_status(deal: Any, event_type: str = "") -> str:
    status = normalize_platform_status(_get(deal, "status"))
    if status in {"confirmed", "rolled_back"}:
        return status
    if _get(deal, "has_problem", "hasProblem") is True:
        return "problem"
    event_status = normalize_platform_status(event_type)
    if event_status in {"problem", "problem_resolved"}:
        return event_status
    return status if status != "unknown" else event_status


class PlayerokMonitor:
    """Runs an opt-in, read-only event listener on its own asyncio thread."""

    def __init__(
        self,
        *,
        token: str | None,
        user_agent: str | None = None,
        one_set_item_id: str | None = None,
        five_set_item_id: str | None = None,
        on_event: Callable[[dict], bool | None] | None = None,
        on_sync: Callable[[], bool | None] | None = None,
        on_status: Callable[[dict], None] | None = None,
    ) -> None:
        self._token = (token or "").strip()
        self._user_agent = (user_agent or _DEFAULT_USER_AGENT).strip()
        self.one_set_item_id = one_set_item_id or ""
        self.five_set_item_id = five_set_item_id or ""
        self._on_event = on_event or (lambda _event: None)
        self._on_sync = on_sync
        self._on_status = on_status or (lambda _status: None)
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._async_loop: asyncio.AbstractEventLoop | None = None
        self._async_task: asyncio.Task | None = None
        self._listener: Any = None
        self._stop_error: str | None = None
        self._listening_since: float | None = None
        self._sync_cursor: str | None = None
        self._sync_seen_ids: set[str] = set()
        self._sync_seen_cursors: set[str] = set()
        self._sync_expected_total: int | None = None
        self._state = {
            "state": "not_configured" if not self._token else "stopped",
            "username": None,
            "last_event_at": None,
            "last_event_error": None,
            "last_sync_at": None,
            "last_sync_count": 0,
            "last_sync_error": None,
            "last_error": None,
            "retry_in_seconds": None,
        }

    def status(self) -> dict:
        with self._lock:
            state = dict(self._state)
        state["configured"] = bool(self._token)
        state["one_set_mapping_ready"] = bool(_safe_id(self.one_set_item_id))
        state["five_set_mapping_ready"] = bool(_safe_id(self.five_set_item_id))
        state["mappings_distinct"] = bool(
            state["one_set_mapping_ready"]
            and state["five_set_mapping_ready"]
            and self.one_set_item_id != self.five_set_item_id
        )
        state["auto_delivery"] = False
        return state

    def _set_status(
        self,
        state: str,
        *,
        username: str | None = None,
        error: str | None = None,
        retry_in_seconds: int | None = None,
    ) -> None:
        with self._lock:
            previous = dict(self._state)
            self._state["state"] = state
            if username is not None:
                self._state["username"] = _safe_label(username, 80)
            self._state["last_error"] = error
            self._state["retry_in_seconds"] = retry_in_seconds
            if state == "listening":
                self._listening_since = time.monotonic()
            current = dict(self._state)
        if previous != current:
            try:
                self._on_status(current)
            except BaseException as exc:
                logging.error("Playerok status callback failed (%s)", type(exc).__name__)

    def start(self) -> bool:
        if not self._token:
            self._set_status("not_configured")
            return False
        try:
            require_production_operation("Playerok monitor")
        except OperationBlockedError:
            self._set_status("blocked_by_policy", error="External access is disabled by operation policy")
            return False
        with self._lock:
            if self._thread and self._thread.is_alive():
                return not self._stop_event.is_set()
            self._stop_event.clear()
            self._stop_error = None
            self._thread = threading.Thread(
                target=self._thread_main,
                name="PlayerokReadOnlyMonitor",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self, timeout: float | None = 15.0) -> bool:
        """Stop the listener and wait up to timeout; return false if cleanup is incomplete."""
        if timeout is not None and timeout < 0:
            raise ValueError("Stop timeout must not be negative")
        self._stop_event.set()
        with self._lock:
            thread = self._thread
            loop = self._async_loop
            task = self._async_task
        if thread is None or not thread.is_alive():
            stop_error = self._current_stop_error()
            if self._token:
                self._set_status("error" if stop_error else "stopped", error=stop_error)
            return stop_error is None

        self._set_status("stopping")
        if loop is not None and task is not None and loop.is_running():
            try:
                loop.call_soon_threadsafe(task.cancel)
            except RuntimeError:
                # The event loop may have ended between the state snapshot and call.
                pass
        if thread is not threading.current_thread():
            thread.join(timeout=timeout)
        stopped = not thread.is_alive()
        if stopped:
            stop_error = self._current_stop_error()
            if stop_error:
                self._set_status("error", error=stop_error)
            else:
                self._set_status("stopped")
        return stopped and self._current_stop_error() is None

    def _current_stop_error(self) -> str | None:
        with self._lock:
            return self._stop_error

    def _wait_before_reconnect(self, delay: float) -> bool:
        """Return true when an explicit stop interrupts reconnect backoff."""
        return self._stop_event.wait(delay)

    async def _run_managed(self) -> None:
        """Expose the active task for stop() and close the SDK listener on every exit."""
        loop = asyncio.get_running_loop()
        task = asyncio.current_task()
        with self._lock:
            self._async_loop = loop
            self._async_task = task
        try:
            await self._run()
        finally:
            with self._lock:
                listener = self._listener
                self._listener = None
            if listener is not None:
                try:
                    close_listener = getattr(listener, "stop", None)
                    if not callable(close_listener):
                        raise RuntimeError("Playerok SDK listener has no stop method")
                    result = close_listener()
                    if inspect.isawaitable(result):
                        await result
                except BaseException as exc:
                    with self._lock:
                        self._stop_error = "ListenerStopFailed"
                    logging.error("Playerok listener cleanup failed (%s)", type(exc).__name__)
            with self._lock:
                self._async_loop = None
                self._async_task = None

    def _thread_main(self) -> None:
        consecutive_failures = 0
        while not self._stop_event.is_set():
            try:
                asyncio.run(self._run_managed())
            except OperationBlockedError as exc:
                stop_error = self._current_stop_error()
                if stop_error:
                    self._set_status("error", error=stop_error)
                    logging.error("Playerok monitor stopped after listener cleanup failure")
                    return
                if self._stop_event.is_set():
                    self._set_status("stopped")
                    return
                self._set_status("blocked_by_policy", error=type(exc).__name__)
                logging.warning("Playerok monitor stopped by operation policy")
                return
            except Exception as exc:
                stop_error = self._current_stop_error()
                if stop_error:
                    self._set_status("error", error=stop_error)
                    logging.error("Playerok monitor stopped after listener cleanup failure")
                    return
                if self._stop_event.is_set():
                    self._set_status("stopped")
                    return
                # SDK exception text may contain response bodies or credentials.
                error = type(exc).__name__
                if _is_playerok_auth_error(exc):
                    self._set_status("authentication_error", error=error)
                    logging.error("Playerok authentication was rejected")
                    return
            except BaseException as exc:
                stop_error = self._current_stop_error()
                if stop_error:
                    self._set_status("error", error=stop_error)
                    logging.error("Playerok monitor stopped after listener cleanup failure")
                    return
                if self._stop_event.is_set():
                    self._set_status("stopped")
                    return
                # Cancellation and process-level exceptions terminate without retry.
                self._set_status("error", error=type(exc).__name__)
                logging.error("Playerok monitor stopped (%s)", type(exc).__name__)
                return
            else:
                state = self.status()["state"]
                stop_error = self._current_stop_error()
                if stop_error:
                    self._set_status("error", error=stop_error)
                    logging.error("Playerok monitor stopped after listener cleanup failure")
                    return
                if self._stop_event.is_set():
                    self._set_status("stopped")
                    return
                if state in {"missing_dependency", "blocked_by_policy", "authentication_error"}:
                    return
                error = "PlayerokListenerStopped"

            with self._lock:
                listening_since = self._listening_since
                self._listening_since = None
            if (
                listening_since is not None
                and time.monotonic() - listening_since >= _RECONNECT_RESET_AFTER_SECONDS
            ):
                consecutive_failures = 0

            consecutive_failures += 1
            delay = min(
                _RECONNECT_INITIAL_DELAY_SECONDS
                * (2 ** min(consecutive_failures - 1, 6)),
                _RECONNECT_MAX_DELAY_SECONDS,
            )
            self._set_status("reconnecting", error=error, retry_in_seconds=delay)
            logging.warning(
                "Playerok monitor failed (%s); retry in %s seconds",
                error,
                delay,
            )
            if self._wait_before_reconnect(delay):
                stop_error = self._current_stop_error()
                self._set_status("error" if stop_error else "stopped", error=stop_error)
                return

    def _invoke_event(self, payload: dict) -> str | None:
        try:
            return "EventProcessingFailed" if self._on_event(payload) is False else None
        except BaseException as exc:
            return type(exc).__name__

    def _reset_sync_progress(self) -> None:
        self._sync_cursor = None
        self._sync_seen_ids.clear()
        self._sync_seen_cursors.clear()
        self._sync_expected_total = None

    async def _sync_open_deals(self, account: Any, *, is_initial_sync: bool = True) -> tuple[int, str | None]:
        """Reconcile seller deals of every status without marketplace writes."""
        try:
            from PyPlayerokAPI.types.enums import ItemDealDirections
        except ImportError:
            return 0, "DealStatusTypesUnavailable"

        seen_ids = set(self._sync_seen_ids)
        seen_cursors = set(self._sync_seen_cursors)
        scanned = 0
        expected_total = self._sync_expected_total
        cursor = self._sync_cursor
        try:
            # The SDK limits each page to 24. Cap reconciliation to five pages so
            # a very old account cannot trigger a large scan during bot startup.
            for _ in range(5):
                page = await account.get_deals(
                    count=_SYNC_PAGE_SIZE,
                    # No status filter also recovers deals whose terminal callback
                    # was lost before the local ledger recorded them.
                    statuses=None,
                    direction=ItemDealDirections.OUT,
                    after_cursor=cursor,
                )
                deals = _get(page, "deals")
                if not isinstance(deals, list):
                    return scanned, "IncompleteDealPage"
                if len(deals) > _SYNC_PAGE_SIZE:
                    return scanned, "IncompleteDealPage"
                # PyPlayerokAPI 1.1.5 exposes totalCount for this filtered
                # query. Validate it when present so a truncated or shifting
                # page set cannot be reported as a complete reconciliation.
                page_total = _get(page, "total_count", "totalCount")
                if page_total is not None:
                    if isinstance(page_total, bool) or not isinstance(page_total, int) or page_total < 0:
                        return scanned, "IncompleteDealCount"
                    if expected_total is None:
                        expected_total = page_total
                    elif expected_total != page_total:
                        self._reset_sync_progress()
                        return scanned, "InconsistentDealCount"
                incomplete = False
                page_ids = set()
                duplicate_id = False
                for deal in deals:
                    deal_id = _get(deal, "id")
                    if not _safe_id(deal_id):
                        incomplete = True
                        continue
                    if deal_id in seen_ids or deal_id in page_ids:
                        incomplete = True
                        duplicate_id = True
                        continue
                    page_ids.add(deal_id)
                    item = _get(deal, "item")
                    chat = _get(deal, "chat")
                    item_id = _get(item, "id")
                    item_name = _safe_label(_get(item, "name") or _get(item, "title"))
                    chat_id = _get(chat, "id")
                    if any(value is not None and not _safe_id(value) for value in (item_id, chat_id)):
                        incomplete = True
                        continue
                    raw_status = _get(deal, "status")
                    if raw_status is None or normalize_platform_status(raw_status) == "unknown":
                        incomplete = True
                        continue
                    status = _deal_status(deal)
                    payload = {
                        "event_type": "INITIAL_SYNC",
                        "deal_id": str(deal_id),
                        "status": status,
                        "item_id": str(item_id) if item_id else None,
                        "item_name": item_name,
                        "chat_id": str(chat_id) if chat_id else None,
                        "sets": map_item_to_sets(item_id, self.one_set_item_id, self.five_set_item_id),
                        "has_trade_url": False,
                        "is_initial_sync": is_initial_sync,
                        "seen_at": int(time.time()),
                    }
                    # The callback stores only safe fields and deduplicates by deal ID.
                    error = await asyncio.to_thread(self._invoke_event, payload)
                    if error:
                        self._record_event_error(error, payload["seen_at"])
                        return scanned, error
                    scanned += 1

                if incomplete:
                    if duplicate_id:
                        # A cursor that overlaps an earlier page may reflect a
                        # moving snapshot. Restart the walk; inbox deduplication
                        # makes replay safe and avoids pinning the bad cursor.
                        self._reset_sync_progress()
                    return scanned, "IncompleteDealPage"
                page_info = _get(page, "page_info", "pageInfo")
                has_next = _get(page_info, "has_next_page", "hasNextPage")
                if not isinstance(has_next, bool):
                    return scanned, "IncompleteDealPage"
                complete_ids = seen_ids | page_ids
                if not has_next:
                    if expected_total is not None and len(complete_ids) != expected_total:
                        self._reset_sync_progress()
                        return scanned, "IncompleteDealCount"
                    self._reset_sync_progress()
                    return scanned, None
                next_cursor = _get(page_info, "end_cursor", "endCursor")
                if (
                    not isinstance(next_cursor, str)
                    or not next_cursor
                    or len(next_cursor) > _SYNC_CURSOR_MAX_LENGTH
                    or next_cursor in seen_cursors
                ):
                    # A rejected cursor cannot be resumed safely. Start the next
                    # bounded cycle at the head; durable inbox deduplicates replay.
                    self._reset_sync_progress()
                    return scanned, "IncompletePagination"
                seen_cursors.add(next_cursor)
                cursor = next_cursor
                seen_ids.update(page_ids)
                self._sync_seen_ids = seen_ids
                self._sync_seen_cursors = seen_cursors
                self._sync_expected_total = expected_total
                self._sync_cursor = cursor
            return scanned, "SyncPageLimitReached"
        except Exception as exc:
            # Keep streaming events even if the initial reconciliation endpoint fails.
            return scanned, type(exc).__name__

    async def _update_sync(self, account: Any, *, is_initial_sync: bool) -> None:
        try:
            count, error = await asyncio.wait_for(
                self._sync_open_deals(account, is_initial_sync=is_initial_sync),
                timeout=_SYNC_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            count, error = 0, type(exc).__name__
        with self._lock:
            previous_error = self._state["last_sync_error"]
            self._state["last_sync_at"] = int(time.time())
            self._state["last_sync_count"] = count
            self._state["last_sync_error"] = error
            current = dict(self._state)
        if current["state"] == "listening" and previous_error != error:
            try:
                self._on_status(current)
            except BaseException as exc:
                logging.error("Playerok status callback failed (%s)", type(exc).__name__)
        if self._on_sync is not None:
            try:
                result = await asyncio.to_thread(self._on_sync)
                if result is False:
                    self._record_event_error("PendingQueueRecoveryFailed", int(time.time()))
            except Exception as exc:
                self._record_event_error(type(exc).__name__, int(time.time()))

    def _record_event_error(self, error: str, seen_at: int) -> None:
        with self._lock:
            previous_error = self._state["last_event_error"]
            self._state["last_event_at"] = seen_at
            self._state["last_event_error"] = error
            current = dict(self._state)
        logging.error("Playerok event processing failed (%s)", error)
        if current["state"] == "listening" and previous_error != error:
            try:
                self._on_status(current)
            except BaseException as exc:
                logging.error("Playerok status callback failed (%s)", type(exc).__name__)

    async def _dispatch_event(self, payload: dict) -> None:
        try:
            error = await asyncio.to_thread(self._invoke_event, payload)
        except Exception as exc:
            error = type(exc).__name__
        if error:
            self._record_event_error(error, payload["seen_at"])
        else:
            with self._lock:
                self._state["last_event_at"] = payload["seen_at"]

    async def _run(self) -> None:
        if self._stop_event.is_set():
            self._set_status("stopped")
            return
        require_production_operation("Playerok monitor")
        try:
            from PyPlayerokAPI.account import AccountClient
            from PyPlayerokAPI.stream import PlayerokAccountListener
        except ImportError:
            self._set_status("missing_dependency", error="OptionalSdkNotInstalled")
            return

        self._set_status("connecting")
        account = AccountClient(token=self._token, user_agent=self._user_agent)
        profile = await account.me
        username = _get(profile, "username")
        account_id = _get(profile, "id")
        if not username or not _safe_id(account_id):
            raise RuntimeError("Playerok account profile unavailable")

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
            message_deal = _get(message, "deal")
            if deal is not None and message_deal is not None:
                event_deal_id = _get(deal, "id")
                message_deal_id = _get(message_deal, "id")
                if not _safe_id(event_deal_id) or not _safe_id(message_deal_id):
                    self._record_event_error("DealIdUnavailable", int(time.time()))
                    return
                if event_deal_id != message_deal_id:
                    self._record_event_error("DealIdConflict", int(time.time()))
                    return
            if deal is None and message is not None:
                deal = message_deal

            sender = _get(message, "user")
            sender_id = _get(sender, "id")
            message_text = _get(message, "text") or ""
            has_trade_url = _has_trade_url(str(message_text))
            if event_type == "NEW_MESSAGE":
                if not _safe_id(account_id) or not _safe_id(sender_id):
                    if has_trade_url:
                        self._record_event_error("SenderUnavailable", int(time.time()))
                    return
                if str(sender_id) == str(account_id):
                    return

            # Only a boolean leaves this adapter; raw message text and the URL/token
            # are never passed to callbacks or written to logs.
            deal_id = _get(deal, "id")
            if (deal_id is not None and not _safe_id(deal_id)) or (deal_id is None and event_type != "NEW_MESSAGE"):
                self._record_event_error("DealIdUnavailable", int(time.time()))
                return
            item = _get(deal, "item")
            raw_status = _get(deal, "status")
            if raw_status is not None and normalize_platform_status(raw_status) == "unknown":
                self._record_event_error("DealStatusUnavailable", int(time.time()))
                return
            status = _deal_status(deal, event_type)
            item_id = _get(item, "id")
            if item_id is None:
                item_id = _get(deal, "item_id")
            item_name = _safe_label(_get(item, "name") or _get(item, "title"))
            chat_ids = [
                value for value in (
                    _get(chat, "id"), _get(_get(deal, "chat"), "id"),
                    _get(_get(message, "chat"), "id"),
                ) if value is not None
            ]
            if any(not _safe_id(value) for value in chat_ids):
                self._record_event_error("ChatIdUnavailable", int(time.time()))
                return
            if len(set(chat_ids)) > 1:
                self._record_event_error("ChatIdConflict", int(time.time()))
                return
            chat_id = chat_ids[0] if chat_ids else None
            message_id = _get(message, "id")
            if item_id is not None and not _safe_id(item_id):
                self._record_event_error("ItemIdUnavailable", int(time.time()))
                return
            if has_trade_url and not chat_id:
                self._record_event_error("ChatIdUnavailable", int(time.time()))
                if not deal_id:
                    return
                has_trade_url = False
            if has_trade_url and event_type == "NEW_MESSAGE" and not _safe_id(message_id):
                self._record_event_error("MessageIdUnavailable", int(time.time()))
                if not deal_id:
                    return
                has_trade_url = False
            sets = map_item_to_sets(item_id, self.one_set_item_id, self.five_set_item_id)
            payload = {
                "event_type": event_type,
                "deal_id": str(deal_id) if deal_id else None,
                "status": status,
                "item_id": str(item_id) if item_id else None,
                "item_name": item_name,
                "chat_id": str(chat_id) if chat_id else None,
                "message_id": str(message_id) if message_id and has_trade_url else None,
                "sets": sets,
                "has_trade_url": has_trade_url,
                "seen_at": int(time.time()),
            }
            await self._dispatch_event(payload)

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

        if installed != len(event_routes):
            raise RuntimeError("Playerok listener exposes incomplete event routes")

        # The SDK's start() is async and must be awaited inside this loop.
        with self._lock:
            self._listener = listener
        await listener.start()
        await self._update_sync(account, is_initial_sync=True)
        _check_listener_tasks(listener)
        self._set_status("listening", username=str(username))
        while True:
            for _ in range(_SYNC_INTERVAL_SECONDS // _LISTENER_CHECK_SECONDS):
                await asyncio.sleep(_LISTENER_CHECK_SECONDS)
                _check_listener_tasks(listener)
            await self._update_sync(account, is_initial_sync=False)


def monitor_enabled_from_environment() -> bool:
    return bool(os.getenv("PLAYEROK_TOKEN", "").strip())
