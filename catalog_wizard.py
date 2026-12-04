"""Validated step-by-step catalog draft; no external operations."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from decimal_limits import is_within_monetary_range
from product_model import Product

FIELDS = (
    ("product_id", "ID товара"),
    ("category", "Категория"),
    ("name", "Название"),
    ("source", "Источник"),
    ("source_product_id", "ID товара у источника"),
    ("purchase_price", "Закупочная цена"),
    ("sale_price", "Цена продажи"),
    ("currency", "Валюта (например RUB)"),
    ("quantity", "Количество (целое неотрицательное)"),
    ("delivery_method", "Способ выдачи"),
    ("risk_level", "Уровень риска"),
)


def _validate(field_name: str, value: str) -> str:
    text = value.strip()
    if not text:
        raise ValueError("Значение не может быть пустым.")
    if field_name in {"purchase_price", "sale_price"}:
        try:
            number = Decimal(text)
        except (InvalidOperation, ValueError):
            raise ValueError("Введите корректное неотрицательное число.") from None
        if not is_within_monetary_range(number) or number < 0:
            raise ValueError("Введите корректное неотрицательное число.")
        return str(number)
    if field_name == "quantity":
        try:
            quantity = int(text)
        except ValueError:
            raise ValueError("Введите целое неотрицательное число.") from None
        if quantity < 0:
            raise ValueError("Введите целое неотрицательное число.")
        return str(quantity)
    if field_name == "currency":
        return text.upper()
    return text


@dataclass
class CatalogWizardDraft:
    stage: int = 0
    values: dict[str, str] = field(default_factory=dict)

    @property
    def current_field(self) -> str:
        return FIELDS[self.stage][0]

    def prompt(self) -> str:
        number = self.stage + 1
        label = FIELDS[self.stage][1]
        return f"📚 Добавление товара {number}/{len(FIELDS)}\n{label}:\n/cancel — отменить"

    def advance(self, value: str) -> tuple[str | None, Product | None]:
        field_name = self.current_field
        normalized = _validate(field_name, value)
        self.values[field_name] = normalized
        self.stage += 1
        if self.stage < len(FIELDS):
            return self.prompt(), None
        product = Product(
            self.values["product_id"], self.values["category"], self.values["name"],
            self.values["source"], self.values["source_product_id"],
            Decimal(self.values["purchase_price"]), Decimal(self.values["sale_price"]),
            self.values["currency"], int(self.values["quantity"]),
            self.values["delivery_method"], self.values["risk_level"],
        )
        return None, product
