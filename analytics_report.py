"""Read-only aggregation of explicit sales, profit, and stock metrics."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from demand_model import DemandSummary
from stock_model import StockSnapshot

@dataclass(frozen=True)
class AnalyticsReport:
    revenue: Decimal
    cost: Decimal
    profit: Decimal
    margin: Decimal | None
    orders: int
    average_order_value: Decimal | None
    stock_available: int
    stock_reserved: int | None

def build_analytics_report(sales: tuple[tuple[object,object,object], ...], stock: StockSnapshot, demand: DemandSummary) -> AnalyticsReport:
    revenue=Decimal(0); cost=Decimal(0)
    for sale_revenue, sale_cost, quantity in sales:
        r=Decimal(str(sale_revenue)); c=Decimal(str(sale_cost))
        if not r.is_finite() or not c.is_finite() or r<0 or c<0 or not isinstance(quantity,int) or isinstance(quantity,bool) or quantity<1: raise ValueError("invalid sale")
        revenue+=r; cost+=c
    profit=revenue-cost
    return AnalyticsReport(revenue,cost,profit,profit/revenue if revenue else None,len(sales),revenue/len(sales) if sales else None,stock.available_quantity,stock.reserved_quantity)
