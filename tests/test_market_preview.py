from decimal import Decimal

from market_history import ЗаписьИсторииРынка, сохранить_снимок
from market_model import РыночноеПредложение, собрать_снимок_рынка
from market_preview import build_market_dashboard_snapshot, build_market_preview
from product_model import Product


def product():
    return Product("cards", "cards", "Steam Cards", "local", "source", Decimal("10"), Decimal("20"), "RUB", 2, "trade", "low")


def entry(price, timestamp, offer_id):
    snapshot = собрать_снимок_рынка("cards", [РыночноеПредложение("FunPay", offer_id, "cards", price, "RUB", 2)])
    return ЗаписьИсторииРынка(timestamp, snapshot)


def test_preview_renders_saved_market_history(tmp_path):
    path = tmp_path / "market.json"
    сохранить_снимок(path, entry("10", 100, "old"))
    сохранить_снимок(path, entry("12", 200, "new"))
    text = build_market_preview([product()], path)
    assert "снимок 1970-01-01 00:03:20 UTC" in text
    assert "минимум 12 RUB" in text
    assert "направление: вверх" in text
    assert "сетевой сканер" in text


def test_preview_reports_missing_history(tmp_path):
    text = build_market_preview([product()], tmp_path / "missing.json")
    assert "снимков рынка" in text


def test_preview_escapes_market_currency(tmp_path):
    path = tmp_path / "market.json"
    snapshot = собрать_снимок_рынка(
        "cards",
        [РыночноеПредложение("source", "offer", "cards", 10, "<b>RUB</b>")],
    )
    сохранить_снимок(path, ЗаписьИсторииРынка(100, snapshot))

    text = build_market_preview([product()], path)

    assert "&lt;B&gt;RUB&lt;/B&gt;" in text
    assert "<b>RUB</b>" not in text


def test_market_preview_redacts_registered_secret_from_fields_and_normalized_currency(tmp_path):
    from log_redaction import register_secret

    secret = "Synthetic-Market-Private-Value"
    register_secret("test_market_preview_private_value", secret)
    try:
        item = Product(
            secret, "cards", secret, "local", "source", Decimal("10"),
            Decimal("20"), secret.lower(), 2, "trade", "low",
        )
        snapshot = собрать_снимок_рынка(
            secret,
            [РыночноеПредложение("FunPay", "offer", secret, 12, secret.lower(), 2)],
        )
        path = tmp_path / "market.json"
        сохранить_снимок(path, ЗаписьИсторииРынка(100, snapshot))
        text = build_market_preview([item], path)
    finally:
        register_secret("test_market_preview_private_value", "")

    assert secret not in text
    assert secret.upper() not in text
    assert "[REDACTED]" in text


def test_preview_truncates_large_market_rows_under_message_limit(tmp_path):
    path = tmp_path / "market.json"
    сохранить_снимок(path, entry("10", 100, "offer"))
    large_product = Product(
        "cards", "cards", "<long name>" * 1000, "local", "source",
        Decimal("10"), Decimal("20"), "RUB", 2, "trade", "low",
    )

    text = build_market_preview([large_product], path)

    assert len(text) <= 3500
    assert "Read-only" in text


def test_preview_compares_history_after_explicit_competitor_filters(tmp_path):
    path = tmp_path / "market.json"

    def snapshot(timestamp, own_price, low_price, other_source_price):
        value = собрать_снимок_рынка("cards", [
            РыночноеПредложение("A", f"own-{timestamp}", "cards", own_price, "RUB", продавец="good", рейтинг=5),
            РыночноеПредложение("A", f"low-{timestamp}", "cards", low_price, "RUB", продавец="low", рейтинг=2),
            РыночноеПредложение("B", f"other-{timestamp}", "cards", other_source_price, "RUB", продавец="other", рейтинг=5),
        ])
        return ЗаписьИсторииРынка(timestamp, value)

    сохранить_снимок(path, snapshot(100, 10, 1, 5))
    сохранить_снимок(path, snapshot(200, 12, 1, 5))

    text = build_market_preview(
        [product()],
        path,
        allowed_sources=("A",),
        excluded_sellers=("low",),
        minimum_rating="4",
    )

    assert "минимум 12 RUB" in text
    assert "направление: вверх" in text
    assert "явно заданные фильтры" in text


