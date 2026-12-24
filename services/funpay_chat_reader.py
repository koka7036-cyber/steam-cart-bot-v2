"""Чтение одного чата FunPay без отправки сообщений и изменения конфигурации."""
from __future__ import annotations

import html
import json
from pathlib import Path
import time

import requests

from funpay_orders import parse_funpay_history_payload
from services.funpay_listing_reader import _read_key


_MAX_BODY = 1024 * 1024
_MAX_MESSAGES = 100
_MAX_FRAGMENT = 8192


def _number(value: object, *, zero: bool = False) -> int:
    if type(value) is int:
        value = str(value)
    if (not isinstance(value, str) or not 1 <= len(value) <= 15 or not value.isascii()
            or not value.isdigit() or (value.startswith("0") and not (zero and value == "0"))):
        raise ValueError("Некорректный идентификатор FunPay")
    return int(value)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Повторное поле ответа FunPay")
        result[key] = value
    return result


def _json(raw: str):
    return json.loads(raw, object_pairs_hook=_unique)


def _project_history(payload: object, node_id: str, user_id: int, secret: str) -> dict:
    if not isinstance(payload, dict) or not isinstance(payload.get("chat"), dict):
        raise ValueError("История FunPay не подтверждена")
    chat = payload["chat"]
    node = chat.get("node")
    if not isinstance(node, dict) or str(_number(node.get("id"))) != node_id:
        raise ValueError("Чат FunPay не совпадает с запросом")
    messages = chat.get("messages")
    if not isinstance(messages, list) or len(messages) > _MAX_MESSAGES:
        raise ValueError("Список сообщений FunPay не подтверждён")
    ids = set()
    for message in messages:
        if not isinstance(message, dict):
            raise ValueError("Сообщение FunPay не подтверждено")
        identity = _number(message.get("id"))
        _number(message.get("author"), zero=True)
        fragment = message.get("html", "")
        if (identity in ids or not isinstance(fragment, str) or len(fragment) > _MAX_FRAGMENT
                or fragment.count("<") > 256):
            raise ValueError("Сообщение FunPay имеет недопустимый формат")
        ids.add(identity)
    timeline = parse_funpay_history_payload(payload, expected_chat_id=node_id)
    buyer_id = timeline.get("buyer_id")
    if type(buyer_id) is not int or buyer_id <= 0 or buyer_id == user_id:
        raise ValueError("Собеседник FunPay не подтверждён")
    result = []
    for message in timeline["messages"]:
        author = message["author_id"]
        if author == 0:
            sender = "Системное событие"
        elif author == user_id:
            sender = "Продавец"
        elif author == buyer_id:
            sender = "Покупатель"
        else:
            sender = "Неизвестный отправитель"
        result.append({"сообщение_id": str(message["id"]), "отправитель": sender,
                       "текст": message["text"].replace(secret, "***REDACTED***")[:2000], "дата": ""})
    return {"чат_id": node_id, "сообщения": result[-24:]}


def читать_чат_funpay(node_id: str, *, каталог_данных: str | Path, session_factory=requests.Session) -> dict:
    """Выполнить два ограниченных GET только по запросу оператора."""
    if not isinstance(node_id, str) or str(_number(node_id)) != node_id:
        raise ValueError("Некорректный ID чата FunPay")
    try:
        key = _read_key(Path(каталог_данных) / "funpay_config.json")
        deadline = time.monotonic() + 30
        with session_factory() as session:
            session.cookies.set("golden_key", key, domain="funpay.com", path="/", secure=True)

            def get_page(url, params=None, headers=None):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError("Время чтения FunPay истекло")
                with session.get(url, params=params, headers=headers, timeout=min(8, remaining),
                                 allow_redirects=False, stream=True) as response:
                    if response.status_code != 200:
                        raise ValueError("Чтение FunPay не подтверждено")
                    body = bytearray()
                    for chunk in response.iter_content(16384):
                        if len(body) + len(chunk) > _MAX_BODY or time.monotonic() > deadline:
                            raise ValueError("Ответ FunPay превышает ограничения")
                        body.extend(chunk)
                    return body.decode("utf-8")

            home = get_page("https://funpay.com/")
            marker = 'data-app-data="'
            start = home.find(marker)
            if start < 0:
                raise ValueError("Авторизация FunPay не подтверждена")
            start += len(marker)
            end = home.find('"', start)
            if end < start or end - start > 8192:
                raise ValueError("Авторизация FunPay не подтверждена")
            app = _json(html.unescape(home[start:end]))
            if not isinstance(app, dict):
                raise ValueError("Авторизация FunPay не подтверждена")
            user_id = _number(app.get("userId"))
            history = get_page("https://funpay.com/chat/history",
                               {"node": node_id, "last_message": "99999999999999999999999"},
                               {"Accept": "*/*", "X-Requested-With": "XMLHttpRequest"})
            return _project_history(_json(history), node_id, user_id, key)
    except (OSError, ValueError, TypeError, RecursionError, requests.RequestException):
        raise ValueError("Не удалось подтвердить чтение чата FunPay") from None
