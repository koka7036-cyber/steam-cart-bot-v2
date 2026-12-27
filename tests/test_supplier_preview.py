import pytest

from supplier_preview import build_supplier_comparison, load_supplier_candidates, supplier_comparison_report


def candidate(name="cheap", price="10", available=2, lead_hours="1", success="1", returns="0", risk="0", currency="RUB", sale_currency="RUB", sale_price="20", required_quantity=1, wholesale_tiers=None, availability_confirmed=None, exchange_rate_to_sale=None):
    result = {"supplier": name, "price": price, "available": available, "lead_hours": lead_hours, "success": success, "returns": returns, "risk": risk, "currency": currency, "sale_currency": sale_currency, "sale_price": sale_price, "required_quantity": required_quantity}
    if wholesale_tiers is not None:
        result["wholesale_tiers"] = wholesale_tiers
    if availability_confirmed is not None:
        result["availability_confirmed"] = availability_confirmed
    if exchange_rate_to_sale is not None:
        result["exchange_rate_to_sale"] = exchange_rate_to_sale
    return result


def test_comparison_renders_nondominated_supplier():
    text = build_supplier_comparison([candidate()])
    assert "cheap" in text
    assert "прибыль 10" in text
    assert "цена продажи: <b>20 RUB</b>" in text
    assert "цена 10 RUB" in text
    assert "Только для просмотра · пробный расчёт" in text


def test_comparison_includes_supplier_and_sales_fees_for_each_unit():
    first = candidate("vendor-a", price="10", required_quantity=2)
    second = candidate("vendor-b", price="11", required_quantity=2)
    first.update(supplier_fee_rate="0.2", sale_fee_rate="0.1")
    second.update(sale_fee_rate="0.1")

    text = build_supplier_comparison([first, second])

    assert "себестоимость 24" in text
    assert "прибыль 12" in text
    assert "себестоимость 22" in text
    assert "прибыль 14" in text
    assert "комиссия поставщика" in text and "комиссия продажи" in text


def test_comparison_rejects_mismatched_sale_fees():
    with pytest.raises(ValueError, match="invalid"):
        build_supplier_comparison([candidate(), dict(candidate("other"), sale_fee_rate="0.1")])


@pytest.mark.parametrize(("sale_price", "label"), [
    ("10", "убыточно после комиссий"),
    ("12.5", "без прибыли после комиссий"),
])
def test_comparison_explains_why_confirmed_supplier_is_not_profitable(sale_price, label):
    row = dict(candidate(sale_price=sale_price), sale_fee_rate="0.2")
    text = build_supplier_comparison([row])

    assert label in text
    assert "Нет вариантов с положительной расчётной прибылью." in text


def test_empty_supplier_comparison_uses_russian_read_only_notice():
    text = build_supplier_comparison([])

    assert "Только для просмотра: закупка и импорт не выполнялись." in text
    assert "Read-only" not in text
    assert "DRY RUN" not in text


def test_structured_report_recalculates_quantity_without_mutating_candidates():
    rows = [
        candidate("А", price="10", available=2, availability_confirmed=True),
        candidate("Б", price="12", available=5, availability_confirmed=True),
        candidate("В", price="1", available=100, availability_confirmed=False),
    ]
    report = supplier_comparison_report(rows, 3)
    assert report["количество"] == 3 and report["валюта"] == "RUB"
    by_name = {row["поставщик"]: row for row in report["строки"]}
    assert by_name["А"]["состояние"] == "Недостаточно товара"
    assert by_name["Б"]["рекомендован"] and by_name["Б"]["прибыль"] == "24"
    assert by_name["В"]["состояние"] == "Остаток не подтверждён"
    assert all(row["required_quantity"] == 1 for row in rows)


def test_report_withholds_recommendation_for_missing_metrics_and_rejects_bad_quantity():
    row = candidate(availability_confirmed=True)
    del row["success"]
    report = supplier_comparison_report([row])
    assert report["строки"][0]["успешность"] is None
    assert report["строки"][0]["состояние"] == "Недостаточно показателей"
    assert not report["строки"][0]["рекомендован"]
    for quantity in (0, -1, 10001, True, "2"):
        with pytest.raises(ValueError):
            supplier_comparison_report([row], quantity)
    with pytest.raises(ValueError):
        supplier_comparison_report([candidate(required_quantity=10001)])
    with pytest.raises(ValueError):
        supplier_comparison_report([candidate(sale_price="1e999999999")])


