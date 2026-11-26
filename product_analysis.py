"""Evidence-only product analysis; no forecast or trading decision."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from analytics_report import AnalyticsReport
from market_history import MarketHistoryPoint

@dataclass(frozen=True)
class ProductAnalysis:
    product_id: str
    revenue: Decimal
    profit: Decimal
    margin: Decimal | None
    market_minimum: Decimal | None
    market_offers: int
    findings: tuple[str, ...]

def analyze_product(product_id: str, report: AnalyticsReport, history: tuple[MarketHistoryPoint, ...]) -> ProductAnalysis:
    if not isinstance(product_id, str) or not product_id.strip(): raise ValueError("product_id is required")
    if not isinstance(report, AnalyticsReport) or not isinstance(history, tuple) or not all(isinstance(p, MarketHistoryPoint) for p in history): raise ValueError("report and history are required")
    minimum=min((p.minimum_price for p in history if p.minimum_price is not None), default=None)
    offers=sum(p.offer_count for p in history)
    findings=("Недостаточно рыночных данных для прогноза.",) if not history else (f"Наблюдений рынка: {len(history)}.",)
    return ProductAnalysis(product_id.strip(), report.revenue, report.profit, report.margin, minimum, offers, findings)