def test_preview_timestamp_tracks_latest_snapshot_that_survives_filters(tmp_path):
    path = tmp_path / "market.json"
    old = собрать_снимок_рынка("cards", [
        РыночноеПредложение("FunPay", "old", "cards", 10, "RUB", продавец="good", рейтинг=5),
    ])
    new = собрать_снимок_рынка("cards", [
        РыночноеПредложение("FunPay", "new", "cards", 1, "RUB", продавец="low", рейтинг=1),
    ])
    сохранить_снимок(path, ЗаписьИсторииРынка(100, old))
    сохранить_снимок(path, ЗаписьИсторииРынка(200, new))

    text = build_market_preview([product()], path, minimum_rating=4)

    assert "снимок 1970-01-01 00:01:40 UTC" in text
    assert "1970-01-01 00:03:20 UTC" not in text


def test_dashboard_snapshot_uses_saved_market_data_without_exposing_offer_or_seller_ids(tmp_path):
    path = tmp_path / "market.json"
    previous = собрать_снимок_рынка("cards", [
        РыночноеПредложение("FunPay", "private-old-offer", "cards", 10, "RUB", 3, "private-old-seller"),
    ])
    latest = собрать_снимок_рынка("cards", [
        РыночноеПредложение("FunPay", "private-current-offer", "cards", 12, "RUB", 2, "private-current-seller"),
    ])
    сохранить_снимок(path, ЗаписьИсторииРынка(100, previous))
    сохранить_снимок(path, ЗаписьИсторииРынка(200, latest))

    result = build_market_dashboard_snapshot([product()], path, limit=5)

    assert result == {
        "лимит": 5,
        "обрезано": False,
        "товары": [{
            "товар_id": "cards",
            "название": "Steam Cards",
            "цена_продажи": "20",
            "валюта_продажи": "RUB",
            "статус": "есть_снимок",
            "минимальная_цена": "12",
            "валюта_рынка": "RUB",
            "предложений": 1,
            "доступно": 2,
            "позиция_цены": "выше минимума рынка",
            "направление": "вверх",
            "снимок_utc": "1970-01-01T00:03:20Z",
        }],
    }
    serialized = str(result)
    assert "private-current-offer" not in serialized
    assert "private-old-offer" not in serialized
    assert "private-current-seller" not in serialized
    assert "private-old-seller" not in serialized


def test_dashboard_snapshot_disables_price_comparison_for_different_currencies(tmp_path):
    path = tmp_path / "market.json"
    snapshot = собрать_снимок_рынка("cards", [
        РыночноеПредложение("FunPay", "offer", "cards", 12, "USD"),
    ])
    сохранить_снимок(path, ЗаписьИсторииРынка(200, snapshot))

    result = build_market_dashboard_snapshot([product()], path)

    item = result["товары"][0]
    assert item["валюта_продажи"] == "RUB"
    assert item["валюта_рынка"] == "USD"
    assert item["минимальная_цена"] == "12"
    assert item["позиция_цены"] == "валюты отличаются; сравнение недоступно"


def test_dashboard_snapshot_marks_missing_history_and_bounds_product_rows(tmp_path):
    products = [
        Product(f"item-{index}", "cards", f"Товар {index}", "local", "source", Decimal("10"), Decimal("20"), "RUB", 1, "trade", "low")
        for index in range(3)
    ]

    result = build_market_dashboard_snapshot(products, tmp_path / "missing.json", limit=2)

    assert result["обрезано"] is True
    assert len(result["товары"]) == 2
    assert all(item["статус"] == "нет_сохранённого_снимка" for item in result["товары"])
    assert all(item["минимальная_цена"] is None for item in result["товары"])
