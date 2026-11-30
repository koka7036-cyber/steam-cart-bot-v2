from decimal import Decimal

from market_history import ЗаписьИсторииРынка, сохранить_снимок
from market_model import РыночноеПредложение, собрать_снимок_рынка
from market_preview import build_market_preview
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
