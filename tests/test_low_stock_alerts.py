import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("TG_TOKEN", "123456:TEST")
os.environ.setdefault("CARDBOT_DATA_DIR", str(Path(__file__).resolve().parent / ".runtime-test"))

import bot  # noqa: E402
from product_model import Product  # noqa: E402
from low_stock_alerts import load_low_stock_alert_state, plan_low_stock_alerts


def config(minimum=2):
    return {"products": {"p1": {"minimum_quantity": minimum, "target_quantity": 5, "maximum_quantity": 9}}}


def product(quantity, name="Card"):
    return SimpleNamespace(product_id="p1", quantity=quantity, name=name)


def test_low_stock_alert_is_created_at_or_below_minimum():
    for quantity in (2, 1, 0):
        result = plan_low_stock_alerts([product(quantity)], config(), {"version": 1, "active": {}})
        assert result.message is not None
        assert result.notified_product_ids == ("p1",)
        assert result.state["active"] == {"p1": 2}


def test_low_stock_alert_is_deduplicated_until_stock_recovers():
    active = {"version": 1, "active": {"p1": 2}}
    still_low = plan_low_stock_alerts([product(0)], config(), active)
    recovered = plan_low_stock_alerts([product(3)], config(), active)
    low_again = plan_low_stock_alerts([product(2)], config(), recovered.state)

    assert still_low.message is None
    assert recovered.state == {"version": 1, "active": {}}
    assert low_again.message is not None


def test_removed_product_resets_alert_episode_for_a_later_readd():
    active = {"version": 1, "active": {"p1": 2}}

    removed = plan_low_stock_alerts([], config(), active)
    readded = plan_low_stock_alerts([product(1)], config(), removed.state)

    assert removed.state == {"version": 1, "active": {}}
    assert readded.message is not None
    assert readded.notified_product_ids == ("p1",)


def test_changed_minimum_starts_a_new_alert_episode():
    result = plan_low_stock_alerts([product(2)], config(3), {"version": 1, "active": {"p1": 2}})
    assert result.message is not None
    assert result.state["active"] == {"p1": 3}


def test_alert_fields_are_html_escaped_and_message_is_bounded():
    result = plan_low_stock_alerts(
        [product(0, "<Card>" * 1000)],
        config(),
        {"version": 1, "active": {}},
    )
    assert len(result.message) <= 3500
    assert "&lt;Card&gt;" in result.message
    assert "<Card>" not in result.message
    assert "внешний склад не подтверждён" in result.message


def test_low_stock_alert_redacts_registered_secret_from_product_name_and_id():
    from log_redaction import register_secret

    secret = "synthetic-product-secret-marker"
    register_secret("test_low_stock_product_secret", secret)
    try:
        item = SimpleNamespace(product_id=secret, quantity=0, name=f"Card {secret}")
        result = plan_low_stock_alerts(
            [item],
            {"products": {secret: {"minimum_quantity": 2, "target_quantity": 5, "maximum_quantity": 9}}},
            {"version": 1, "active": {}},
        )
    finally:
        register_secret("test_low_stock_product_secret", "")

    assert secret not in result.message
    assert result.message.count("[REDACTED]") >= 2


@pytest.mark.parametrize("state", [None, {}, {"version": True, "active": {}}, {"version": 1, "active": {" p1 ": 2}}, {"version": 1, "active": {"p1": True}}])
def test_corrupt_alert_state_fails_closed(state):
    with pytest.raises(ValueError, match="state is invalid"):
        plan_low_stock_alerts([product(0)], config(), state)


def test_missing_alert_state_starts_empty(tmp_path):
    assert load_low_stock_alert_state(tmp_path / "missing.json") == {"version": 1, "active": {}}


@pytest.mark.parametrize(
    "contents",
    (
        '{"version":1,"version":1,"active":{}}',
        '{"version":1,"active":{"p1":2,"p1":3}}',
    ),
)
def test_duplicate_alert_state_json_keys_fail_closed_without_rewrite(tmp_path, contents):
    path = tmp_path / "state.json"
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(ValueError, match="unavailable or corrupted"):
        load_low_stock_alert_state(path)

    assert path.read_text(encoding="utf-8") == contents


