from datetime import datetime, timezone

import pytest

from financial_preview import (
    MAX_FINANCIAL_RECORDS,
    MAX_FINANCIAL_RECORDS_BYTES,
    build_financial_dashboard_snapshot,
    build_financial_dashboard_period_snapshot,
    build_financial_preview,
    load_financial_records,
)


def row(revenue="100", cost="60", commission="10"):
    return {"confirmed": True, "revenue": revenue, "cost": cost, "commission": commission, "supplier": "local"}


def test_preview_renders_explicit_financial_values():
    text = build_financial_preview([row()])
    assert "Выручка: <b>100</b>" in text
    assert "Результат: <b>прибыль 30</b>" in text


def test_adjustments_are_reported_only_with_complete_single_currency():
    records = [
        {**row(), "currency": "RUB", "category": "Подписки", "refunds": "5", "expenses": "2"},
        {**row("50", "30", "5"), "currency": "RUB", "category": "Подписки", "refunds": "0", "expenses": "3"},
    ]
    snapshot = build_financial_dashboard_snapshot(records)
    assert snapshot["возвраты"] == "5" and snapshot["расходы"] == "5"
    assert snapshot["чистая_прибыль"] == "35"
    assert snapshot["группы"]["категории"][0]["чистая_прибыль"] == "35"
    assert "Чистая прибыль: <b>35</b>" in build_financial_preview(records)
    incomplete = build_financial_dashboard_snapshot([records[0], {**records[1], "expenses": None}])
    assert incomplete["чистая_прибыль"] is None
    assert incomplete["статус_корректировок"] == "нужна_проверка"
    assert "чистая_прибыль" not in incomplete["группы"]["категории"][0]
    assert "заблокирован" in build_financial_preview([records[0], {**records[1], "currency": "USD"}])


def test_preview_shows_profit_by_product_platform_and_supplier():
    records = [
        {**row("100", "60", "10"), "product": "Пакет A", "platform": "FunPay"},
        {**row("200", "100", "20"), "product": "Пакет A", "platform": "FunPay"},
    ]

    text = build_financial_preview(records)

    assert "Прибыль по товарам" in text
    assert "Пакет A: прибыль 110" in text
    assert "Прибыль по площадкам" in text
    assert "FunPay: прибыль 110" in text
    assert "Прибыль по поставщикам" in text
    assert "local: прибыль 110" in text


def test_preview_escapes_financial_dimension_labels():
    text = build_financial_preview([{
        **row(), "product": "<b>код</b>", "platform": "& площадка",
    }])

    assert "&lt;b&gt;код&lt;/b&gt;" in text
    assert "<b>код</b>" not in text
    assert "&amp; площадка" in text


def test_preview_limits_dimension_rows_and_keeps_message_bounded():
    records = [
        {**row(), "product": f"product-{index}", "platform": f"platform-{index}"}
        for index in range(10)
    ]

    text = build_financial_preview(records)

    assert "Показаны 3 из 10 групп" in text
    assert len(text) <= 3900


@pytest.mark.parametrize(
    "revenue,cost,commission,expected",
    (
        ("0", "5", "0", "убыток -5"),
        ("5", "5", "0", "безубыточно 0"),
        ("10", "5", "0", "прибыль 5"),
    ),
)
def test_preview_labels_loss_break_even_and_profit(revenue, cost, commission, expected):
    text = build_financial_preview([row(revenue, cost, commission)])

    assert f"Результат: <b>{expected}</b>" in text


def test_preview_blocks_incomplete_financial_values():
    text = build_financial_preview([row(), {"confirmed": True, "revenue": "100"}])
    assert "Расчёт заблокирован" in text
    assert "30" not in text


def test_preview_blocks_message_that_exceeds_telegram_limit():
    huge = "9e1000"
    text = build_financial_preview([row(huge, huge, huge)])

    assert len(text) <= 4096
    assert "превышает безопасный размер" in text


def test_missing_financial_file_is_empty(tmp_path):
    assert load_financial_records(tmp_path / "missing.json") == ()


