"""Pure demand metrics from explicit completed-sale timestamps."""
from __future__ import annotations
from dataclasses import dataclass
from collections.abc import Iterable

@dataclass(frozen=True)
class DemandSummary:
    period_seconds: int
    sales_count: int
    sets_sold: int
    sales_per_day: float
    sets_per_day: float
    average_sets_per_sale: float

def summarize_demand(events: Iterable[tuple[int, int]], *, period_seconds: int) -> DemandSummary:
    if not isinstance(period_seconds,int) or isinstance(period_seconds,bool) or period_seconds<=0: raise ValueError("period_seconds must be positive")
    sales=sets=0
    for timestamp, quantity in events:
        if not isinstance(timestamp,int) or isinstance(timestamp,bool) or timestamp<0: raise ValueError("timestamp must be non-negative integer")
        if not isinstance(quantity,int) or isinstance(quantity,bool) or quantity<=0: raise ValueError("quantity must be positive integer")
        sales+=1; sets+=quantity
    days=period_seconds/86400
    return DemandSummary(period_seconds,sales,sets,sales/days,sets/days,sets/sales if sales else 0.0)