def test_report_redacts_supplier_name(monkeypatch):
    token = "synthetic-supplier-secret-token"
    monkeypatch.setenv("SUPPLIER_TOKEN", token)
    report = supplier_comparison_report([candidate(name="Поставщик " + token, availability_confirmed=True)])
    assert token not in repr(report)
    assert "[REDACTED]" in report["строки"][0]["поставщик"]


def test_unavailable_candidate_is_excluded_with_reason():
    text = build_supplier_comparison([candidate("out-of-stock", available=0)])
    assert "Нет доступных кандидатов" in text
    assert "out-of-stock" in text
    assert "недостаточный остаток: 0 из 1 шт." in text


def test_insufficient_foreign_stock_does_not_hide_comparable_supplier():
    text = build_supplier_comparison([
        candidate("foreign-short", available=1, currency="USD", required_quantity=2),
        candidate("local-ready", available=2, required_quantity=2),
    ])
    assert "foreign-short" in text and "недостаточный остаток: 1 из 2 шт." in text
    assert "local-ready" in text and "прибыль 20" in text


def test_missing_file_is_empty(tmp_path):
    assert load_supplier_candidates(tmp_path / "missing.json") == ()


def test_corrupt_file_fails_closed(tmp_path):
    path = tmp_path / "candidates.json"
    path.write_text("bad", encoding="utf-8")
    with pytest.raises(ValueError):
        load_supplier_candidates(path)


@pytest.mark.parametrize(
    "contents",
    (
        b'[{"supplier":"one","supplier":"two"}]',
        b'[{"supplier":"one","price":"1","nested":{"currency":"RUB","currency":"USD"}}]',
    ),
)
def test_duplicate_supplier_candidate_keys_fail_closed_without_rewrite(tmp_path, contents):
    path = tmp_path / "candidates.json"
    path.write_bytes(contents)

    with pytest.raises(ValueError, match="unavailable or corrupted"):
        load_supplier_candidates(path)

    assert path.read_bytes() == contents


def test_oversized_supplier_candidate_file_fails_closed(tmp_path):
    path = tmp_path / "candidates.json"
    path.write_bytes(b" " * (1024 * 1024 + 1))
    with pytest.raises(ValueError, match="exceeds the supported size"):
        load_supplier_candidates(path)


def test_supplier_candidate_count_is_bounded_before_comparison():
    with pytest.raises(ValueError, match="count exceeds"):
        build_supplier_comparison([candidate() for _ in range(101)])


def test_supplier_comparison_fails_closed_when_message_is_too_long():
    text = build_supplier_comparison([candidate(name="supplier" * 500)])
    assert len(text) <= 3500
    assert "слишком велико" in text


def test_supplier_comparison_rejects_missing_or_mixed_currency():
    missing = candidate()
    missing.pop("currency")
    with pytest.raises(ValueError, match="invalid"):
        build_supplier_comparison([missing])
    with pytest.raises(ValueError, match="invalid"):
        build_supplier_comparison([candidate(), candidate("foreign", "1", currency="USD")])


def test_supplier_comparison_shows_explicit_exchange_rate_and_converted_cost():
    text = build_supplier_comparison([
        candidate("foreign", "1", currency="USD", exchange_rate_to_sale="90"),
    ])

    assert "цена 1 USD (курс 90 RUB/USD)" in text
    assert "себестоимость 90" in text
    assert "прибыль -70" in text


def test_supplier_preview_combines_manual_exchange_rate_with_confirmed_unlimited_stock():
    text = build_supplier_comparison([
        candidate(
            "foreign-unlimited", "1", available=None, currency="USD",
            exchange_rate_to_sale="90", availability_confirmed=True,
        ),
    ])

    assert "курс 90 RUB/USD" in text
    assert "пробный расчёт" in text
    assert "остаток не подтверждён" not in text


@pytest.mark.parametrize("field,value", [("available", True), ("required_quantity", 1.5)])
def test_supplier_comparison_rejects_non_integer_counts(field, value):
    item = candidate()
    item[field] = value
    with pytest.raises(ValueError, match="invalid"):
        build_supplier_comparison([item])