def test_corrupt_financial_file_fails_closed(tmp_path):
    path = tmp_path / "financial.json"
    path.write_text("not-json", encoding="utf-8")
    with pytest.raises(ValueError):
        load_financial_records(path)


def test_invalid_utf8_financial_file_fails_closed(tmp_path):
    path = tmp_path / "financial.json"
    path.write_bytes(b"\xff\xfe")

    with pytest.raises(ValueError):
        load_financial_records(path)


@pytest.mark.parametrize(
    "contents",
    (
        b'[{"confirmed":true,"confirmed":false,"revenue":"100","cost":"60","commission":"10"}]',
        b'[{"confirmed":true,"revenue":"100","cost":"60","nested":{"currency":"RUB","currency":"USD"}}]',
    ),
)
def test_duplicate_financial_record_keys_fail_closed_without_rewrite(tmp_path, contents):
    path = tmp_path / "financial.json"
    path.write_bytes(contents)

    with pytest.raises(ValueError, match="unavailable or corrupted"):
        load_financial_records(path)

    assert path.read_bytes() == contents


def test_financial_file_size_is_bounded(tmp_path):
    path = tmp_path / "financial.json"
    path.write_bytes(b" " * (MAX_FINANCIAL_RECORDS_BYTES + 1))

    with pytest.raises(ValueError, match="safe size limit"):
        load_financial_records(path)


def test_financial_file_record_count_is_bounded(tmp_path):
    path = tmp_path / "financial.json"
    path.write_text(
        "[" + ",".join("{}" for _ in range(MAX_FINANCIAL_RECORDS + 1)) + "]",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="safe record count"):
        load_financial_records(path)


def test_direct_financial_preview_record_count_is_bounded():
    text = build_financial_preview([{}] * (MAX_FINANCIAL_RECORDS + 1))

    assert "превышает безопасный лимит" in text


def test_dashboard_snapshot_requires_one_explicit_currency_and_only_returns_aggregates():
    records = [
        {
            **row("100", "60", "10"), "currency": "rub", "product": "Товар A",
            "platform": "FunPay", "order_id": "private-id",
        },
        {**row("200", "100", "20"), "currency": "RUB", "product": "Товар A", "platform": "FunPay"},
    ]

    result = build_financial_dashboard_snapshot(records)

    assert result["статус"] == "готово"
    assert result["валюта"] == "RUB"
    assert result["выручка"] == "300"
    assert result["себестоимость"] == "160"
    assert result["комиссии"] == "30"
    assert result["прибыль"] == "110"
    assert result["маржа_процентов"] == "36.67"
    assert result["средний_чек"] == "150"
    assert "private-id" not in repr(result)


@pytest.mark.parametrize(
    "records",
    [
        [row()],
        [{**row(), "currency": "RUB"}, {**row(), "currency": "USD"}],
        [{**row(), "currency": "US"}],
        [{**row(), "currency": "RUB"}, {"confirmed": True, "currency": "RUB"}],
    ],
)
def test_dashboard_snapshot_fails_closed_for_ambiguous_currency_or_amounts(records):
    result = build_financial_dashboard_snapshot(records)

    assert result["статус"] == "нужна_проверка"
    assert result["выручка"] is None
    assert result["прибыль"] is None
    assert result["группы"] == {"товары": [], "категории": [], "площадки": [], "поставщики": []}


def test_dashboard_snapshot_limits_each_dimension_to_one_hundred_rows():
    records = [
        {
            **row(), "currency": "RUB", "product": f"product-{index}",
            "platform": f"platform-{index}", "supplier": f"supplier-{index}", "category": f"category-{index}",
        }
        for index in range(102)
    ]

    result = build_financial_dashboard_snapshot(records)

    assert len(result["группы"]["товары"]) == 100
    assert len(result["группы"]["площадки"]) == 100
    assert len(result["группы"]["поставщики"]) == 100
    assert len(result["группы"]["категории"]) == 100
    assert result["группы_обрезаны"] is True


