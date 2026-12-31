"""Read-only FunPay API 0.4 client. No legacy endpoints or automatic writes.

Contract: https://funpay.com/api/openapi. A golden_key is the site session
cookie, as specified by FunPay. Response cookies stay in the in-memory session.
Never log responses, cookies, request objects or exceptions from requests.
"""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import random
import re
import threading
import time
from typing import Callable

import requests


class FunPayReadError(RuntimeError):
    """A sanitized error safe to display. No server body or credentials."""

    def __init__(self, code: str, message: str, *, status: int | None = None,
                 retry_after: float = 0):
        super().__init__(message)
        self.code = code
        self.status = status
        self.retry_after = retry_after


_UID = re.compile(r"[A-Za-z0-9]{1,64}\Z", re.ASCII)
_MAX_BODY = 8 * 1024 * 1024
_INCLUDES = frozenset({"details", "users", "review"})
_BASE = "https://funpay.com"


def _retry_after(value: str | None) -> float:
    if not value:
        return 0
    try:
        seconds = float(value)
        if not (0 <= seconds < float("inf")):
            return 0
        return seconds
    except (ValueError, TypeError):
        try:
            at = parsedate_to_datetime(value)
            if at.tzinfo is None:
                at = at.replace(tzinfo=timezone.utc)
            return max(0, (at - datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


def _object(value):
    if not isinstance(value, dict):
        raise ValueError("invalid object")
    return value


def _string(value):
    if not isinstance(value, str):
        raise ValueError("invalid string")
    return value


def _integer(value):
    if type(value) is not int:
        raise ValueError("invalid integer")
    return value


def _array(value):
    if not isinstance(value, list):
        raise ValueError("invalid array")
    return value


def _account(data):
    # Do not expose the session's csrf_token or logout URL.
    data = _object(data)
    if not {"user_id", "username", "banned", "is_seller", "currency", "balances"} <= data.keys():
        raise ValueError("incomplete account")
    currency = data.get("currency")
    if currency is not None:
        _string(currency)
    result = {"user_id": _integer(data.get("user_id")),
              "username": _string(data.get("username")),
              "banned": data.get("banned"), "is_seller": data.get("is_seller"),
              "currency": currency, "balances": None}
    if type(result["banned"]) is not bool:
        raise ValueError("invalid account")
    if result["is_seller"] is not None and type(result["is_seller"]) is not bool:
        raise ValueError("invalid account")
    if data.get("balances") is not None:
        result["balances"] = {
            _string(code): {"amount": _string(_object(balance).get("amount"))}
            for code, balance in _object(data["balances"]).items()
        }
    return result


def _catalog(data):
    data = _object(data)
    games = []
    for game in _array(data.get("games")):
        game = _object(game)
        sections = []
        for section in _array(game.get("sections")):
            section = _object(section)
            sections.append({"type_id": _string(section.get("type_id")),
                             "local_id": _integer(section.get("local_id")),
                             "name": _string(section.get("name"))})
        games.append({"game_id": _integer(game.get("game_id")),
                      "name": _string(game.get("name")), "sections": sections})
    return {"locale": _string(data.get("locale")), "games": games}


def _order(data, uid):
    data = _object(data)
    if not {"order_uid", "status", "role", "currency", "amount", "buyer", "seller", "game", "section",
            "created_at", "paid_at", "closed_at", "refunded_at", "partially_refunded_at"} <= data.keys():
        raise ValueError("incomplete order")
    if _string(data.get("order_uid")) != uid:
        raise ValueError("order identity mismatch")
    game = _object(data.get("game"))
    section = _object(data.get("section"))
    result = {"order_uid": uid, "status": _string(data.get("status")),
              "role": _string(data.get("role")), "currency": _string(data.get("currency")),
              "amount": _string(data.get("amount")),
              "buyer": {"user_id": _integer(_object(data.get("buyer")).get("user_id"))},
              "seller": {"user_id": _integer(_object(data.get("seller")).get("user_id"))},
              "game": {"game_id": _integer(game.get("game_id")),
                       "name": _string(game["name"]) if "name" in game else None},
              "section": {"type_id": _string(section.get("type_id")),
                          "local_id": _integer(section.get("local_id"))}}
    for key in ("created_at", "paid_at", "closed_at", "refunded_at", "partially_refunded_at"):
        value = data.get(key)
        result[key] = _string(value) if value is not None else None
    # Details can contain delivered credentials in type_data.secrets. Never expose them.
    details = data.get("type_data")
    if isinstance(details, dict):
        safe = {}
        if isinstance(details.get("amount"), str):
            safe["amount"] = details["amount"]
        if type(details.get("offer_id")) is int:
            safe["offer_id"] = details["offer_id"]
        result["type_data"] = safe
    if isinstance(data.get("review"), dict):
        review = data["review"]
        result["review"] = {"text": _string(review["text"]) if review.get("text") is not None else None,
                            "reply": _string(review["reply"]) if review.get("reply") is not None else None,
                            "rating": _integer(review["rating"]) if review.get("rating") is not None else None,
                            "hidden": review.get("hidden") if type(review.get("hidden")) is bool else None}
    elif "review" in data:
        result["review"] = None
    return result


class FunPayOfficialClient:
    """Explicit, synchronous reads only. One instance per account.

    Callers own event cursors and must checkpoint only after processing all
    pages. Failures do not retry automatically. A subsequent call before the
    backoff expires raises a sanitized error. No background polling is started.
    """

    def __init__(self, golden_key: str, *, client_version: str = "SteamCartManager/3.0",
                 locale: str = "ru", session=None, timeout: float = 15,
                 clock: Callable[[], float] = time.monotonic,
                   jitter: Callable[[], float] = random.random, cancelled: Callable[[], bool] = lambda: False):
        if not isinstance(golden_key, str) or not 1 <= len(golden_key) <= 4096 or any(
            ord(c) < 33 or ord(c) > 126 or c in ';,\\"' for c in golden_key
        ):
            raise ValueError("Укажите корректный golden_key сессии FunPay")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", client_version):
            raise ValueError("Некорректный FunPay-Client")
        if locale not in {"ru", "en", "uk"} or not 0 < timeout <= 60:
            raise ValueError("Некорректные параметры FunPay")
        self._session = session if session is not None else requests.Session()
        self._session.cookies.set("golden_key", golden_key, domain="funpay.com", path="/", secure=True)
        self._headers = {"FunPay-Client": client_version, "User-Agent": "Mozilla/5.0",
                         "Accept-Language": locale, "Accept": "application/json"}
        self._locale = locale
        self._timeout = timeout
        self._clock = clock
        self._jitter = jitter
        self._cancelled = cancelled
        self._failures = 0
        self._not_before = 0.0
        self._events_not_before = 0.0
        self._lock = threading.Lock()

    def close(self):
        self._session.close()

    def _failure(self, code, message, status=None, retry=0):
        self._failures += 1
        delay = min(300, 5 * 2 ** min(self._failures - 1, 6))
        delay += max(0, min(1, self._jitter()))
        delay = max(delay, retry)
        self._not_before = self._clock() + delay
        return FunPayReadError(code, message, status=status, retry_after=delay)

    def _request(self, method, path, *, params=None, payload=None, form=None):
        with self._lock:
            if self._cancelled():
                raise FunPayReadError("cancelled", "Чтение FunPay остановлено.")
            deadline = time.monotonic() + min(60, self._timeout * 2)
            remaining = self._not_before - self._clock()
            if path == "/api/events/get":
                remaining = max(remaining, self._events_not_before - self._clock())
            if remaining > 0:
                raise FunPayReadError("backoff", "Повторите запрос после паузы FunPay.", retry_after=remaining)
            headers = dict(self._headers)
            if form is not None:
                headers["X-Requested-With"] = "XMLHttpRequest"
            try:
                response = self._session.request(method, _BASE + path, params=params, json=payload,
                                                 data=form, headers=headers, timeout=self._timeout,
                                                 allow_redirects=False, stream=True)
                try:
                    status = response.status_code
                    if status != 200:
                        if status in (401, 403):
                            raise self._failure("auth", "FunPay отклонил сессию. Проверьте вход и доступ аккаунта.", status,
                                                _retry_after(response.headers.get("Retry-After")))
                        if status == 429:
                            raise self._failure("rate_limit", "FunPay ограничил частоту запросов.", status,
                                                _retry_after(response.headers.get("Retry-After")))
                        raise self._failure("http", "FunPay вернул ошибку HTTP.", status,
                                            _retry_after(response.headers.get("Retry-After")))
                    body = bytearray()
                    for chunk in response.iter_content(chunk_size=1024):
                        if self._cancelled():
                            raise FunPayReadError("cancelled", "Чтение FunPay остановлено.")
                        if time.monotonic() >= deadline:
                            raise requests.Timeout()
                        if chunk:
                            if len(body) + len(chunk) > _MAX_BODY:
                                raise ValueError("response too large")
                            body.extend(chunk)
                    parsed = json.loads(body)
                finally:
                    response.close()
            except FunPayReadError:
                raise
            except requests.RequestException:
                raise self._failure("network", "Нет ответа FunPay. Проверьте соединение и повторите позже.") from None
            except (ValueError, TypeError, UnicodeError):
                raise self._failure("response", "FunPay вернул неполный или некорректный ответ.") from None
            if form is None:
                if not isinstance(parsed, dict) or parsed.get("status") != "SUCCESS" or "data" not in parsed:
                    raise self._failure("response", "FunPay вернул неполный или некорректный ответ.")
                parsed = parsed["data"]
            if path == "/api/events/get":
                page = parsed
                if isinstance(page, dict) and page.get("has_more") is True:
                    self._events_not_before = self._clock() + 1
            return parsed

    def _project(self, fn, data):
        try:
            result = fn(data)
        except (ValueError, TypeError, KeyError):
            with self._lock:
                raise self._failure("response", "FunPay вернул неполный или некорректный ответ.") from None
        with self._lock:
            self._failures = 0
            self._not_before = 0
        return result

    def account(self):
        return self._project(_account, self._request("GET", "/api/account/get"))

    def catalog(self):
        return self._project(_catalog, self._request("GET", "/api/catalog/get"))

    def orders(self, uids, *, include=()):
        if not isinstance(uids, (list, tuple)) or not 1 <= len(uids) <= 100:
            raise ValueError("Укажите от 1 до 100 UID заказа FunPay")
        if any(not isinstance(uid, str) or not _UID.fullmatch(uid) for uid in uids) or len(set(uids)) != len(uids):
            raise ValueError("Некорректные или повторяющиеся UID заказа FunPay")
        if not isinstance(include, (list, tuple)) or any(not isinstance(item, str) or item not in _INCLUDES for item in include):
            raise ValueError("Некорректное расширение заказа FunPay")
        data = self._request("POST", "/api/orders/get", payload={"order_uids": list(uids), "include": list(include)})

        def project(value):
            value = _object(value)
            if any(uid not in uids for uid in value):
                raise ValueError("unexpected order identity")
            # Missing orders remain missing, never fabricate a successful lookup.
            return {uid: _order(order, uid) for uid, order in value.items()}
        return self._project(project, data)

    def events(self, after=None):
        if after is not None and (not isinstance(after, str) or not after or len(after) > 2048):
            raise ValueError("Некорректный курсор FunPay")
        data = self._request("GET", "/api/events/get", params={"after": after} if after is not None else None)

        def project(value):
            value = _object(value)
            if type(value.get("has_more")) is not bool or type(value.get("cursor_expired")) is not bool:
                raise ValueError("invalid page")
            events = []
            for event in _array(value.get("events")):
                event = _object(event)
                item = {key: _string(event.get(key)) for key in ("cursor", "type", "created_at")}
                if item["type"] not in {"order.paid", "order.closed", "order.refunded", "order.partially_refunded", "order.reopened"}:
                    continue
                order = _object(event.get("order"))
                item["order"] = {key: _string(order.get(key)) for key in ("order_uid", "role")}
                events.append(item)
            return {"events": events, "next_cursor": _string(value.get("next_cursor")),
                    "has_more": value["has_more"], "cursor_expired": value["cursor_expired"]}
        return self._project(project, data)

    def runner_events(self, user_id: int, tag: str = ""):
        """Read Runner's events marker only. No action or message is submitted."""
        if (type(user_id) is not int or user_id < 1 or not isinstance(tag, str) or len(tag) > 2048
                or any(not 33 <= ord(c) <= 126 for c in tag)):
            raise ValueError("Некорректные параметры событий FunPay")
        if tag == "00000000":
            raise ValueError("Не используйте фиктивный тег FunPay")
        data = self._request("POST", "/runner/" if self._locale == "ru" else f"/{self._locale}/runner/",
                             form={"objects": json.dumps([{"type": "events", "id": user_id, "tag": tag}])})

        def project(value):
            value = _object(value)
            if value.get("response") is not False:
                raise ValueError("unexpected action response")
            objects = _array(value.get("objects"))
            if len(objects) > 1:
                raise ValueError("unexpected runner objects")
            for obj in objects:
                obj = _object(obj)
                if obj.get("type") == "events" and str(obj.get("id")) == str(user_id):
                    if type(obj.get("data")) is not bool:
                        raise ValueError("invalid events marker")
                    if obj["data"] is False:
                        # The session/account must be checked before polling this object again.
                        return {"tag": "", "changed": False, "reset_required": True}
                    new_tag = _string(obj.get("tag"))
                    if (not 1 <= len(new_tag) <= 2048 or new_tag == "00000000"
                            or any(not 33 <= ord(c) <= 126 for c in new_tag)):
                        raise ValueError("invalid events tag")
                    return {"tag": new_tag, "changed": obj.get("data")}
                raise ValueError("unexpected runner object")
            return None
        return self._project(project, data)

    def runner_chat(self, name: str, *, last_message: int = 0, tag: str = ""):
        """Прочитать обновление chat_node без отправки сообщения.

        FunPay описывает запрос и оболочку Runner, но не схему содержимого
        chat_node.data. Возвращаем его без преобразования для явной обработки
        вызывающим кодом. Содержимое переписки нельзя журналировать.
        """
        if (not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", name, re.ASCII)
                or type(last_message) is not int or not 0 <= last_message < 2**63
                or not isinstance(tag, str) or len(tag) > 2048 or tag == "00000000"
                or any(not 33 <= ord(c) <= 126 for c in tag) or (last_message == 0 and tag)):
            raise ValueError("Некорректные параметры чата FunPay.")
        data = self._request("POST", "/runner/" if self._locale == "ru" else f"/{self._locale}/runner/",
                             form={"objects": json.dumps([{"type": "chat_node", "id": name, "tag": tag,
                                                          "data": {"last_message": last_message}}])})

        def project(value):
            value = _object(value)
            if value.get("response") is not False:
                raise ValueError("unexpected action response")
            objects = _array(value.get("objects"))
            matches = [obj for obj in objects if isinstance(obj, dict)
                       and obj.get("type") == "chat_node" and str(obj.get("id")) == name]
            if not matches:
                if objects:
                    raise ValueError("unexpected runner object")
                return None
            if len(matches) != 1 or len(objects) != 1:
                raise ValueError("duplicate runner object")
            obj = matches[0]
            if obj.get("data") is False:
                return {"tag": "", "reset_required": True, "data": None}
            payload = obj.get("data")
            new_tag = _string(obj.get("tag"))
            if (not isinstance(payload, (dict, list)) or not 1 <= len(new_tag) <= 2048
                    or new_tag == "00000000" or any(not 33 <= ord(c) <= 126 for c in new_tag)):
                raise ValueError("invalid chat update")
            return {"tag": new_tag, "reset_required": False, "data": payload}

        return self._project(project, data)