@pytest.mark.parametrize("changes", [{"sale_price": "21"}, {"sale_currency": "USD"}, {"required_quantity": 2}])
def test_supplier_comparison_requires_consistent_row_settings(changes):
    inconsistent = candidate("other", "12", **changes)
    with pytest.raises(ValueError, match="invalid"):
        build_supplier_comparison([candidate(), inconsistent])


def test_supplier_comparison_redacts_registered_currency_after_uppercase_normalization():
    from log_redaction import register_secret

    secret = "synthetic-currency-secret"
    register_secret("test_supplier_comparison_currency", secret)
    try:
        text = build_supplier_comparison([
            candidate(currency=secret, sale_currency=secret),
        ])
    finally:
        register_secret("test_supplier_comparison_currency", "")

    assert secret.upper() not in text
    assert text.count("[REDACTED]") >= 2

from decimal import Decimal
from types import SimpleNamespace

from supplier_preview import build_supplier_catalog_preview, build_supplier_import_preview


def supplier_item(identifier="p1", title="Card", available=2):
    return SimpleNamespace(идентификатор_товара=identifier, название=title, цена_единицы=Decimal("10.5"), валюта="rub", доступно=available)


def test_catalog_preview_shows_ids_and_read_only_notice():
    text = build_supplier_catalog_preview("api", [supplier_item()])
    assert "<code>p1</code>" in text
    assert "10.5 RUB" in text
    assert "каталог только для просмотра" in text
    assert "закупка не выполнялась" in text


def test_catalog_preview_labels_unlimited_stock_explicitly():
    text = build_supplier_catalog_preview("api", [supplier_item(available=None)])

    assert "доступно без ограничений" in text


def test_catalog_preview_shows_documented_wholesale_tiers():
    from supplier_model import СтупеньОптовойЦены, ТоварПоставщика

    item = ТоварПоставщика(
        "LittleFox", "42", "Карточка", "199.00", "RUB", 12,
        (СтупеньОптовойЦены(5, "179.00", "RUB", 17900),),
    )

    text = build_supplier_catalog_preview("LittleFox", [item])

    assert "от 5 шт.: 179.00 RUB" in text


def test_supplier_comparison_accepts_explicit_null_unlimited_availability():
    text = build_supplier_comparison([
        candidate("unknown", "1", available=None),
        candidate("confirmed", "12", available=2),
    ])

    assert "unknown" in text and "остаток не подтверждён" in text
    assert "confirmed" in text and "пробный расчёт" in text
    assert "Только для просмотра · пробный расчёт" in text
    assert "закупка, оплата" in text


def test_supplier_comparison_requires_explicit_confirmation_for_unlimited_stock():
    text = build_supplier_comparison([
        candidate("unconfirmed", "1", available=None),
        candidate("unlimited", "12", available=None, availability_confirmed=True),
    ])

    assert "unconfirmed" in text and "остаток не подтверждён" in text
    assert "unlimited" in text and "пробный расчёт" in text


def test_supplier_comparison_uses_wholesale_tier_in_cost_and_explains_the_tier():
    item = candidate(
        required_quantity=5, price="20", sale_price="25", available=10,
        wholesale_tiers=[{
            "min_quantity": 5, "unit_price": "15", "unit_price_kopeks": 1500, "currency": "RUB",
        }],
    )

    text = build_supplier_comparison([item])

    assert "цена 15 RUB (опт от 5 шт.)" in text
    assert "себестоимость 75" in text
    assert "прибыль 50" in text


def test_supplier_previews_redact_configured_supplier_token(monkeypatch):
    token = "synthetic-supplier-secret-token"
    monkeypatch.setenv("SUPPLIER_TOKEN", token)
    item = supplier_item(f"external-{token}", f"Card {token}")

    catalog_text = build_supplier_catalog_preview("api", [item])
    import_text = build_supplier_import_preview(
        SimpleNamespace(
            поставщик="api", идентификатор_товара=item.идентификатор_товара,
            название=item.название, цена_единицы=item.цена_единицы,
            валюта=item.валюта, доступно=item.доступно,
        ),
        product_id="local-1", category="digital", sale_price="12",
        sale_currency="RUB", delivery_method="manual", risk_level="low",
    )

    assert token not in catalog_text
    assert token not in import_text
    assert "[REDACTED]" in catalog_text
    assert "[REDACTED]" in import_text

    comparison_text = build_supplier_comparison([candidate(name=f"supplier-{token}")])
    assert token not in comparison_text
    assert "[REDACTED]" in comparison_text


