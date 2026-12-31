"""Ограниченный адаптер чтения Playerok с API-ключом.

Транспорт использует сторонний PlayerokAPI 0.6.1. Наружу не выдаются
методы изменения заказов, сообщений или лотов.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from types import SimpleNamespace


class PlayerokAccessError(RuntimeError):
    """Безопасное сообщение без тела ответа и ключа."""

    def __init__(self, code: str, retry_after: float | None = None):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


def _enum(enum_type, value):
    name = getattr(value, "name", None)
    return enum_type.__members__.get(name) if name else None


def _iso(value):
    return value.isoformat() if hasattr(value, "isoformat") else value if isinstance(value, str) else None


def _quantity(deal):
    """Только явно переданное площадкой количество и единица измерения."""
    raw = getattr(deal, "raw", {}).get("quantity")
    if not isinstance(raw, dict):
        return None
    amount, unit = raw.get("quantity"), raw.get("unitName")
    if type(amount) is not int or not 1 <= amount <= 10_000_000 or not isinstance(unit, str):
        return None
    unit = unit.strip()
    if not unit or len(unit) > 80 or any(ord(c) < 32 for c in unit):
        return None
    return {"значение": amount, "единица": unit}


class PlayerokKeyClient:
    def __init__(self, key: str, *, account=None, http_transport=None):
        if not key:
            raise ValueError("Ключ Playerok не задан")
        self._http = None
        self._owner = None
        self._items = {}
        self._log_filters = []
        if account is not None:
            self._account = account
            return
        import httpx
        from PlayerokAPI import Account

        class NoSdkDetails(logging.Filter):
            def filter(self, record):
                return False

        for name in ("PlayerokAPI.viewer", "PlayerokAPI.http", "PlayerokAPI.graphql"):
            logger, filter_ = logging.getLogger(name), NoSdkDetails()
            logger.addFilter(filter_)
            self._log_filters.append((logger, filter_))

        async def guard(request):
            # Ключ допускается только на подтверждённый адрес SDK.
            if (request.url.scheme != "https" or request.url.host != "public-api.playerok.com"
                    or request.url.port not in (None, 443) or request.url.path != "/v2/graphql"
                    or request.method != "POST"):
                raise PlayerokAccessError("Недопустимый адрес Playerok")
            try:
                body = json.loads(request.content)
                query = body["query"].lstrip()
            except (ValueError, KeyError, TypeError):
                raise PlayerokAccessError("Некорректный запрос Playerok") from None
            if (not re.match(r"query\b", query) or re.search(r"\b(?:mutation|subscription)\b", query)
                    or body.get("operationName") not in {"viewer", "Deal", "Deals", "Item", "Chats", "ChatMessages"}):
                raise PlayerokAccessError("Разрешено только чтение Playerok")

        async def verify_page(response):
            if 300 <= response.status_code < 400:
                raise PlayerokAccessError("Перенаправление Playerok отклонено")
            if response.status_code != 200:
                return
            body = json.loads(response.request.content)
            operation = body.get("operationName")
            if operation not in {"Deals", "Chats", "ChatMessages"}:
                return
            await response.aread()
            payload = response.json()
            field = {"Deals": "deals", "Chats": "chats", "ChatMessages": "chatMessages"}[operation]
            connection = (payload.get("data") or {}).get(field)
            if not isinstance(connection, dict):
                raise PlayerokAccessError("Страница Playerok не подтверждена")
            info = connection.get("pageInfo")
            edges, total = connection.get("edges"), connection.get("totalCount")
            if (not isinstance(info, dict) or type(info.get("hasNextPage")) is not bool
                    or not isinstance(edges, list) or type(total) is not int or total < len(edges)
                    or any(not isinstance(edge, dict) or not isinstance(edge.get("node"), dict) for edge in edges)
                    or (info["hasNextPage"] and not isinstance(info.get("endCursor"), str))):
                raise PlayerokAccessError("Пагинация Playerok не подтверждена")

        # SDK по умолчанию следует перенаправлениям. Здесь они запрещены.
        self._http = httpx.AsyncClient(
            timeout=15, follow_redirects=False, transport=http_transport,
            event_hooks={"request": [guard], "response": [verify_page]},
        )
        self._account = Account(api_key=key, client=self._http, timeout=15, retries=0, rate_limit=(5, 1.0))

    async def _read(self, operation):
        from PlayerokAPI import exceptions
        try:
            return await asyncio.wait_for(operation, timeout=20)
        except exceptions.UnauthorizedError:
            raise PlayerokAccessError("Ключ Playerok истёк или отозван") from None
        except exceptions.TokenError:
            raise PlayerokAccessError("Ключ Playerok истёк или отозван") from None
        except exceptions.ForbiddenError:
            raise PlayerokAccessError("Playerok запретил доступ") from None
        except exceptions.RateLimitError as exc:
            delay = getattr(exc, "retry_after", None)
            if not isinstance(delay, (int, float)) or not 0 < delay <= 3600:
                delay = 60
            raise PlayerokAccessError("Достигнут лимит запросов Playerok", float(delay)) from None
        except exceptions.GraphQLError as exc:
            if exc.code in ("UNAUTHENTICATED", "UNAUTHORIZED"):
                raise PlayerokAccessError("Ключ Playerok истёк или отозван") from None
            if exc.code == "FORBIDDEN":
                raise PlayerokAccessError("Playerok запретил доступ") from None
            if exc.code in ("RATE_LIMITED", "TOO_MANY_REQUESTS"):
                raise PlayerokAccessError("Достигнут лимит запросов Playerok", 60) from None
            raise PlayerokAccessError("Playerok не подтвердил запрос") from None
        except (asyncio.TimeoutError, exceptions.NetworkError, exceptions.RequestTimeoutError):
            raise PlayerokAccessError("Сеть Playerok недоступна") from None
        except PlayerokAccessError:
            raise
        except Exception:
            raise PlayerokAccessError("Playerok не подтвердил запрос") from None

    async def get_me(self, force_reload=False):
        me = await self._read(self._account.get_me())
        if not isinstance(getattr(me, "id", None), str) or not me.id:
            raise PlayerokAccessError("Профиль Playerok не подтверждён")
        self._owner = me.id
        return me

    async def _item(self, item):
        from PyPlayerokAPI.models.item import Item, MyItem
        from PyPlayerokAPI.types.enums import ItemStatuses
        if item is None:
            return None
        if self._owner is None:
            await self.get_me()
        owner = getattr(getattr(item, "user", None), "id", None)
        if not owner or owner != self._owner:
            raise PlayerokAccessError("Владелец лота Playerok не подтверждён")
        status = _enum(ItemStatuses, getattr(item, "status", None))
        category = getattr(getattr(item, "category", None), "id", None)
        return MyItem.model_construct(
            id=item.id, name=item.name, description=item.description, status=status,
            user=item.user, category=SimpleNamespace(id=category),
        )

    async def _deal(self, deal):
        from PyPlayerokAPI.models.item import ItemDeal
        from PyPlayerokAPI.types.enums import ItemDealDirections, ItemDealStatuses
        raw = getattr(deal, "raw", {})
        if (not isinstance(raw, dict) or type(raw.get("hasProblem")) is not bool
                or not getattr(deal, "id", None)):
            raise PlayerokAccessError("Сделка Playerok не подтверждена")
        direction = _enum(ItemDealDirections, getattr(deal, "direction", None))
        status = _enum(ItemDealStatuses, getattr(deal, "status", None))
        if direction is None or status is None:
            raise PlayerokAccessError("Статус сделки Playerok неизвестен")
        item = getattr(deal, "item", None)
        if item is not None and not getattr(getattr(item, "user", None), "id", None):
            item_id = getattr(item, "id", None)
            if not isinstance(item_id, str) or not item_id:
                raise PlayerokAccessError("Лот сделки Playerok не подтверждён")
            if item_id not in self._items:
                fetched = await self._read(self._account.items.get(item_id=item_id))
                if getattr(fetched, "id", None) != item_id:
                    raise PlayerokAccessError("Лот сделки Playerok не совпадает")
                self._items[item_id] = fetched
            item = self._items[item_id]
        item = await self._item(item)
        if item is None:
            raise PlayerokAccessError("Лот сделки Playerok не подтверждён")
        result = ItemDeal.model_construct(
            id=deal.id, direction=direction, status=status, has_problem=raw["hasProblem"],
            item=item, chat=SimpleNamespace(id=deal.chat_id) if deal.chat_id else None,
            created_at=_iso(deal.created_at), completed_at=_iso(deal.completed_at),
        )
        # Количество единиц не считается числом цифровых наборов.
        result.__dict__["playerok_quantity"] = _quantity(deal)
        return result

    async def get_deal(self, deal_id):
        deal = await self._read(self._account.deals.get(deal_id))
        if getattr(deal, "id", None) != deal_id:
            raise PlayerokAccessError("Сделка Playerok не совпадает")
        return await self._deal(deal)

    async def get_deals(self, *, count, statuses=None, direction=None, after_cursor=None):
        if statuses is not None or getattr(direction, "name", None) != "OUT" or not 1 <= count <= 24:
            raise ValueError("Разрешено чтение только исходящих сделок Playerok")
        if self._owner is None:
            await self.get_me()
        page = await self._read(self._account.deals.search(
            filter={"userId": self._owner, "direction": "OUT"}, first=count, after=after_cursor,
        ))
        if type(page.total_count) is not int or page.total_count < len(page.items):
            raise PlayerokAccessError("Число сделок Playerok не подтверждено")
        deals = [await self._deal(deal) for deal in page.items]
        return SimpleNamespace(deals=deals, total_count=page.total_count, page_info=SimpleNamespace(
            has_next_page=page.has_next_page, end_cursor=page.end_cursor,
        ))

    async def get_deal_summaries(self, *, count, direction, after_cursor=None):
        """Сводка продавца без загрузки лота, который мог быть удалён."""
        from PyPlayerokAPI.types.enums import ItemDealDirections, ItemDealStatuses
        if getattr(direction, "name", None) != "OUT" or type(count) is not int or not 1 <= count <= 24:
            raise ValueError("Разрешено чтение только исходящих сделок Playerok")
        if self._owner is None:
            await self.get_me()
        page = await self._read(self._account.deals.search(
            filter={"userId": self._owner, "direction": "OUT"}, first=count, after=after_cursor,
        ))
        if type(page.total_count) is not int or page.total_count < len(page.items):
            raise PlayerokAccessError("Число сделок Playerok не подтверждено")
        rows = []
        for deal in page.items:
            status = _enum(ItemDealStatuses, getattr(deal, "status", None))
            if (not isinstance(getattr(deal, "id", None), str) or not deal.id
                    or _enum(ItemDealDirections, getattr(deal, "direction", None)) != ItemDealDirections.OUT
                    or status is None or type(getattr(deal, "raw", {}).get("hasProblem")) is not bool):
                raise PlayerokAccessError("Сводка сделки Playerok не подтверждена")
            rows.append(SimpleNamespace(id=deal.id, status=status, has_problem=deal.has_problem,
                                        created_at=_iso(getattr(deal, "created_at", None)),
                                        item=None, playerok_quantity=_quantity(deal)))
        return SimpleNamespace(deals=rows, total_count=page.total_count, page_info=SimpleNamespace(
            has_next_page=page.has_next_page, end_cursor=page.end_cursor,
        ))

    async def get_item(self, *, id):
        item = await self._read(self._account.items.get(item_id=id))
        return await self._item(item)

    async def get_chats(self, *, count, type=None, status=None, after_cursor=None):
        if type is not None or status is not None or not 1 <= count <= 24:
            raise ValueError("Некорректный запрос чатов Playerok")
        page = await self._read(self._account.chats.search(first=count, after=after_cursor))
        chats = [SimpleNamespace(id=c.id, last_message=c.last_message,
                                 users=c.participants, unread_messages_counter=c.unread_messages_counter)
                 for c in page.items]
        return SimpleNamespace(chats=chats)

    async def get_chat_messages(self, chat_id, *, count, after_cursor=None):
        if not 1 <= count <= 24:
            raise ValueError("Некорректный размер страницы Playerok")
        page = await self._read(self._account.chats.messages(chat_id, limit=count, after=after_cursor))
        messages = [SimpleNamespace(id=m.id, text=m.text, user=m.user, chat_id=m.chat_id,
                                    event=m.event, event_by_user=m.event_by_user,
                                    event_to_user=m.event_to_user, created_at=_iso(m.created_at))
                    for m in page.items]
        return SimpleNamespace(messages=messages)

    async def close(self):
        try:
            await self._account.aclose()
        finally:
            if self._http is not None:
                await self._http.aclose()
            for logger, filter_ in self._log_filters:
                logger.removeFilter(filter_)
            self._log_filters.clear()
