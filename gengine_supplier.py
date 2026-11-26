"""Read-only client for authorized G-Engine supplier account access."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

import requests


DEFAULT_BASE_URL = "https://api.g-engine.net/v2.1"


class GEngineApiError(RuntimeError):
    """Sanitized provider error; never contains request headers or raw bodies."""


@dataclass(frozen=True)
class GEngineProduct:
    product_id: int
    name: str
    price: str | None
    stock: int | None


@dataclass(frozen=True)
class GEngineProductPage:
    items: tuple[GEngineProduct, ...]
    total: int
    has_more: bool


class GEngineClient:
    """Read the wallet and key catalog; this client has no purchase methods."""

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
            raise GEngineApiError("Ключ G-Engine API не настроен.")
        if not isinstance(base_url, str) or not base_url.startswith("https://"):
            raise ValueError("G-Engine API requires an HTTPS base URL.")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("Timeout must be a positive number.")
        self._api_key = key
        self._base_url = base_url.rstrip("/")
        self._timeout = float(timeout)
        self._session = session or requests.Session()

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            response = self._session.get(
                f"{self._base_url}/{path.lstrip('/')}",
                params=params or {},
                headers={"X-API-Key": self._api_key},
                timeout=self._timeout,
                allow_redirects=False,
            )
        except requests.RequestException as exc:
            raise GEngineApiError(
                f"G-Engine API недоступен ({type(exc).__name__})."
            ) from None
        if response.status_code == 429:
            raise GEngineApiError("G-Engine API ограничил частоту запросов (HTTP 429).")
        if response.status_code < 200 or response.status_code >= 300:
            raise GEngineApiError(f"G-Engine API вернул HTTP {response.status_code}.")
        try:
            payload = response.json()
        except ValueError:
            raise GEngineApiError("G-Engine API вернул некорректный JSON.") from None
        if isinstance(payload, dict) and payload.get("success") is False:
            raise GEngineApiError("G-Engine API отклонил запрос.")
        return payload

    def get_balance(self) -> tuple[str, str]:
        payload = self._get("users/balance")
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            raise GEngineApiError("G-Engine API вернул некорректный баланс.")
        try:
            balance = Decimal(str(data.get("balance")))
        except (InvalidOperation, ValueError):
            raise GEngineApiError("G-Engine API вернул некорректный баланс.") from None
        if not balance.is_finite() or balance < 0:
            raise GEngineApiError("G-Engine API вернул некорректный баланс.")
        currency = data.get("currency")
        if not isinstance(currency, str) or not currency.strip() or len(currency) > 12:
            raise GEngineApiError("G-Engine API вернул некорректную валюту.")
        return format(balance, "f"), currency.strip()

    @staticmethod
    def _parse_product(raw: Any) -> GEngineProduct:
        if not isinstance(raw, dict):
            raise GEngineApiError("G-Engine API вернул некорректный товар.")
        product_id = raw.get("id")
        name = raw.get("name")
        if isinstance(product_id, bool) or not isinstance(product_id, int) or product_id < 1:
            raise GEngineApiError("G-Engine API вернул некорректный ID товара.")
        if not isinstance(name, str) or not name.strip():
            raise GEngineApiError("G-Engine API вернул товар без названия.")
        price_value = raw.get("price")
        price = None
        if price_value is not None:
            try:
                amount = Decimal(str(price_value))
            except (InvalidOperation, ValueError):
                raise GEngineApiError("G-Engine API вернул некорректную цену.") from None
            if not amount.is_finite() or amount < 0:
                raise GEngineApiError("G-Engine API вернул некорректную цену.")
            price = format(amount, "f")
        return GEngineProduct(product_id, name.strip()[:160], price, None)

    def list_products(self, *, limit: int = 10, offset: int = 0) -> GEngineProductPage:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
            raise ValueError("Limit must be between 1 and 50.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("Offset must be a non-negative integer.")
        payload = self._get("keys/storefront", {"limit": limit, "offset": offset})
        if not isinstance(payload, dict):
            raise GEngineApiError("G-Engine API вернул некорректный каталог.")
        raw_items = payload.get("items")
        total = payload.get("total")
        if (
            not isinstance(raw_items, list)
            or isinstance(total, bool)
            or not isinstance(total, int)
            or total < 0
        ):
            raise GEngineApiError("G-Engine API вернул некорректный каталог.")
        items = tuple(self._parse_product(item) for item in raw_items[:limit])
        return GEngineProductPage(items, total, offset + len(items) < total)
