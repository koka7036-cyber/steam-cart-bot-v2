"""Выполнение только локальных расчётов цен по расписанию."""
from __future__ import annotations

from services.platform_pricing_http import parse_product_filter, parse_query, validate_response
from services.pricing_schedule import PricingScheduleConflict


def run_due(store, preview_for_query, *, now=None):
    """Обработать не более одного срока. Возвращает только безопасные метаданные.

    Ошибка расчёта откладывает повтор. Ошибки хранилища передаются вызывающему
    коду. Устаревший захват не может записать результат.
    """
    claim = store.claim(now=now)
    if claim is None:
        return None

    def result(status):
        return {"id": claim["id"], "slot": claim["slot"], "status": status}

    try:
        query = claim["config"]
        limit, mode, _, fees, _, _ = parse_query(query)
        product_id = parse_product_filter(query)
        preview = validate_response(preview_for_query(query), limit, mode, fees)
        if product_id is not None and any(row["товар_id"] != product_id for row in preview["строки"]):
            raise ValueError("Расчёт относится к другому товару")
        if not preview["строки"]:
            raise ValueError("Нет товаров для расчёта")
    except Exception:
        try:
            deferred = store.retry(claim, now=now)
        except PricingScheduleConflict:
            return result("conflict")
        return result("retry" if deferred else "conflict")

    try:
        store.complete(claim, preview, now=now)
    except PricingScheduleConflict:
        return result("conflict")
    return result("completed")