def test_category_profit_uses_only_recorded_category_and_confirmed_period():
    records = [
        {**row("100", "60", "10"), "currency": "RUB", "category": "Подписки",
         "occurred_at": "2026-12-01T12:00:00Z"},
        {**row("50", "30", "5"), "currency": "RUB", "product": "Подписки",
         "occurred_at": "2026-12-02T12:00:00Z"},
        {**row("500", "0", "0"), "currency": "RUB", "category": "Старые",
         "occurred_at": "2026-10-01T12:00:00Z"},
    ]
    result = build_financial_dashboard_period_snapshot(
        records, "7d", now=datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
    )
    categories = {item["название"]: item for item in result["группы"]["категории"]}
    assert categories["Подписки"]["прибыль"] == "30"
    assert categories["не указан"]["прибыль"] == "15"
    assert "Старые" not in categories


def test_dashboard_snapshot_rejects_non_object_records():
    with pytest.raises(ValueError):
        build_financial_dashboard_snapshot((row(), None))


def test_financial_dashboard_period_filters_only_explicitly_dated_confirmed_records():
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    records = [
        {**row("100", "60", "10"), "currency": "RUB", "occurred_at": "2026-12-01T12:00:00Z"},
        {**row("200", "100", "20"), "currency": "RUB", "occurred_at": "2026-10-01T12:00:00Z"},
        {"confirmed": False, "occurred_at": "not-a-date"},
    ]

    result = build_financial_dashboard_period_snapshot(records, "7d", now=now)

    assert result["период"] == "7d"
    assert result["статус"] == "готово"
    assert result["заказов"] == 1
    assert result["выручка"] == "100"
    assert result["прибыль"] == "30"
    assert result["динамика"] == [{
        "дата": "2026-12-01", "заказов": 1, "выручка": "100", "прибыль": "30",
    }]


def test_financial_dashboard_period_includes_exact_utc_lower_boundary():
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    result = build_financial_dashboard_period_snapshot(
        [{**row(), "currency": "RUB", "occurred_at": "2026-11-29T12:00:00Z"}],
        "7d",
        now=now,
    )

    assert result["статус"] == "готово"
    assert result["заказов"] == 1
    assert result["выручка"] == "100"
    assert result["динамика"][0]["дата"] == "2026-11-29"


def test_financial_dashboard_period_fails_closed_when_confirmed_record_has_no_timestamp():
    result = build_financial_dashboard_period_snapshot(
        [{**row(), "currency": "RUB"}],
        "30d",
        now=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )

    assert result["период"] == "30d"
    assert result["статус"] == "нужна_проверка"
    assert result["выручка"] is None
    assert result["прибыль"] is None
    assert result["динамика"] == []
    assert "Не удалось подтвердить даты" in result["причина"]


@pytest.mark.parametrize("occurred_at", ["2026-12-01T12:00:00", "not-a-date", "2026-12-07T12:00:00Z"])
def test_financial_dashboard_period_fails_closed_for_invalid_or_future_timestamps(occurred_at):
    result = build_financial_dashboard_period_snapshot(
        [{**row(), "currency": "RUB", "occurred_at": occurred_at}],
        "30d",
        now=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )

    assert result["статус"] == "нужна_проверка"
    assert result["выручка"] is None
    assert result["прибыль"] is None


def test_financial_dashboard_period_fails_closed_for_unrepresentable_utc_timestamp():
    result = build_financial_dashboard_period_snapshot(
        [{**row(), "currency": "RUB", "occurred_at": "0001-01-01T00:00:00+23:59"}],
        "7d",
        now=datetime(2026, 12, 6, tzinfo=timezone.utc),
    )

    assert result["статус"] == "нужна_проверка"
    assert result["выручка"] is None


@pytest.mark.parametrize("period", [None, [], "0d"])
def test_financial_dashboard_period_rejects_unsupported_period(period):
    with pytest.raises(ValueError, match="unsupported financial period"):
        build_financial_dashboard_period_snapshot([], period)


def test_financial_dashboard_all_time_period_keeps_legacy_records_unchanged():
    result = build_financial_dashboard_period_snapshot([{**row(), "currency": "RUB"}], "all")

    assert result["период"] == "all"
    assert result["статус"] == "готово"
    assert result["заказов"] == 1
    assert result["выручка"] == "100"
    assert result["динамика"] == []