def test_catalog_preview_reports_empty_and_truncated_catalogs():
    assert "Каталог пуст" in build_supplier_catalog_preview("api", [])
    text = build_supplier_catalog_preview("api", [supplier_item(f"p{i}") for i in range(3)], limit=2)
    assert "… и ещё 1." in text


def test_catalog_preview_rejects_incomplete_item_and_bad_limit():
    with pytest.raises(ValueError):
        build_supplier_catalog_preview("api", [SimpleNamespace(название="x")])
    with pytest.raises(ValueError):
        build_supplier_catalog_preview("api", [], limit=0)


def test_catalog_preview_rejects_negative_supplier_availability():
    item = supplier_item(available=-1)
    with pytest.raises(ValueError, match="incomplete"):
        build_supplier_catalog_preview("api", [item])


@pytest.mark.parametrize("price", ("<b>injected</b>", "NaN", "Infinity", "-1"))
def test_catalog_preview_rejects_invalid_or_markup_price(price):
    item = supplier_item()
    item.цена_единицы = price
    with pytest.raises(ValueError, match="price is invalid"):
        build_supplier_catalog_preview("api", [item])


def test_catalog_preview_keeps_long_supplier_fields_under_telegram_message_limit():
    items = [supplier_item(f"p{i}", "<card>" * 1000) for i in range(20)]

    text = build_supplier_catalog_preview("<supplier>" * 1000, items)

    assert len(text) <= 3500
    assert "обрезан по ограничению" in text
    assert "<supplier>" not in text


def test_catalog_preview_reserves_space_for_remaining_count_footer():
    item = supplier_item("i" * 128, "n" * 188)
    item.цена_единицы = Decimal("9" * 64 + "E+64")
    items = [item for _ in range(8)]

    text = build_supplier_catalog_preview("s", items, limit=7)

    assert len(text) <= 3500
    assert "обрезан по ограничению" in text


def test_supplier_import_preview_requires_explicit_matching_currency_and_keeps_local_stock_zero():
    item = SimpleNamespace(
        поставщик="api", идентификатор_товара="external-1", название="Card set",
        цена_единицы=Decimal("5"), валюта="RUB", доступно=9,
    )

    text = build_supplier_import_preview(
        item,
        product_id="local-1",
        category="digital",
        sale_price="12",
        sale_currency="rub",
        delivery_method="manual",
        risk_level="low",
    )

    assert "закупочная цена: 5 rub" in text.lower()
    assert "цена продажи: 12 rub" in text.lower()
    assert "Доступно у поставщика: 9; локальный остаток: 0" in text
    assert "каталог, склад, цены и лоты не изменены" in text

    with pytest.raises(ValueError, match="sale currency must match"):
        build_supplier_import_preview(
            item,
            product_id="local-1",
            category="digital",
            sale_price="12",
            sale_currency="USD",
            delivery_method="manual",
            risk_level="low",
        )


def test_supplier_import_preview_redacts_registered_currency_after_uppercase_normalization():
    from log_redaction import register_secret

    secret = "synthetic-currency-secret"
    register_secret("test_supplier_import_currency", secret)
    try:
        item = SimpleNamespace(
            поставщик="api", идентификатор_товара="external-1", название="Card set",
            цена_единицы=Decimal("5"), валюта=secret, доступно=9,
        )
        text = build_supplier_import_preview(
            item,
            product_id="local-1",
            category="digital",
            sale_price="12",
            sale_currency=secret,
            delivery_method="manual",
            risk_level="low",
        )
    finally:
        register_secret("test_supplier_import_currency", "")

    assert secret.upper() not in text
    assert "[REDACTED]" in text


