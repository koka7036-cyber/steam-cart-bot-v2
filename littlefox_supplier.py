"""Read-only client for the LittleFox digital-goods supplier API."""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

import requests


DEFAULT_BASE_URL = "https://littlefox-api.ru/api/v1"
SUPPORTED_CURRENCIES = {"RUB", "USD"}
SUPPORTED_LANGUAGES = {"ru", "en"}


class LittleFoxApiError(RuntimeError):
    """Sanitized provider error; never contains request headers or raw responses."""


@dataclass(frozen=True)
class LittleFoxAccount:
    username: str
    balance: str
    held: str
    currency: str
    requests_per_minute: int | None
    api_access: str


@dataclass(frozen=True)
class LittleFoxProduct:
    product_id: int
    name: str
    price: str
    price_kopeks: int
    currency: str
    stock: int | None
    stock_unlimited: bool
    available: bool
    category: str


@dataclass(frozen=True)
class LittleFoxProductPage:
    items: tuple[LittleFoxProduct, ...]
    page: int
    limit: int
    total: int
    pages: int
    has_more: bool


def _integer(value: Any, *, allow_none: bool = False) -> int | None:
    if allow_none and value is None:
        return None
    if isinstance(value, bool):
        raise LittleFoxApiError("LittleFox API returned invalid numeric data.")
    if isinstance(value, int) and value >= 0:
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    raise LittleFoxApiError("LittleFox API returned invalid numeric data.")


def _text(value: Any, *, default: str = "") -> str:
    return value.strip()[:160] if isinstance(value, str) else default


def _format_kopeks(value: int) -> str:
    return f"{value // 100}.{value % 100:02d}"


class LittleFoxClient:
    """Read account/catalog data; this client intentionally has no purchase method."""

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 12.0,
        session: Any = None,
    ) -> None:
        key = api_key.strip() if isinstance(api_key, str) else ""
        if not key:
            raise LittleFoxApiError("Ключ LittleFox API не настроен.")
        if not isinstance(base_url, str) or not base_url.startswith("https://"):
            raise ValueError("LittleFox API requires an HTTPS base URL.")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("Timeout must be a positive number.")
        self._api_key = key
        self._base_url = base_url.rstrip("/")
        self._timeout = float(timeout)
        self._session = session or requests.Session()

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._session.get(
                f"{self._base_url}/{path.lstrip('/')}",
                params=params,
                headers={"Authorization": f"Bearer {self._api_key}"},
                timeout=self._timeout,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise LittleFoxApiError(
                f"LittleFox API недоступен ({type(exc).__name__})."
            ) from None

        if response.status_code == 429:
            raise LittleFoxApiError("LittleFox API ограничил частоту запросов (HTTP 429).")
        if response.status_code < 200 or response.status_code >= 300:
            raise LittleFoxApiError(
                f"LittleFox API вернул HTTP {response.status_code}."
            )
        try:
            payload = response.json()
        except ValueError:
            raise LittleFoxApiError("LittleFox API вернул некорректный JSON.") from None
        if not isinstance(payload, dict) or payload.get("ok") is not True:
            error = payload.get("error") if isinstance(payload, dict) else None
            code = error.get("code") if isinstance(error, dict) else None
            if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", code):
                raise LittleFoxApiError(f"LittleFox API отклонил запрос ({code}).")
            raise LittleFoxApiError("LittleFox API отклонил запрос.")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise LittleFoxApiError("LittleFox API returned an invalid response shape.")
        return data

    def get_account(self, *, currency: str = "RUB") -> LittleFoxAccount:
        currency = currency.upper() if isinstance(currency, str) else ""
        if currency not in SUPPORTED_CURRENCIES:
            raise ValueError("Unsupported LittleFox currency.")
        data = self._get("me", {"currency": currency})
        limits = data.get("limits") if isinstance(data.get("limits"), dict) else {}
        rate = _integer(limits.get("requests_per_minute"), allow_none=True)
        balance = _integer(data.get("balance_kopeks"))
        held = _integer(data.get("held_kopeks"))
        return LittleFoxAccount(
            username=_text(data.get("username"), default="не указан"),
            balance=_text(data.get("balance"), default=_format_kopeks(balance)),
            held=_text(data.get("held"), default=_format_kopeks(held)),
            currency=_text(data.get("currency"), default=currency),
            requests_per_minute=rate,
            api_access=_text(data.get("api_access"), default="unknown"),
        )

    @staticmethod
    def _parse_product(raw: Any) -> LittleFoxProduct:
        if not isinstance(raw, dict):
            raise LittleFoxApiError("LittleFox API returned an invalid product.")
        product_id = _integer(raw.get("id"))
        price_kopeks = _integer(raw.get("price_kopeks"))
        if product_id < 1:
            raise LittleFoxApiError("LittleFox API returned an invalid product ID.")
        stock_unlimited = raw.get("stock_unlimited") is True
        stock = _integer(raw.get("stock"), allow_none=stock_unlimited)
        category_data = raw.get("category")
        category = _text(category_data.get("name")) if isinstance(category_data, dict) else ""
        currency = _text(raw.get("currency"), default="RUB").upper()
        if currency not in SUPPORTED_CURRENCIES:
            raise LittleFoxApiError("LittleFox API returned an unsupported currency.")
        name = _text(raw.get("name"))
        if not name:
            raise LittleFoxApiError("LittleFox API returned a product without a name.")
        return LittleFoxProduct(
            product_id=product_id,
            name=name,
            price=_text(raw.get("price"), default=_format_kopeks(price_kopeks)),
            price_kopeks=price_kopeks,
            currency=currency,
            stock=stock,
            stock_unlimited=stock_unlimited,
            available=raw.get("available") is True,
            category=category,
        )

    def list_products(
        self,
        *,
        page: int = 1,
        limit: int = 20,
        lang: str = "ru",
        currency: str = "RUB",
        available_only: bool = True,
    ) -> LittleFoxProductPage:
        if isinstance(page, bool) or not isinstance(page, int) or page < 1:
            raise ValueError("Page must be a positive integer.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100.")
        lang = lang.lower() if isinstance(lang, str) else ""
        currency = currency.upper() if isinstance(currency, str) else ""
        if lang not in SUPPORTED_LANGUAGES or currency not in SUPPORTED_CURRENCIES:
            raise ValueError("Unsupported LittleFox language or currency.")
        params: dict[str, Any] = {
            "page": page,
            "limit": limit,
            "lang": lang,
            "currency": currency,
        }
        if available_only:
            params["available"] = "true"
        data = self._get("products", params)
        raw_items = data.get("items")
        if not isinstance(raw_items, list):
            raise LittleFoxApiError("LittleFox API returned an invalid product page.")
        items = tuple(self._parse_product(item) for item in raw_items)
        result_page = _integer(data.get("page", page))
        result_limit = _integer(data.get("limit", limit))
        total = _integer(data.get("total", len(items)))
        pages = _integer(data.get("pages", 1))
        return LittleFoxProductPage(
            items=items,
            page=result_page,
            limit=result_limit,
            total=total,
            pages=pages,
            has_more=data.get("has_more") is True,
        )
