"""Проверки независимых ценовых сценариев площадок."""
from decimal import Decimal
import json

import pytest

from platform_pricing_preview import build_platform_pricing_preview
from product_model import Product


def product(pid="p1", sale="60", currency="RUB"):
    return Product(pid, "keys", "Ключ", "local", "source", Decimal("50"),
                   Decimal(sale), currency, 1, "key", "low")


def offer(source, price, currency="RUB", pid="p1", oid="offer"):
    return {"source": source, "offer_id": oid, "product_id": pid, "price": str(price),
            "currency": currency, "quantity": 1, "seller": "private-seller"}


def history(path, entries):
    path.write_text(json.dumps({"entries": [
        {"timestamp": ts, "product_id": "p1", "offers": offers}
        for ts, offers in entries
    ]}), encoding="utf-8")
    return path


def preview(path, **kwargs):
    args = {"mode": "competitive", "margin": "0.2",
            "sale_fees": {"FunPay": "0.1", "Playerok": "0.2"},
            "supplier_fee": "0", "max_change_percent": "100"}
    args.update(kwargs)
    return build_platform_pricing_preview([product()], path, **args)


def test_platforms_use_own_latest_offers_and_fees(tmp_path):
    path = history(tmp_path / "market.json", [
        (100, [offer("FunPay", 200), offer("Playerok", 200)]),
        (200, [offer(" funpay ", 80), offer("Playerok", 95),
               offer("FunPay mirror", 1)]),
    ])
    original = path.read_bytes()
    result = preview(path)
    assert result["база"] == "цена_каталога"
    assert result["лимит"] == 50 and result["обрезано"] is False
    funpay, playerok = result["строки"]
    assert [r["площадка"] for r in result["строки"]] == ["FunPay", "Playerok"]
    assert [r["минимум_рынка"] for r in result["строки"]] == ["80", "95"]
    assert [r["предложенная_цена"] for r in result["строки"]] == ["80", "95"]
    assert [r["комиссия_продажи"] for r in result["строки"]] == ["0.1", "0.2"]
    assert Decimal(funpay["минимальная_цена"]) < Decimal(playerok["минимальная_цена"])
    assert all(r["статус"] == "dry_run" and r["базовая_цена"] == "60"
               for r in result["строки"])
    assert "private-seller" not in str(result) and path.read_bytes() == original


def test_empty_latest_does_not_reuse_old_offers(tmp_path):
    path = history(tmp_path / "market.json", [(100, [offer("FunPay", 80)]), (200, [])])
    rows = preview(path)["строки"]
    assert all(r["минимум_рынка"] is None and r["предложенная_цена"] is None
               and r["статус"] == "остановить" for r in rows)


def test_missing_platform_does_not_use_other_platform(tmp_path):
    path = history(tmp_path / "market.json", [(100, [offer("FunPay", 80)])])
    funpay, playerok = preview(path)["строки"]
    assert funpay["статус"] == "dry_run"
    assert playerok["статус"] == "остановить" and playerok["минимум_рынка"] is None


def test_history_currency_conflict_stops_both_platforms(tmp_path):
    path = history(tmp_path / "market.json", [
        (100, [offer("FunPay", 80, "USD")]), (200, [offer("Playerok", 95)]),
    ])
    assert all(r["статус"] == "остановить" and r["предложенная_цена"] is None
               and r["минимум_рынка"] is None for r in preview(path)["строки"])


@pytest.mark.parametrize("timestamps", [(200, 100), (100, 100)])
def test_ambiguous_time_stops_all(tmp_path, timestamps):
    path = history(tmp_path / "market.json", [
        (timestamps[0], [offer("FunPay", 80)]),
        (timestamps[1], [offer("Playerok", 95)]),
    ])
    assert all(r["статус"] == "остановить" for r in preview(path)["строки"])


def test_safe_mode_no_history_and_limit(tmp_path):
    result = build_platform_pricing_preview([product("a"), product("b")], tmp_path / "missing",
        mode="safe", margin="0.2", sale_fees={"FunPay": "0.1", "Playerok": "0.2"},
        supplier_fee="2", max_change_percent="100", limit=1)
    assert result["обрезано"] and len(result["строки"]) == 2
    assert all(r["статус"] == "dry_run" and r["минимум_рынка"] is None for r in result["строки"])
    assert result["строки"][0]["предложенная_цена"] != result["строки"][1]["предложенная_цена"]


