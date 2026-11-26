"""Immutable, in-memory market history helpers."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from market_model import СнимокРынка

@dataclass(frozen=True)
class MarketHistoryPoint:
    timestamp: int
    minimum_price: Decimal | None
    offer_count: int

def append_market_point(history: tuple[MarketHistoryPoint, ...], snapshot: СнимокРынка, *, timestamp: int) -> tuple[MarketHistoryPoint, ...]:
    if not isinstance(timestamp,int) or isinstance(timestamp,bool) or timestamp<0: raise ValueError("timestamp must be non-negative integer")
    if history and timestamp < history[-1].timestamp: raise ValueError("history timestamps must be ordered")
    return history + (MarketHistoryPoint(timestamp,snapshot.минимальная_цена,snapshot.количество_предложений),)

def price_change(history: tuple[MarketHistoryPoint, ...]) -> Decimal | None:
    prices=[p.minimum_price for p in history if p.minimum_price is not None]
    if len(prices)<2: return None
    return prices[-1]-prices[-2]
