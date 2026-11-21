import sqlite3
from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext

import pytest

from market_model import РыночноеПредложение
from market_price_history import (
    read_price_history,
    record_price_observation,
    summarize_price_range,
)


def offer(price=Decimal("10.001")):
    return РыночноеПредложение("FunPay", "lot-1", "product-1", price, "rub")


def test_price_observations_persist_as_exact_values(tmp_path):
    database = tmp_path / "history.sqlite"
    moment = datetime(2026, 1, 1, 2, tzinfo=timezone(timedelta(hours=2)))
    with sqlite3.connect(database) as connection:
        record_price_observation(connection, offer(), observed_at=moment)
        record_price_observation(
            connection, offer(Decimal("11.50")), observed_at=moment + timedelta(hours=1)
        )

    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT source, offer_id, product_id, observed_at, price, currency "
            "FROM market_price_observations ORDER BY observed_at"
        ).fetchall()
    assert rows == [
        ("FunPay", "lot-1", "product-1", "2026-01-01T00:00:00.000000+00:00", "10.001", "RUB"),
        ("FunPay", "lot-1", "product-1", "2026-01-01T01:00:00.000000+00:00", "11.50", "RUB"),
    ]


def test_duplicate_instant_is_rejected_without_overwriting():
    moment = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with sqlite3.connect(":memory:") as connection:
        record_price_observation(connection, offer(), observed_at=moment)
        with pytest.raises(sqlite3.IntegrityError):
            record_price_observation(
                connection, offer(Decimal("12")),
                observed_at=moment.astimezone(timezone(timedelta(hours=2))),
            )
        assert connection.execute("SELECT price FROM market_price_observations").fetchall() == [
            ("10.001",)
        ]


def test_caller_can_roll_back_observation():
    with sqlite3.connect(":memory:") as connection:
        moment = datetime(2026, 1, 1, tzinfo=timezone.utc)
        record_price_observation(connection, offer(), observed_at=moment)
        connection.rollback()
        assert connection.execute("SELECT COUNT(*) FROM market_price_observations").fetchone() == (0,)


@pytest.mark.parametrize(
    ("market_offer", "moment"),
    [
        (None, datetime(2026, 1, 1, tzinfo=timezone.utc)),
        (offer(Decimal("Infinity")), datetime(2026, 1, 1, tzinfo=timezone.utc)),
        (offer(), None),
        (offer(), datetime(2026, 1, 1)),
    ],
)
def test_invalid_observations_are_rejected(market_offer, moment):
    with sqlite3.connect(":memory:") as connection:
        with pytest.raises(ValueError):
            record_price_observation(connection, market_offer, observed_at=moment)


def test_read_history_filters_product_orders_chronologically_and_compares(tmp_path):
    database = tmp_path / "history.sqlite"
    moment = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with sqlite3.connect(database) as connection:
        record_price_observation(
            connection, offer(Decimal("1000.02")), observed_at=moment + timedelta(days=1)
        )
        record_price_observation(connection, offer(Decimal("1000.01")), observed_at=moment)
        other = РыночноеПредложение("FunPay", "lot-2", "other", Decimal("9"), "RUB")
        record_price_observation(connection, other, observed_at=moment)

    with sqlite3.connect(database) as connection, localcontext() as context:
        context.prec = 3
        result = read_price_history(connection, product_id="product-1")

    assert [observation.observed_at for observation in result.observations] == [
        moment, moment + timedelta(days=1)
    ]
    assert [observation.price for observation in result.observations] == [
        Decimal("1000.01"), Decimal("1000.02")
    ]
    assert result.price_change == Decimal("0.01")
    assert result.unavailable_reason is None


def test_history_with_fewer_than_two_observations_has_no_change():
    moment = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with sqlite3.connect(":memory:") as connection:
        record_price_observation(connection, offer(), observed_at=moment)
        empty = read_price_history(connection, product_id="missing")
        single = read_price_history(connection, product_id="product-1")

    assert empty.observations == ()
    assert empty.price_change is None
    assert empty.unavailable_reason == "insufficient_observations"
    assert len(single.observations) == 1
    assert single.price_change is None
    assert single.unavailable_reason == "insufficient_observations"


def test_history_reports_price_decrease():
    moment = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with sqlite3.connect(":memory:") as connection:
        record_price_observation(connection, offer(Decimal("10")), observed_at=moment)
        record_price_observation(
            connection, offer(Decimal("8.50")), observed_at=moment + timedelta(hours=1)
        )
        result = read_price_history(connection, product_id="product-1")

    assert result.price_change == Decimal("-1.50")
    assert result.unavailable_reason is None