@pytest.mark.parametrize("fees, margin, limit", [
    ({"FunPay": "0.1"}, "0.2", 50),
    ({"FunPay": "0.1", "Playerok": "0.9"}, "0.2", 50),
    ({"FunPay": "NaN", "Playerok": "0.2"}, "0.2", 50),
    ({"FunPay": "0.1", "Playerok": "0.2"}, "0.2", True),
])
def test_invalid_parameters_rejected_even_without_products(tmp_path, fees, margin, limit):
    with pytest.raises(ValueError):
        build_platform_pricing_preview([], tmp_path / "missing", mode="safe", margin=margin,
            sale_fees=fees, supplier_fee="0", max_change_percent="100", limit=limit)


def test_corrupt_file_rejected(tmp_path):
    path = tmp_path / "market.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError):
        preview(path)


def test_change_limit_applies_per_platform(tmp_path):
    path = history(tmp_path / "market.json", [(100, [offer("FunPay", 80), offer("Playerok", 120)])])
    funpay, playerok = preview(path, max_change_percent="50")["строки"]
    assert funpay["статус"] == "dry_run"
    assert playerok["статус"] == "остановить" and playerok["предложенная_цена"] is None


def test_display_redacts_name_and_rejects_unsafe_or_colliding_ids(tmp_path, monkeypatch):
    from dataclasses import replace
    monkeypatch.setenv("TG_TOKEN", "test-secret-value")
    args = {"mode": "safe", "margin": "0.2", "sale_fees": {"FunPay": "0.1", "Playerok": "0.2"},
            "supplier_fee": "0", "max_change_percent": "100"}
    item = replace(product(), name="Ключ test-secret-value" + "x" * 250)
    result = build_platform_pricing_preview([item], tmp_path / "missing", **args)
    assert "test-secret-value" not in str(result)
    assert len(result["строки"][0]["название"]) == 200
    with pytest.raises(ValueError):
        build_platform_pricing_preview([product("test-secret-value")], tmp_path / "missing", **args)
    with pytest.raises(ValueError):
        build_platform_pricing_preview([product("x" * 128 + "a"), product("x" * 128 + "b")],
                                       tmp_path / "missing", **args)

def test_currency_cannot_leak_unbounded_or_registered_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("TG_TOKEN", "TEST_SECRET_VALUE")
    for currency in ("TEST_SECRET_VALUE", "X" * 100, "RUB\nPRIVATE"):
        with pytest.raises(ValueError):
            preview_args = {"mode": "safe", "margin": "0.2",
                "sale_fees": {"FunPay": "0.1", "Playerok": "0.2"},
                "supplier_fee": "0", "max_change_percent": "100"}
            build_platform_pricing_preview([product(currency=currency)], tmp_path / "missing", **preview_args)

@pytest.mark.parametrize("max_change", [None, "101", "-1", "Infinity"])
def test_change_limit_cannot_be_disabled_or_exceed_100(tmp_path, max_change):
    with pytest.raises(ValueError):
        preview(tmp_path / "missing", max_change_percent=max_change)

def test_explicit_history_records_are_validated_without_file_access(tmp_path, monkeypatch):
    import platform_pricing_preview as module
    from market_history import ЗаписьИсторииРынка
    from market_model import РыночноеПредложение, собрать_снимок_рынка
    monkeypatch.setattr(module, "загрузить_всю_историю_рынка",
                        lambda _: pytest.fail("Чтение файла запрещено"))
    snapshot = собрать_снимок_рынка("p1", [
        РыночноеПредложение("FunPay", "offer", "p1", Decimal("80"), "RUB"),
    ])
    record = ЗаписьИсторииРынка(100, snapshot)
    result = preview(tmp_path / "missing", history_records=[record])
    assert result["строки"][0]["предложенная_цена"] == "80"
    assert result["строки"][1]["статус"] == "остановить"
    assert preview(tmp_path / "missing", history_records=[])["строки"][0]["статус"] == "остановить"
    for invalid in ("invalid", [{}], [ЗаписьИсторииРынка(float("nan"), snapshot)],
                    [ЗаписьИсторииРынка(10 ** 1000, snapshot)],
                    [ЗаписьИсторииРынка(100, {})]):
        with pytest.raises(ValueError):
            preview(tmp_path / "missing", history_records=invalid)
