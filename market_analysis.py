"""Evidence-only market analysis; no recommendations to change prices."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from market_history import MarketHistoryPoint

@dataclass(frozen=True)
class MarketAnalysis:
    minimum_price: Decimal | None
    latest_price: Decimal | None
    price_change: Decimal | None
    observations: int
    offer_count_latest: int | None

def analyze_market(history: tuple[MarketHistoryPoint, ...]) -> MarketAnalysis:
    if not isinstance(history, tuple) or not all(isinstance(p, MarketHistoryPoint) for p in history): raise ValueError("history must contain market points")
    prices=[p.minimum_price for p in history if p.minimum_price is not None]
    latest=history[-1].minimum_price if history else None
    change=(prices[-1]-prices[-2]) if len(prices)>=2 else None
    return MarketAnalysis(min(prices) if prices else None,latest,change,len(history),history[-1].offer_count if history else None)