@pytest.mark.parametrize("difference", ["offer", "source", "currency"])
def test_history_does_not_compare_different_offers_or_currencies(difference):
    moment = datetime(2026, 1, 1, tzinfo=timezone.utc)
    values = {"источник": "FunPay", "идентификатор_предложения": "lot-1",
              "идентификатор_товара": "product-1", "цена": Decimal("12"), "валюта": "RUB"}
    values[{"offer": "идентификатор_предложения", "source": "источник",
            "currency": "валюта"}[difference]] = "other"
    with sqlite3.connect(":memory:") as connection:
        record_price_observation(connection, offer(), observed_at=moment)
        record_price_observation(
            connection, РыночноеПредложение(**values), observed_at=moment + timedelta(days=1)
        )
        result = read_price_history(connection, product_id="product-1")
    assert len(result.observations) == 2
    assert result.price_change is None
    assert result.unavailable_reason == "incomparable_observations"


def test_history_reports_invalid_inputs_and_corrupt_data():
    moment = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with sqlite3.connect(":memory:") as connection:
        with pytest.raises(sqlite3.OperationalError):
            read_price_history(connection, product_id="product-1")
        record_price_observation(connection, offer(), observed_at=moment)
        with pytest.raises(ValueError):
            read_price_history(connection, product_id=" ")
        connection.execute("UPDATE market_price_observations SET price = 'NaN'")
        with pytest.raises(ValueError):
            read_price_history(connection, product_id="product-1")


def _summary(connection, range_start, range_end, **changes):
    values = {
        "product_id": "product-1",
        "source": "FunPay",
        "offer_id": "lot-1",
        "currency": "rub",
        "start": range_start,
        "end": range_end,
    }
    values.update(changes)
    return summarize_price_range(connection, **values)


def test_range_summary_filters_series_and_half_open_interval():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    with sqlite3.connect(":memory:") as connection:
        for offset, price in [
            (timedelta(seconds=-1), "1"),
            (timedelta(0), "1000.01"),
            (timedelta(hours=1), "999.99"),
            (timedelta(hours=2), "1000.02"),
            (timedelta(days=1), "9999"),
        ]:
            record_price_observation(connection, offer(Decimal(price)), observed_at=start + offset)
        for source, offer_id, product_id, currency, hour in [
            ("FunPay", "lot-2", "product-1", "RUB", 3),
            ("Other", "lot-1", "product-1", "RUB", 4),
            ("FunPay", "lot-1", "other", "RUB", 5),
            ("FunPay", "lot-1", "product-1", "USD", 6),
        ]:
            other = РыночноеПредложение(source, offer_id, product_id, Decimal("5000"), currency)
            record_price_observation(connection, other, observed_at=start + timedelta(hours=hour))
        with localcontext() as context:
            context.prec = 3
            result = _summary(
                connection,
                start.astimezone(timezone(timedelta(hours=2))),
                end,
            )

    assert result.count == 3
    assert result.minimum_price == Decimal("999.99")
    assert result.maximum_price == Decimal("1000.02")
    assert result.latest_price == Decimal("1000.02")
    assert result.price_change == Decimal("0.01")


def test_range_summary_handles_empty_and_single_observation():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=1)
    with sqlite3.connect(":memory:") as connection:
        record_price_observation(connection, offer(Decimal("0")), observed_at=start)
        empty = _summary(connection, start, end, offer_id="missing")
        single = _summary(connection, start, end)

    assert (empty.count, empty.minimum_price, empty.maximum_price,
            empty.latest_price, empty.price_change) == (0, None, None, None, None)
    assert (single.count, single.minimum_price, single.maximum_price,
            single.latest_price, single.price_change) == (
        1, Decimal("0"), Decimal("0"), Decimal("0"), None
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"source": ""}, {"offer_id": " lot-1"}, {"product_id": None},
        {"currency": ""}, {"start": None}, {"end": datetime(2026, 1, 2)},
        {"end": datetime(2026, 1, 1, tzinfo=timezone.utc)},
        {"end": datetime(2025, 1, 1, tzinfo=timezone.utc)},
    ],
)
def test_range_summary_rejects_invalid_inputs(changes):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with sqlite3.connect(":memory:") as connection:
        with pytest.raises(ValueError):
            _summary(connection, start, start + timedelta(days=1), **changes)


def test_range_summary_reports_invalid_selected_data_and_missing_table():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    with sqlite3.connect(":memory:") as connection:
        with pytest.raises(sqlite3.OperationalError):
            _summary(connection, start, start + timedelta(days=1))
        record_price_observation(connection, offer(), observed_at=start)
        connection.execute("UPDATE market_price_observations SET price = 'NaN'")
        with pytest.raises(ValueError):
            _summary(connection, start, start + timedelta(days=1))
