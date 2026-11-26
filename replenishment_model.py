"""Read-only stock replenishment preview."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from stock_model import StockSnapshot
from stock_thresholds import StockThresholds

@dataclass(frozen=True)
class ReplenishmentPreview:
    product_id: str
    quantity: int
    estimated_budget: Decimal
    status: str
    reason: str
    actionable: bool = False

def preview_replenishment(product_id: str, stock: StockSnapshot, thresholds: StockThresholds, unit_price: object, *, budget: object | None = None) -> ReplenishmentPreview:
    if not isinstance(product_id,str) or not product_id.strip(): raise ValueError("product_id must be non-empty")
    if not isinstance(stock,StockSnapshot) or not isinstance(thresholds,StockThresholds): raise ValueError("stock and thresholds are required")
    price=Decimal(str(unit_price)); limit=None if budget is None else Decimal(str(budget))
    if not price.is_finite() or price<0 or (limit is not None and (not limit.is_finite() or limit<0)): raise ValueError("price and budget must be non-negative")
    if stock.available_quantity >= thresholds.minimum_quantity: return ReplenishmentPreview(product_id,0,Decimal(0),"not_needed","minimum_not_reached")
    quantity=thresholds.target_quantity-stock.available_quantity
    total=price*quantity
    if limit is not None and total>limit: return ReplenishmentPreview(product_id,quantity,total,"stopped","budget_limit")
    return ReplenishmentPreview(product_id,quantity,total,"preview","target_replenishment")