def test_oversized_alert_state_is_rejected_before_full_read(tmp_path, monkeypatch):
    import low_stock_alerts

    path = tmp_path / "state.json"
    path.write_bytes(b" " * 11)
    monkeypatch.setattr(low_stock_alerts, "MAX_LOW_STOCK_ALERT_STATE_BYTES", 10)

    with pytest.raises(ValueError, match="exceeds the supported size"):
        load_low_stock_alert_state(path)


def test_alert_state_output_size_is_bounded(monkeypatch):
    import low_stock_alerts

    monkeypatch.setattr(low_stock_alerts, "MAX_LOW_STOCK_ALERT_STATE_BYTES", 10)
    with pytest.raises(ValueError, match="exceeds the supported size"):
        plan_low_stock_alerts([product(0)], config(), {"version": 1, "active": {}})


def _prepare_bot_alert_check(monkeypatch, state_path, events):
    admin_db = {"admin_id": 42}

    def load_json(path, default):
        if path == bot.DB_FILE:
            return admin_db
        return default

    def load_alert_state(_path):
        if not state_path.exists():
            return {"version": 1, "active": {}}
        try:
            return json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("low stock alert state is unavailable or corrupted") from exc

    def save_json(path, data):
        events.append("persist")
        state_path.write_text(json.dumps(data), encoding="utf-8")

    monkeypatch.setattr(bot, "STOCK_ALERT_STATE_FILE", str(state_path))
    monkeypatch.setattr(bot, "load_json", load_json)
    monkeypatch.setattr(bot, "load_low_stock_alert_state", load_alert_state)
    monkeypatch.setattr(bot, "load_catalog", lambda _path: [Product("p1", "cards", "Card", "local", "src", 1, 2, "RUB", 1, "manual", "low")])
    monkeypatch.setattr(bot, "load_stock_threshold_config", lambda _path: config())
    monkeypatch.setattr(bot, "save_json", save_json)


def test_bot_persists_episode_before_send_and_suppresses_repeats(monkeypatch, tmp_path):
    state_path = tmp_path / "stock_alert_state.json"
    events = []
    _prepare_bot_alert_check(monkeypatch, state_path, events)
    monkeypatch.setattr(bot.bot, "send_message", lambda _admin, _text, **_kwargs: events.append("send"))

    bot._check_low_stock_and_notify()
    assert events == ["persist", "send"]

    events.clear()
    bot._check_low_stock_and_notify()
    assert events == []


def test_bot_does_not_send_when_alert_state_cannot_be_persisted(monkeypatch, tmp_path):
    state_path = tmp_path / "stock_alert_state.json"
    events = []
    _prepare_bot_alert_check(monkeypatch, state_path, events)
    monkeypatch.setattr(bot, "save_json", lambda *_args: (_ for _ in ()).throw(OSError("synthetic write failure")))
    monkeypatch.setattr(bot.bot, "send_message", lambda *_args, **_kwargs: events.append("send"))

    with pytest.raises(OSError, match="synthetic write failure"):
        bot._check_low_stock_and_notify()
    assert events == []


def test_bot_does_not_retry_uncertain_telegram_delivery(monkeypatch, tmp_path, caplog):
    state_path = tmp_path / "stock_alert_state.json"
    events = []
    _prepare_bot_alert_check(monkeypatch, state_path, events)

    def timeout_after_possible_acceptance(*_args, **_kwargs):
        events.append("attempt")
        raise TimeoutError("sensitive response detail")

    monkeypatch.setattr(bot.bot, "send_message", timeout_after_possible_acceptance)
    bot._check_low_stock_and_notify()
    assert events == ["persist", "attempt"]
    assert "TimeoutError" in caplog.text
    assert "sensitive response detail" not in caplog.text

    events.clear()
    bot._check_low_stock_and_notify()
    assert events == []


def test_bot_corrupt_alert_state_fails_closed_without_sending(monkeypatch, tmp_path):
    state_path = tmp_path / "stock_alert_state.json"
    state_path.write_text("{", encoding="utf-8")
    events = []
    _prepare_bot_alert_check(monkeypatch, state_path, events)
    monkeypatch.setattr(bot.bot, "send_message", lambda *_args, **_kwargs: events.append("send"))

    with pytest.raises(ValueError, match="unavailable or corrupted"):
        bot._check_low_stock_and_notify()
    assert events == []
