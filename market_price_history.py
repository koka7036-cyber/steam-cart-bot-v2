"""Local persistence of supplied market price observations."""

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext

from market_model import РыночноеПредложение


@dataclass(frozen=True)
class PriceObservation:
    source: str
    offer_id: str
    product_id: str
    observed_at: datetime
    price: Decimal
    currency: str


@dataclass(frozen=True)
class PriceHistory:
    observations: tuple[PriceObservation, ...]
    price_change: Decimal | None
    unavailable_reason: str | None


@dataclass(frozen=True)
class PriceRangeSummary:
    count: int
    minimum_price: Decimal | None
    maximum_price: Decimal | None
    latest_price: Decimal | None
    price_change: Decimal | None


def record_price_observation(
    connection: sqlite3.Connection,
    offer: РыночноеПредложение,
    *,
    observed_at: datetime,
) -> None:
    """Store one observed price; the caller owns the connection and transaction.

    The caller verifies the offer and observation time. No market data is fetched
    and no action is authorized. Repeated observations of the same offer at the
    same instant are rejected rather than overwritten.
    """
    if not isinstance(connection, sqlite3.Connection):
        raise ValueError("connection must be a SQLite connection")
    if not isinstance(offer, РыночноеПредложение):
        raise ValueError("offer must be a market offer")
    for name in ("источник", "идентификатор_предложения", "идентификатор_товара"):
        value = getattr(offer, name)
        if not isinstance(value, str) or not value or value != value.strip():
            raise ValueError(f"{name} must be a non-empty exact identifier")
    if not isinstance(offer.цена, Decimal) or not offer.цена.is_finite() or offer.цена < 0:
        raise ValueError("price must be a finite non-negative Decimal")
    if not isinstance(offer.валюта, str) or not offer.валюта.strip():
        raise ValueError("currency must be a non-empty string")
    if not isinstance(observed_at, datetime) or observed_at.utcoffset() is None:
        raise ValueError("observed_at must be a timezone-aware datetime")

    connection.execute(
        """CREATE TABLE IF NOT EXISTS market_price_observations (
            source TEXT NOT NULL,
            offer_id TEXT NOT NULL,
            product_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            price TEXT NOT NULL,
            currency TEXT NOT NULL,
            PRIMARY KEY (source, offer_id, product_id, observed_at)
        )"""
    )
    connection.execute(
        """INSERT INTO market_price_observations
           (source, offer_id, product_id, observed_at, price, currency)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            offer.источник,
            offer.идентификатор_предложения,
            offer.идентификатор_товара,
            observed_at.astimezone(timezone.utc).isoformat(timespec="microseconds"),
            str(offer.цена),
            offer.валюта.strip().upper(),
        ),
    )


def read_price_history(
    connection: sqlite3.Connection, *, product_id: str
) -> PriceHistory:
    """Read observations and compare endpoints of the same offer and currency.

    The result is descriptive only. No change is calculated for fewer than two
    observations or when the endpoints are from different offers or currencies.
    A missing history table and invalid stored data are reported as errors.
    """
    if not isinstance(connection, sqlite3.Connection):
        raise ValueError("connection must be a SQLite connection")
    if not isinstance(product_id, str) or not product_id or product_id != product_id.strip():
        raise ValueError("product_id must be a non-empty exact identifier")

    rows = connection.execute(
        """SELECT source, offer_id, product_id, observed_at, price, currency
           FROM market_price_observations WHERE product_id = ?
           ORDER BY observed_at, source, offer_id""",
        (product_id,),
    )
    history = _parse_observations(rows)
    if len(history) < 2:
        return PriceHistory(history, None, "insufficient_observations")
    first, last = history[0], history[-1]
    if (first.source, first.offer_id, first.currency) != (last.source, last.offer_id, last.currency):
        return PriceHistory(history, None, "incomparable_observations")

    return PriceHistory(history, _price_change(first.price, last.price), None)


def summarize_price_range(
    connection: sqlite3.Connection,
    *,
    product_id: str,
    source: str,
    offer_id: str,
    currency: str,
    start: datetime,
    end: datetime,
) -> PriceRangeSummary:
    """Summarize one offer and currency in the half-open interval [start, end).

    Zero observations yield None for all prices; one yields prices but no
    change. This describes recorded observations, not current market prices.
    """
    if not isinstance(connection, sqlite3.Connection):
        raise ValueError("connection must be a SQLite connection")
    for name, value in (("product_id", product_id), ("source", source), ("offer_id", offer_id)):
        if not isinstance(value, str) or not value or value != value.strip():
            raise ValueError(f"{name} must be a non-empty exact identifier")
    if not isinstance(currency, str) or not currency.strip():
        raise ValueError("currency must be a non-empty string")
    for name, value in (("start", start), ("end", end)):
        if not isinstance(value, datetime) or value.utcoffset() is None:
            raise ValueError(f"{name} must be a timezone-aware datetime")
    start_utc = start.astimezone(timezone.utc)
    end_utc = end.astimezone(timezone.utc)
    if start_utc >= end_utc:
        raise ValueError("start must be earlier than end")

    rows = connection.execute(
        """SELECT source, offer_id, product_id, observed_at, price, currency
           FROM market_price_observations
           WHERE product_id = ? AND source = ? AND offer_id = ? AND currency = ?
             AND observed_at >= ? AND observed_at < ?
           ORDER BY observed_at""",
        (
            product_id, source, offer_id, currency.strip().upper(),
            start_utc.isoformat(timespec="microseconds"),
            end_utc.isoformat(timespec="microseconds"),
        ),
    )
    observations = _parse_observations(rows)
    if not observations:
        return PriceRangeSummary(0, None, None, None, None)
    prices = [observation.price for observation in observations]
    change = _price_change(prices[0], prices[-1]) if len(prices) >= 2 else None
    return PriceRangeSummary(len(prices), min(prices), max(prices), prices[-1], change)


def _parse_observations(rows: sqlite3.Cursor) -> tuple[PriceObservation, ...]:
    observations = []
    for source, offer_id, stored_product_id, timestamp, price, currency in rows:
        for value in (source, offer_id, stored_product_id, currency):
            if not isinstance(value, str) or not value or value != value.strip():
                raise ValueError("invalid stored observation identifier or currency")
        if currency != currency.upper() or not isinstance(timestamp, str) or not isinstance(price, str):
            raise ValueError("invalid stored observation format")
        try:
            observed_at = datetime.fromisoformat(timestamp)
            amount = Decimal(price)
        except (ValueError, InvalidOperation) as exc:
            raise ValueError("invalid stored observation timestamp or price") from exc
        if (
            observed_at.utcoffset() is None
            or observed_at.astimezone(timezone.utc).isoformat(timespec="microseconds") != timestamp
            or not amount.is_finite()
            or amount < 0
        ):
            raise ValueError("invalid stored observation timestamp or price")
        observations.append(
            PriceObservation(source, offer_id, stored_product_id, observed_at, amount, currency)
        )

    return tuple(observations)


def _price_change(first: Decimal, last: Decimal) -> Decimal:
    with localcontext() as context:
        context.prec = 10 + sum(
            len(value.as_tuple().digits) + abs(value.as_tuple().exponent)
            for value in (first, last)
        )
        return last - first
