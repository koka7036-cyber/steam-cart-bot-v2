"""Common read-only supplier interface; it never places orders."""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Protocol

@dataclass(frozen=True)
class SupplierItem:
    supplier: str
    product_id: str
    name: str
    unit_price: Decimal | None
    currency: str | None
    stock: int | None

@dataclass(frozen=True)
class SupplierSnapshot:
    supplier: str
    balance: Decimal | None
    currency: str | None
    items: tuple[SupplierItem, ...]

class ReadOnlySupplier(Protocol):
    def snapshot(self) -> SupplierSnapshot: ...

def normalize_item(*, supplier: str, product_id: object, name: object, price: object | None, currency: object | None, stock: object | None) -> SupplierItem:
    if not isinstance(supplier, str) or not supplier.strip() or not isinstance(product_id, str) or not product_id.strip() or not isinstance(name, str) or not name.strip():
        raise ValueError("supplier, product_id and name are required")
    parsed = None
    if price is not None:
        try: parsed = Decimal(str(price))
        except (InvalidOperation, ValueError, TypeError): raise ValueError("invalid price") from None
        if not parsed.is_finite() or parsed < 0: raise ValueError("invalid price")
    if currency is not None and (not isinstance(currency, str) or not currency.strip()): raise ValueError("invalid currency")
    if stock is not None and (not isinstance(stock, int) or isinstance(stock, bool) or stock < 0): raise ValueError("invalid stock")
    return SupplierItem(supplier.strip(), product_id.strip(), name.strip(), parsed, currency.strip().upper() if isinstance(currency,str) else None, stock)

def build_snapshot(*, supplier: str, balance: object | None, currency: object | None, items: tuple[SupplierItem, ...]) -> SupplierSnapshot:
    if not isinstance(supplier, str) or not supplier.strip() or not isinstance(items, tuple): raise ValueError("invalid snapshot")
    parsed = None
    if balance is not None:
        try: parsed=Decimal(str(balance))
        except (InvalidOperation, ValueError, TypeError): raise ValueError("invalid balance") from None
        if not parsed.is_finite() or parsed < 0: raise ValueError("invalid balance")
    if currency is not None and (not isinstance(currency,str) or not currency.strip()): raise ValueError("invalid currency")
    if not all(isinstance(i,SupplierItem) and i.supplier == supplier for i in items): raise ValueError("items belong to another supplier")
    return SupplierSnapshot(supplier.strip(),parsed,currency.strip().upper() if isinstance(currency,str) else None,items)
