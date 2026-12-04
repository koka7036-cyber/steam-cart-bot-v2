"""Изолированный HTTP-клиент LittleFox для одной долговечной операции закупки.

Клиент не подключён к Telegram/runtime. Все запросы требуют явного токена и
заранее открытого SQLite-журнала; сетевые вызовы в тестах заменяются fake-функциями.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any, Callable
from urllib.parse import quote

import requests

from supplier_purchase import (
    ОтветЗакупки,
    ПланЗакупки,
    СостояниеЗакупки,
    разобрать_ответ_закупки,
)
from supplier_purchase_journal import (
    КонфликтЗакупки,
    ОжиданиеИнтервалаПовтора,
    SQLiteЖурналЗакупок,
    СостояниеЖурналаЗакупок,
    действие_восстановления_из_журнала,
)


_BASE_URL = "https://littlefox-api.ru/api/v1"
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_TOTAL_DEADLINE_SECONDS = 90.0
_RETRY_AFTER_FALLBACK_SECONDS = 60
_MAX_RETRY_AFTER_SECONDS = 2_147_483_647
_ORDER_ID = re.compile(r"[A-Za-z0-9:_-]{1,128}\Z", re.ASCII)


class ОшибкаПоставщика(RuntimeError):
    """Безопасное сообщение без сырого ответа, токена или данных выдачи."""


class LittleFoxКлиентЗакупки:
    """Один POST либо один GET за вызов; повторы восстанавливаются из журнала."""

    def __init__(
        self,
        токен: str,
        журнал: SQLiteЖурналЗакупок,
        *,
        post: Callable[..., Any] | None = None,
        get: Callable[..., Any] | None = None,
        разрешить_закупку: bool = False,
        timeout: tuple[float, float] = (5.0, 25.0),
    ) -> None:
        if not isinstance(токен, str) or not токен.strip() or any(c in токен for c in "\r\n"):
            raise ValueError("Для подключения LittleFox требуется корректный API-ключ")
        if not isinstance(журнал, SQLiteЖурналЗакупок):
            raise ValueError("Для закупки требуется долговечный SQLite-журнал")
        if not isinstance(разрешить_закупку, bool):
            raise ValueError("Флаг разрешения закупки должен быть логическим")
        if (
            not isinstance(timeout, tuple) or len(timeout) != 2
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v <= 60 for v in timeout)
            or sum(timeout) > _TOTAL_DEADLINE_SECONDS
        ):
            raise ValueError("Сумма таймаутов LittleFox не должна превышать общий предел 90 секунд")
        self._токен = токен
        self._лимит_scope = hashlib.sha256(токен.encode("utf-8")).hexdigest()
        self._журнал = журнал
        self._post = post or requests.post
        self._get = get or requests.get
        self._разрешить_закупку = разрешить_закупку
        self._timeout = tuple(float(v) for v in timeout)

    def создать(self, план: ПланЗакупки) -> ОтветЗакупки:
        """Сохранить параметры и выполнить первый POST с исходным ключом."""
        if not self._разрешить_закупку:
            raise ОшибкаПоставщика("Создание закупки отключено безопасными настройками")
        запись = self._журнал.зарегистрировать(план)
        if запись.состояние is not СостояниеЖурналаЗакупок.ПОДГОТОВЛЕНА:
            raise ОшибкаПоставщика("Операция уже запускалась; продолжите её восстановлением")
        token = self._занять(план.ключ_идемпотентности, минимальный_интервал=0)
        try:
            актуальная_запись = self._журнал.получить(план.ключ_идемпотентности)
            if (
                актуальная_запись is None
                or актуальная_запись.состояние is not СостояниеЖурналаЗакупок.ПОДГОТОВЛЕНА
            ):
                raise ОшибкаПоставщика("Операция уже запускалась; продолжите её восстановлением")
            self._журнал.обновить(
                план.ключ_идемпотентности,
                состояние=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
            )
            return self._выполнить(план, "POST")
        finally:
            self._журнал.освободить_попытку(план.ключ_идемпотентности, token)

    def восстановить(self, ключ_идемпотентности: str) -> ОтветЗакупки:
        """Сделать одно безопасное продолжение: тот же POST либо GET по ID."""
        действие = действие_восстановления_из_журнала(self._журнал, ключ_идемпотентности)
        if действие.метод == "POST" and not self._разрешить_закупку:
            raise ОшибкаПоставщика("Повторный POST закупки отключён безопасными настройками")
        try:
            действие = self._журнал.начать_попытку(
                ключ_идемпотентности,
                лимит_scope=self._лимит_scope,
            )
        except ОжиданиеИнтервалаПовтора:
            raise ОшибкаПоставщика("Не выдержан минимальный интервал повтора поставщика") from None
        except КонфликтЗакупки as exc:
            raise ОшибкаПоставщика(str(exc)) from None
        план = self._журнал.получить_план(ключ_идемпотентности)
        if план is None:
            raise ОшибкаПоставщика("Сохранённые параметры операции не найдены")
        token = self._занять(
            ключ_идемпотентности,
            минимальный_интервал=действие.минимальный_интервал_сек,
        )
        try:
            if действие.метод == "POST":
                self._журнал.обновить(
                    ключ_идемпотентности,
                    состояние=СостояниеЗакупки.ОБРАБАТЫВАЕТСЯ,
                )
                return self._выполнить(план, "POST")
            if действие.метод == "GET" and действие.заказ_id is not None:
                return self._выполнить(план, "GET", действие.заказ_id)
            raise ОшибкаПоставщика("Журнал содержит неподдерживаемый сценарий восстановления")
        finally:
            self._журнал.освободить_попытку(ключ_идемпотентности, token)

    def _занять(self, key: str, *, минимальный_интервал: float) -> str:
        try:
            return self._журнал.занять_попытку(
                key,
                минимальный_интервал_сек=минимальный_интервал,
                срок_аренды_сек=max(60.0, self._timeout[0] + self._timeout[1] + 5.0),
                лимит_scope=self._лимит_scope,
            )
        except КонфликтЗакупки as exc:
            raise ОшибкаПоставщика(str(exc)) from None

    def _выполнить(
        self,
        план: ПланЗакупки,
        метод: str,
        заказ_id: str | None = None,
    ) -> ОтветЗакупки:
        key = план.ключ_идемпотентности
        provider_id: str | None = None
        retry_after_seconds: int | None = None
        try:
            payload, status, response_retry_after = self._запрос(план, метод, заказ_id)
            provider_id = self._извлечь_id(payload)
            if status == 429:
                retry_after_seconds = response_retry_after
                raise ОшибкаПоставщика("LittleFox ограничил частоту запросов; повтор отложен")
            if not (200 <= status < 300):
                if status not in {402, 404, 409} or not self._содержит_заказ(payload):
                    raise ОшибкаПоставщика("LittleFox не подтвердил результат операции")
                payload = {"ok": True, "data": payload["data"]}
            answer = разобрать_ответ_закупки(план, payload)
            self._журнал.обновить(
                key, состояние=answer.состояние, заказ_id=answer.идентификатор,
            )
            return answer
        except Exception as exc:
            try:
                self._журнал.обновить(
                    key,
                    состояние=СостояниеЗакупки.ВОССТАНАВЛИВАЕТСЯ,
                    заказ_id=provider_id,
                    отложить_повтор_сек=retry_after_seconds,
                    лимит_scope=self._лимит_scope if retry_after_seconds is not None else None,
                )
            except Exception:
                # Состояние уже могло стать терминальным либо ID мог конфликтовать.
                # Исход всё равно не трактуется как подтверждённая выдача.
                pass
            if isinstance(exc, ОшибкаПоставщика):
                raise
            raise ОшибкаПоставщика("Результат операции LittleFox не подтверждён; требуется восстановление") from None

    def _запрос(
        self,
        план: ПланЗакупки,
        метод: str,
        заказ_id: str | None,
    ) -> tuple[dict[str, Any], int, int | None]:
        headers = {
            "Authorization": f"Bearer {self._токен}",
            "Accept": "application/json",
            "Idempotency-Key": план.ключ_идемпотентности,
        }
        if метод == "POST":
            headers["Content-Type"] = "application/json"
            url = f"{_BASE_URL}/orders?currency=RUB"
            request = self._post
            kwargs: dict[str, Any] = {"json": план.тело_для_запроса()}
        elif метод == "GET" and isinstance(заказ_id, str) and _ORDER_ID.fullmatch(заказ_id):
            url = f"{_BASE_URL}/orders/{quote(заказ_id, safe='')}?currency=RUB"
            request = self._get
            kwargs = {}
        else:
            raise ОшибкаПоставщика("Запрос к LittleFox имеет недопустимый маршрут")

        response = None
        deadline = time.monotonic() + _TOTAL_DEADLINE_SECONDS
        try:
            response = request(
                url,
                headers=headers,
                timeout=self._timeout,
                allow_redirects=False,
                stream=True,
                **kwargs,
            )
            status = response.status_code
            if not isinstance(status, int) or isinstance(status, bool):
                raise ОшибкаПоставщика("LittleFox вернул некорректный HTTP-статус")
            if 300 <= status < 400:
                raise ОшибкаПоставщика("Перенаправление поставщика отклонено")
            retry_after = (
                self._прочитать_retry_after(getattr(response, "headers", {}))
                if status == 429 else None
            )
            if status == 429:
                try:
                    payload = self._прочитать_json(response, deadline=deadline)
                except Exception:
                    payload = {}
                return payload, status, retry_after
            return self._прочитать_json(response, deadline=deadline), status, None
        except ОшибкаПоставщика:
            raise
        except Exception:
            raise ОшибкаПоставщика("Не удалось получить подтверждённый ответ LittleFox") from None
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()

    @staticmethod
    def _прочитать_retry_after(headers: Any) -> int:
        value = None
        if hasattr(headers, "items"):
            value = next(
                (
                    item_value
                    for name, item_value in headers.items()
                    if isinstance(name, str) and name.casefold() == "retry-after"
                ),
                None,
            )
        if isinstance(value, int) and not isinstance(value, bool):
            seconds = value
        elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value.strip(), re.ASCII):
            seconds = int(value.strip())
        else:
            seconds = _RETRY_AFTER_FALLBACK_SECONDS
        if seconds < 0:
            return _RETRY_AFTER_FALLBACK_SECONDS
        return min(seconds, _MAX_RETRY_AFTER_SECONDS)

    @staticmethod
    def _прочитать_json(response: Any, *, deadline: float) -> dict[str, Any]:
        headers = getattr(response, "headers", {})
        content_length = headers.get("Content-Length") or headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > _MAX_RESPONSE_BYTES:
                    raise ОшибкаПоставщика("Ответ LittleFox превышает безопасный размер")
            except (TypeError, ValueError):
                if isinstance(content_length, str) and content_length.isdigit():
                    raise ОшибкаПоставщика("Ответ LittleFox превышает безопасный размер") from None

        body = bytearray()
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if time.monotonic() >= deadline:
                raise ОшибкаПоставщика("Превышено время ожидания ответа LittleFox")
            if not chunk:
                continue
            if not isinstance(chunk, (bytes, bytearray)) or len(body) + len(chunk) > _MAX_RESPONSE_BYTES:
                raise ОшибкаПоставщика("Ответ LittleFox превышает безопасный размер")
            body.extend(chunk)
        if time.monotonic() >= deadline:
            raise ОшибкаПоставщика("Превышено время ожидания ответа LittleFox")

        def reject_duplicate_keys(pairs):
            parsed = {}
            for name, value in pairs:
                if name in parsed:
                    raise ValueError("duplicate key")
                parsed[name] = value
            return parsed

        try:
            payload = json.loads(body.decode("utf-8"), object_pairs_hook=reject_duplicate_keys)
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
            raise ОшибкаПоставщика("LittleFox вернул некорректный JSON") from None
        if not isinstance(payload, dict):
            raise ОшибкаПоставщика("LittleFox вернул JSON не того формата")
        return payload

    @staticmethod
    def _содержит_заказ(payload: dict[str, Any]) -> bool:
        return isinstance(payload.get("error"), dict) and isinstance(payload.get("data"), dict)

    @staticmethod
    def _извлечь_id(payload: dict[str, Any]) -> str | None:
        data = payload.get("data")
        value = data.get("id") if isinstance(data, dict) else None
        return value if isinstance(value, str) and _ORDER_ID.fullmatch(value) else None