@pytest.mark.parametrize(
    "field,value",
    [("product_id", None), ("category", 7), ("delivery_method", " "), ("risk_level", None)],
)
def test_supplier_import_preview_rejects_missing_or_non_string_mapping_fields(field, value):
    item = SimpleNamespace(
        поставщик="api", идентификатор_товара="external-1", название="Card set",
        цена_единицы=Decimal("5"), валюта="RUB", доступно=9,
    )
    mapping = {
        "product_id": "local-1", "category": "digital", "sale_price": "12",
        "sale_currency": "RUB", "delivery_method": "manual", "risk_level": "low",
    }
    mapping[field] = value

    with pytest.raises(ValueError):
        build_supplier_import_preview(item, **mapping)


@pytest.mark.parametrize("field", ("поставщик", "идентификатор_товара", "название", "валюта"))
def test_supplier_import_preview_rejects_null_supplier_text_fields(field):
    values = {
        "поставщик": "api", "идентификатор_товара": "external-1", "название": "Card set",
        "цена_единицы": Decimal("5"), "валюта": "RUB", "доступно": 9,
    }
    values[field] = None

    with pytest.raises(ValueError, match="supplier item is incomplete"):
        build_supplier_import_preview(
            SimpleNamespace(**values),
            product_id="local-1", category="digital", sale_price="12",
            sale_currency="RUB", delivery_method="manual", risk_level="low",
        )


def test_supplier_catalog_preview_does_not_allow_newlines_to_forge_entries():
    item = supplier_item("p1", "Card\n• <b>подтверждено</b>")

    text = build_supplier_catalog_preview("api", [item])

    assert text.count("• <b>") == 1
    assert "\n• &lt;b&gt;подтверждено" not in text
    assert "&lt;b&gt;подтверждено&lt;/b&gt;" in text

@pytest.mark.parametrize("control", ("\r", "\t", "\x85"))
def test_supplier_preview_replaces_control_characters_before_rendering(control):
    item = supplier_item("p1", f"Card{control}Details")

    text = build_supplier_catalog_preview("api", [item])

    assert "Card Details" in text
    assert f"Card{control}Details" not in text
    assert len(text.splitlines()) == 3

@pytest.mark.parametrize("control", ("\u202e", "\u2066", "\u2069"))
def test_supplier_preview_removes_bidi_format_controls(control):
    item = supplier_item("p1", f"Card{control}Details")

    text = build_supplier_catalog_preview("api", [item])

    assert control not in text
    assert "CardDetails" in text


def test_supplier_preview_preserves_emoji_joiner_sequences():
    item = supplier_item("p1", "Card 👩\u200d💻")

    text = build_supplier_catalog_preview("api", [item])

    assert "👩\u200d💻" in text

@pytest.mark.parametrize("control", ("\u200b", "\u2060", "\u00ad"))
def test_supplier_preview_removes_invisible_format_controls_but_keeps_text(control):
    item = supplier_item("p1", f"Card{control}Details")

    text = build_supplier_catalog_preview("api", [item])

    assert control not in text
    assert "CardDetails" in text


def test_supplier_preview_preserves_combining_marks_and_rtl_letters():
    item = supplier_item("p1", "Cafe\u0301 كتاب")

    text = build_supplier_catalog_preview("api", [item])

    assert "Cafe\u0301" in text
    assert "كتاب" in text

@pytest.mark.parametrize("purchase_price", ("1e1001", "1e-1001", "12345678901234567890123456789"))
def test_supplier_import_preview_rejects_extreme_purchase_price(purchase_price):
    item = SimpleNamespace(
        поставщик="api", идентификатор_товара="external-1", название="Card set",
        цена_единицы=Decimal(purchase_price), валюта="RUB", доступно=9,
    )

    with pytest.raises(ValueError, match="supported monetary range"):
        build_supplier_import_preview(
            item, product_id="local-1", category="digital", sale_price="12",
            sale_currency="RUB", delivery_method="manual", risk_level="low",
        )


@pytest.mark.parametrize("sale_price", ("1e1001", "1e-1001", "12345678901234567890123456789"))
def test_supplier_import_preview_rejects_extreme_sale_price(sale_price):
    item = SimpleNamespace(
        поставщик="api", идентификатор_товара="external-1", название="Card set",
        цена_единицы=Decimal("5"), валюта="RUB", доступно=9,
    )

    with pytest.raises(ValueError, match="supported monetary range"):
        build_supplier_import_preview(
            item, product_id="local-1", category="digital", sale_price=sale_price,
            sale_currency="RUB", delivery_method="manual", risk_level="low",
        )
