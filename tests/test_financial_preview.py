from decimal import Decimal

import pytest

from financial_preview import (
    MAX_FINANCIAL_RECORDS,
    MAX_FINANCIAL_RECORDS_BYTES,
    build_financial_preview,
    load_financial_records,
)


def row(revenue="100", cost="60", commission="10"):
    return {"confirmed": True, "revenue": revenue, "cost": cost, "commission": commission, "supplier": "local"}


def test_preview_renders_explicit_financial_values():
    text = build_financial_preview([row()])
    assert "Выручка: <b>100</b>" in text
    assert "Результат: <b>прибыль 30</b>" in text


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
