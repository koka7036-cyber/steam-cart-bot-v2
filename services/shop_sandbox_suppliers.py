"""Пробное сравнение двух локальных каталогов без закупок и сетевых запросов."""
from decimal import Decimal

from profit_model import РасходыТовара
from services.local_shop_sandbox import ЛокальныйПоставщик
from supplier_model import (
    КандидатПоставщика, СостояниеКаталога, ТоварПоставщика,
    рекомендовать_поставщиков, сравнить_поставщиков, получить_каталог_безопасно,
)

ПОСТАВЩИКИ = ("A", "B")
# Показатели надёжности заданы для демонстрации, они не измерены на площадках.
_ПРИМЕРЫ = {
    "A": ("60", 5, "12", "0.98", "0.01", "0.02"),
    "B": ("72", 10, "2", "0.995", "0.005", "0.01"),
}


def сравнить_в_песочнице(количество: int, таймауты: set[str]) -> list[dict]:
    if type(количество) is not int or not 1 <= количество <= 20 or not таймауты <= set(ПОСТАВЩИКИ):
        raise ValueError("Некорректные параметры пробного сравнения")
    rows = []
    candidates = []
    for name in ПОСТАВЩИКИ:
        price, stock, hours, success, returns, risk = _ПРИМЕРЫ[name]
        item = ТоварПоставщика(name, "demo-product", "Демонстрационный товар", Decimal(price), "RUB", stock)
        provider = ЛокальныйПоставщик(
            name, (item,), ошибка=TimeoutError() if name in таймауты else None,
        )
        catalog = получить_каталог_безопасно(provider)
        row = {"supplier": name, "status": "", "cost": None, "profit": None, "recommended": False,
               "lead_hours": None, "success": None}
        rows.append(row)
        if catalog.состояние != СостояниеКаталога.УСПЕХ:
            row["status"] = "Таймаут каталога" if name in таймауты else "Ошибка каталога"
            continue
        product = catalog.товары[0]
        if product.доступно is None or product.доступно < количество:
            row["status"] = "Недостаточно товара"
            continue
        candidates.append(КандидатПоставщика(
            name, product.цена_единицы, product.доступно, Decimal(hours), Decimal(success),
            Decimal(returns), Decimal(risk), product.валюта,
            оптовые_цены=product.оптовые_цены, ставка_комиссии_поставщика=Decimal("0.05"),
        ))
    expenses = РасходыТовара(0, комиссия_продажи=Decimal("0.10"))
    evaluations = сравнить_поставщиков(candidates, expenses, Decimal("100"), количество, "RUB")
    recommendations = рекомендовать_поставщиков(candidates, expenses, Decimal("100"), количество, "RUB")
    by_name = {row["supplier"]: row for row in rows}
    for evaluation in evaluations:
        row = by_name[evaluation.кандидат.имя]
        row.update(cost=f"{evaluation.себестоимость:.2f}", profit=f"{evaluation.прибыль:.2f}",
                   lead_hours=str(evaluation.кандидат.срок_часов),
                   success=f"{evaluation.кандидат.успешность * 100:.2f}",
                   recommended=evaluation in recommendations)
        row["status"] = "Рекомендация DRY RUN" if row["recommended"] else "Не рекомендован"
    return rows
