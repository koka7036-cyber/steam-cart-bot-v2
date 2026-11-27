from demand_preview import build_demand_preview, confirmed_demand_events


def order(timestamp=100, quantity=2, status="completed", refunded=False):
    return {
        "status": status,
        "sets_total": quantity,
        "completion_notification_at": timestamp,
        "funpay_refunded": refunded,
    }


def test_only_completed_unrefunded_orders_become_events():
    events, skipped = confirmed_demand_events({"orders": {
        "paid": order(status="awaiting_input"),
        "sold": order(timestamp=100, quantity=2),
        "refunded": order(timestamp=100, refunded=True),
    }})
    assert events == [{"timestamp": 100.0, "quantity": 2, "confirmed": True, "source": "funpay"}]
    assert skipped == 0


def test_completed_order_without_timestamp_is_reported_not_inferred():
    events, skipped = confirmed_demand_events({"orders": {"old": {
        "status": "completed", "sets_total": 2, "updated_at": 999
    }}})
    assert events == []
    assert skipped == 1


def test_manual_resolution_timestamp_is_supported():
    events, _ = confirmed_demand_events({"manual": {
        "status": "completed", "sets_total": 1, "resolved_at": 200
    }})
    assert events[0]["timestamp"] == 200.0


def test_preview_renders_read_only_report():
    text = build_demand_preview({"orders": {"sold": order(timestamp=100)}}, now=86400 + 100, period_days=7)
    assert "Подтверждённые продажи: <b>1</b>" in text
    assert "Продано наборов: <b>2</b>" in text
    assert "Read-only" in text


def test_preview_without_confirmed_sales_does_not_forecast():
    text = build_demand_preview({"orders": {}}, now=1000)
    assert "прогноз не строится" in text