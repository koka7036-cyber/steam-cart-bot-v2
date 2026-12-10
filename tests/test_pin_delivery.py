import ast
from pathlib import Path
from unittest.mock import Mock

from inventory_stock_adapter import stock_from_inventory_cache
from runtime.store_operation_gate import StoreOperationGate


def test_delivery_game_summary_redacts_registered_secrets_and_is_bounded():
    from funpay_orders import compact_funpay_text
    from log_redaction import redact_text, register_secret

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    helper = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_safe_delivery_games_summary"
    )
    namespace = {"redact_text": redact_text, "compact_funpay_text": compact_funpay_text}
    exec(compile(ast.Module(body=[helper], type_ignores=[]), str(bot_path), "exec"), namespace)

    secret = "synthetic-session-secret-for-games"
    register_secret("test_delivery_game_summary", secret)
    try:
        result = namespace["_safe_delivery_games_summary"](["Game " * 500, secret])
    finally:
        register_secret("test_delivery_game_summary", "")

    assert len(result) <= 1200
    assert secret not in result


def test_pin_delivery_notifies_admin_with_available_stock():
    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    delivery = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"_execute_delivery_locked", "_safe_delivery_games_summary"}
    ]
    updated_cache = {"games": {}}
    available_counter = Mock(return_value=(4, []))
    bot = Mock()
    namespace = {
        "bot": bot,
        "pick_cards_for_sets": Mock(return_value=(["asset"], (updated_cache, ["Game"], {}), None)),
        "save_json": Mock(),
        "send_trade_offer": Mock(return_value=("sent", "", "987654321")),
        "time": Mock(time=Mock(return_value=123)),
        "apply_reserved_assets_to_cache": Mock(return_value=updated_cache),
        "pending_customer_codes": {},
        "count_reserved_sets": Mock(),
        "count_sold_sets": Mock(),
        "stock_from_inventory_cache": stock_from_inventory_cache,
        "count_available_sets": available_counter,
        "redact_text": lambda text: text,
        "compact_funpay_text": lambda text, max_chars: text[:max_chars],
        "DB_FILE": "db.json",
        "CACHE_FILE": "cache.json",
    }
    # Load only the handler, without running the bot's startup code.
    exec(compile(ast.Module(body=delivery, type_ignores=[]), str(bot_path), "exec"), namespace)

    db = {"admin_id": 42, "vouchers": {"PIN": {"sets": 1}}}
    assert namespace["_execute_delivery_locked"](1, "PIN", "stub-trade-url", db) is True
    available_counter.assert_called_once_with(updated_cache)
    bot.send_message.assert_any_call(
        42,
        "💰 Предложение Steam создано (FUNPAY)!\n"
        "Код: PIN\n"
        "ID предложения: 987654321\n"
        "Отправлено: Game\n"
        "Остаток доступных сетов: 4\n"
        "🚨 Критический остаток: меньше 5 полных сетов. Обнови склад и проверь запас.",
    )


def test_pin_delivery_saves_recounted_total_cards():
    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"_execute_delivery_locked", "_safe_delivery_games_summary", "pick_cards_for_sets", "count_available_sets"}
    ]
    initial_cache = {
        "steamid64": "76561197960265729",
        "total_cards": 10,
        "games": {"Game": {f"Card {i}": [str(i), str(i + 5)] for i in range(5)}},
    }

    def filter_cache(cache, **_kwargs):
        games = {
            game: {card: list(assets) for card, assets in cards.items()}
            for game, cards in cache["games"].items()
        }
        return {
            "steamid64": cache.get("steamid64"),
            "games": games,
            "total_cards": sum(len(assets) for cards in games.values() for assets in cards.values()),
        }

    save_json = Mock()
    namespace = {
        "bot": Mock(),
        "load_json": Mock(return_value=initial_cache),
        "inventory_cache_freshness_error": Mock(return_value=None),
        "save_json": save_json,
        "send_trade_offer": Mock(return_value=("sent", "", "987654321")),
        "time": Mock(time=Mock(return_value=123)),
        "apply_reserved_assets_to_cache": Mock(side_effect=filter_cache),
        "pending_customer_codes": {},
        "DB_FILE": "db.json",
        "CACHE_FILE": "cache.json",
        "STEAM_ID": "76561197960265729",
        "redact_text": lambda text: text,
        "compact_funpay_text": lambda text, max_chars: text[:max_chars],
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(bot_path), "exec"), namespace)

    db = {"vouchers": {"PIN": {"sets": 1}}}
    assert namespace["_execute_delivery_locked"](1, "PIN", "stub-trade-url", db) is True
    assert db["vouchers"]["PIN"]["steamid64"] == "76561197960265729"
    assert namespace["send_trade_offer"].call_args.kwargs["authorization"]["steamid64"] == "76561197960265729"
    filename, saved_cache = save_json.call_args.args
    assert filename == "cache.json"
    assert sum(len(assets) for cards in saved_cache["games"].values() for assets in cards.values()) == 5
    assert saved_cache["total_cards"] == 5


def test_pin_delivery_quarantines_authorized_send_exception_without_retry():
    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    delivery = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_execute_delivery_locked"
    )
    ledger = {"admin_id": 42, "vouchers": {"PIN": {"sets": 1}}}
    send = Mock(side_effect=TypeError("authorization result decoding failed SECRET_MARKER"))
    saved = []
    namespace = {
        "bot": Mock(),
        "pick_cards_for_sets": Mock(return_value=(
            ["12345"], ({"games": {}}, ["Game"], {}), None,
        )),
        "save_json": lambda path, data: saved.append((path, {
            "delivery_state": data["vouchers"]["PIN"].get("delivery_state"),
            "reserved_asset_ids": data["vouchers"]["PIN"].get("reserved_asset_ids"),
        })),
        "send_trade_offer": send,
        "time": Mock(time=Mock(return_value=123)),
        "logging": Mock(),
        "DB_FILE": "db.json",
        "pending_customer_codes": {},
    }
    exec(compile(ast.Module(body=[delivery], type_ignores=[]), str(bot_path), "exec"), namespace)

    result = namespace["_execute_delivery_locked"](
        1, "PIN", "stub-trade-url", ledger,
    )

    assert result is False
    assert send.call_count == 1
    assert send.call_args.kwargs["authorization"] == {
        "source": "voucher", "code": "PIN", "asset_ids": ["12345"], "steamid64": None,
    }
    assert saved == [("db.json", {
        "delivery_state": "sending", "reserved_asset_ids": ["12345"],
    }), ("db.json", {
        "delivery_state": "uncertain", "reserved_asset_ids": ["12345"],
    })]
    assert "SECRET_MARKER" not in ledger["vouchers"]["PIN"].get("delivery_error", "")
    assert "неопределённым результатом" in namespace["bot"].send_message.call_args.args[1].lower()


def test_pin_delivery_cache_write_failure_keeps_sold_assets_filtered():
    from copy import deepcopy

    import pytest
    from funpay_orders import filter_reserved_assets

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    delivery = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"_execute_delivery_locked", "_safe_delivery_games_summary"}
    ]
    stale_cache = {
        "games": {"Game": {"Card A": ["12345", "98765"]}},
        "total_cards": 2,
    }
    updated_cache = {"games": {"Game": {"Card A": ["98765"]}}, "total_cards": 1}
    ledger = {"admin_id": 42, "vouchers": {"PIN": {"sets": 1}}}
    persisted_db = {}

    def save(path, data):
        if path == "db.json":
            persisted_db.update(deepcopy(data))
        elif path == "cache.json":
            raise OSError("synthetic cache write failure")

    namespace = {
        "bot": Mock(),
        "pick_cards_for_sets": Mock(return_value=(
            ["12345"], (updated_cache, ["Game"], {}), None,
        )),
        "save_json": save,
        "send_trade_offer": Mock(return_value=("sent", "sent", "987654321")),
        "time": Mock(time=Mock(return_value=123)),
        "apply_reserved_assets_to_cache": lambda cache, vouchers: filter_reserved_assets(
            cache, {}, vouchers,
        ),
        "pending_customer_codes": {},
        "DB_FILE": "db.json",
        "CACHE_FILE": "cache.json",
        "redact_text": lambda text: text,
        "compact_funpay_text": lambda text, max_chars: text[:max_chars],
    }
    exec(compile(ast.Module(body=delivery, type_ignores=[]), str(bot_path), "exec"), namespace)

    with pytest.raises(OSError, match="synthetic cache write failure"):
        namespace["_execute_delivery_locked"](1, "PIN", "stub-trade-url", ledger)

    voucher = persisted_db["vouchers"]["PIN"]
    assert voucher["used"] is True
    assert voucher["trade_offer_id"] == "987654321"
    assert voucher["reserved_asset_ids"] == ["12345"]
    projected = filter_reserved_assets(stale_cache, {}, persisted_db["vouchers"])
    assert projected["games"]["Game"]["Card A"] == ["98765"]
    assert projected["total_cards"] == 1


def test_pin_delivery_completion_ledger_write_failure_keeps_sending_reservation():
    from copy import deepcopy

    import pytest
    from funpay_orders import voucher_redemption_block_reason

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    delivery = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"_execute_delivery_locked", "_safe_delivery_games_summary"}
    ]
    ledger = {"admin_id": 42, "vouchers": {"PIN": {"sets": 1}}}
    durable_db = {}
    db_writes = 0
    cache_writes = []
    send = Mock(return_value=("sent", "offer created", "987654321"))

    def save(path, data):
        nonlocal db_writes
        if path == "db.json":
            db_writes += 1
            if db_writes == 2:
                raise OSError("synthetic completion ledger write failure")
            durable_db.update(deepcopy(data))
        else:
            cache_writes.append(path)

    namespace = {
        "bot": Mock(),
        "pick_cards_for_sets": Mock(return_value=(
            ["12345"], ({"games": {}}, ["Game"], {}), None,
        )),
        "save_json": save,
        "send_trade_offer": send,
        "time": Mock(time=Mock(return_value=123)),
        "DB_FILE": "db.json",
        "CACHE_FILE": "cache.json",
        "pending_customer_codes": {},
        "redact_text": lambda text: text,
        "compact_funpay_text": lambda text, max_chars: text[:max_chars],
    }
    exec(compile(ast.Module(body=delivery, type_ignores=[]), str(bot_path), "exec"), namespace)

    with pytest.raises(OSError, match="synthetic completion ledger write failure"):
        namespace["_execute_delivery_locked"](1, "PIN", "stub-trade-url", ledger)

    assert send.call_count == 1
    voucher = durable_db["vouchers"]["PIN"]
    assert voucher["delivery_state"] == "sending"
    assert voucher["reserved_asset_ids"] == ["12345"]
    assert "trade_offer_id" not in voucher
    assert "used" not in voucher
    assert voucher_redemption_block_reason(voucher) is not None
    assert cache_writes == []


def test_pin_delivery_reservation_write_failure_stops_before_steam_call():
    import pytest

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    delivery = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_execute_delivery_locked"
    )
    send = Mock()
    save = Mock(side_effect=OSError("synthetic reservation ledger write failure"))
    namespace = {
        "bot": Mock(),
        "pick_cards_for_sets": Mock(return_value=(
            ["12345"], ({"games": {}}, ["Game"], {}), None,
        )),
        "save_json": save,
        "send_trade_offer": send,
        "DB_FILE": "db.json",
        "pending_customer_codes": {},
    }
    exec(compile(ast.Module(body=[delivery], type_ignores=[]), str(bot_path), "exec"), namespace)

    with pytest.raises(OSError, match="synthetic reservation ledger write failure"):
        namespace["_execute_delivery_locked"](
            1, "PIN", "stub-trade-url", {"vouchers": {"PIN": {"sets": 1}}},
        )

    save.assert_called_once()
    assert save.call_args.args[0] == "db.json"
    assert save.call_args.args[1]["vouchers"]["PIN"]["delivery_state"] == "sending"
    assert save.call_args.args[1]["vouchers"]["PIN"]["reserved_asset_ids"] == ["12345"]
    send.assert_not_called()


def test_pin_delivery_fails_closed_when_persisted_voucher_json_is_ambiguous():
    import ast
    from contextlib import nullcontext

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "execute_delivery"
    )
    bot = Mock()
    load = Mock(side_effect=ValueError("duplicate JSON key"))
    pick = Mock()
    namespace = {
        "delivery_lock": nullcontext(),
        "_store_operation_gate": StoreOperationGate(),
        "load_json_for_update": load,
        "DB_FILE": "synthetic-db.json",
        "bot": bot,
        "pick_cards_for_sets": pick,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    assert namespace["execute_delivery"](1, "PIN", "unused-trade-url", {}) is False

    load.assert_called_once_with("synthetic-db.json", {"admin_id": None, "vouchers": {}})
    bot.send_message.assert_called_once()
    assert "не удалось безопасно проверить" in bot.send_message.call_args.args[1]
    pick.assert_not_called()


def test_pin_recipient_unverified_keeps_reservation_and_does_not_mark_code_used():
    from copy import deepcopy
    from funpay_orders import voucher_redemption_block_reason

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    delivery = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_execute_delivery_locked"
    )
    ledger = {"admin_id": 42, "vouchers": {"PIN": {"sets": 1}}}
    saves = []
    telegram_bot = Mock()
    pending = {1: "PIN"}
    namespace = {
        "bot": telegram_bot,
        "pick_cards_for_sets": Mock(return_value=(
            ["12345"], ({"games": {}}, ["Game"], {}), None,
        )),
        "save_json": lambda path, data: saves.append((path, deepcopy(data))),
        "send_trade_offer": Mock(return_value=(
            "recipient_unverified", "Steam recipient is not independently confirmed.", None,
        )),
        "DB_FILE": "db.json",
        "CACHE_FILE": "cache.json",
        "pending_customer_codes": pending,
    }
    exec(compile(ast.Module(body=[delivery], type_ignores=[]), str(bot_path), "exec"), namespace)

    result = namespace["_execute_delivery_locked"](1, "PIN", "stub-trade-url", ledger)

    voucher = ledger["vouchers"]["PIN"]
    assert result is False
    assert voucher["delivery_state"] == "recipient_unverified"
    assert voucher["reserved_asset_ids"] == ["12345"]
    assert "used" not in voucher
    assert "trade_offer_id" not in voucher
    assert voucher_redemption_block_reason(voucher) is not None
    assert [path for path, _saved in saves] == ["db.json", "db.json"]
    assert "CACHE_FILE" not in [path for path, _saved in saves]
    assert pending == {}
    assert "предложение не отправлялось" in telegram_bot.send_message.call_args.args[1].lower()


def test_reset_command_keeps_uncertain_voucher_and_reservation_blocked():
    from contextlib import nullcontext
    from types import SimpleNamespace

    from funpay_orders import voucher_reset_block_reason

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    handler = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "reset_voucher_cmd"
    )
    handler.decorator_list = []
    db = {"admin_id": 42, "vouchers": {"PIN": {
        "used": False,
        "delivery_state": "uncertain",
        "reserved_asset_ids": ["12345"],
    }}}
    save = Mock()
    telegram_bot = Mock()
    namespace = {
        "load_json": lambda *_args: db,
        "save_json": save,
        "bot": telegram_bot,
        "DB_FILE": "db.json",
        "delivery_lock": nullcontext(),
        "voucher_reset_block_reason": voucher_reset_block_reason,
    }
    exec(compile(ast.Module(body=[handler], type_ignores=[]), str(bot_path), "exec"), namespace)
    message = SimpleNamespace(
        chat=SimpleNamespace(id=42, type="private"),
        from_user=SimpleNamespace(id=42),
        text="/reset PIN",
    )

    namespace["reset_voucher_cmd"](message)

    save.assert_not_called()
    assert db["vouchers"]["PIN"]["delivery_state"] == "uncertain"
    assert db["vouchers"]["PIN"]["reserved_asset_ids"] == ["12345"]
    assert "не сброшен" in telegram_bot.send_message.call_args.args[1].lower()


def test_funpay_voucher_generation_reloads_db_while_delivery_lock_is_held():
    from copy import deepcopy
    from types import SimpleNamespace

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    handler = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "gen_codes_formatted"
    )
    handler.decorator_list = []
    lock_state = {"held": False}

    class DeliveryLock:
        def __enter__(self):
            assert not lock_state["held"]
            lock_state["held"] = True

        def __exit__(self, *_args):
            lock_state["held"] = False

    initial = {"admin_id": 42, "vouchers": {"PIN": {"sets": 1}}}
    latest = {"admin_id": 42, "vouchers": {
        "PIN": {"sets": 1, "delivery_state": "sending", "reserved_asset_ids": ["asset-1"]}
    }}
    reads = []
    snapshots = iter((initial, latest))
    writes = []

    def load_json(path, _default):
        reads.append((path, lock_state["held"]))
        return deepcopy(next(snapshots))

    def save_json(path, data):
        writes.append((path, deepcopy(data), lock_state["held"]))

    namespace = {
        "load_json": load_json,
        "load_json_for_update": load_json,
        "save_json": save_json,
        "DB_FILE": "vouchers.json",
        "delivery_lock": DeliveryLock(),
        "random": SimpleNamespace(choices=lambda _population, k: list("ABC123")),
        "string": __import__("string"),
        "time": SimpleNamespace(time=lambda: 123),
        "bot": SimpleNamespace(send_message=Mock()),
    }
    exec(compile(ast.Module(body=[handler], type_ignores=[]), str(bot_path), "exec"), namespace)
    message = SimpleNamespace(chat=SimpleNamespace(id=42), text="🟢 Коды FunPay (1 сет)")

    namespace["gen_codes_formatted"](message)

    assert reads == [("vouchers.json", False), ("vouchers.json", True)]
    assert writes[0][0] == "vouchers.json"
    assert writes[0][2] is True
    assert writes[0][1]["vouchers"]["PIN"]["delivery_state"] == "sending"
    assert writes[0][1]["vouchers"]["PIN"]["reserved_asset_ids"] == ["asset-1"]


def test_funpay_reset_reloads_live_voucher_state_under_delivery_lock():
    from copy import deepcopy
    from types import SimpleNamespace

    import pytest
    from funpay_orders import voucher_reset_block_reason

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    handler = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "reset_voucher_cmd"
    )
    handler.decorator_list = []
    lock_state = {"held": False}

    class DeliveryLock:
        def __enter__(self):
            assert not lock_state["held"]
            lock_state["held"] = True

        def __exit__(self, *_args):
            lock_state["held"] = False

    initial = {"admin_id": 42, "vouchers": {"PIN": {"sets": 1}}}
    latest = {"admin_id": 42, "vouchers": {
        "PIN": {"sets": 1, "delivery_state": "sending", "reserved_asset_ids": ["asset-1"]}
    }}
    reads = []
    snapshots = iter((initial, latest))
    save = Mock(side_effect=lambda *_args: pytest.fail("live sending voucher must not be reset"))
    telegram_bot = Mock()

    def load_json(path, _default):
        reads.append((path, lock_state["held"]))
        return deepcopy(next(snapshots))

    namespace = {
        "load_json": load_json,
        "save_json": save,
        "DB_FILE": "vouchers.json",
        "delivery_lock": DeliveryLock(),
        "voucher_reset_block_reason": voucher_reset_block_reason,
        "bot": telegram_bot,
    }
    exec(compile(ast.Module(body=[handler], type_ignores=[]), str(bot_path), "exec"), namespace)
    message = SimpleNamespace(
        chat=SimpleNamespace(id=42, type="private"),
        from_user=SimpleNamespace(id=42),
        text="/reset PIN",
    )

    namespace["reset_voucher_cmd"](message)

    assert reads == [("vouchers.json", False), ("vouchers.json", True)]
    save.assert_not_called()
    assert "не сброшен" in telegram_bot.send_message.call_args.args[1].lower()


def test_playerok_voucher_generation_keeps_isolated_unlocked_path():
    from types import SimpleNamespace

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    handler = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "gen_codes_formatted"
    )
    handler.decorator_list = []
    db = {"admin_id": 42, "vouchers": {}}
    lock = SimpleNamespace(
        __enter__=Mock(side_effect=AssertionError("Playerok generation must remain isolated")),
    )
    loads = Mock(return_value=db)
    save = Mock()
    bot_mock = SimpleNamespace(send_message=Mock())
    codes = iter((list(value) for value in ("ABC123", "DEF456", "GHI789", "JKL012", "MNO345")))
    namespace = {
        "load_json": loads,
        "save_json": save,
        "DB_FILE": "vouchers.json",
        "delivery_lock": lock,
        "random": SimpleNamespace(choices=lambda _population, k: next(codes)),
        "string": __import__("string"),
        "time": SimpleNamespace(time=lambda: 123),
        "bot": bot_mock,
        "BOT_USERNAME": "test_bot",
    }
    exec(compile(ast.Module(body=[handler], type_ignores=[]), str(bot_path), "exec"), namespace)
    message = SimpleNamespace(chat=SimpleNamespace(id=42), text="🔵 Коды Playerok (1 сет)")

    namespace["gen_codes_formatted"](message)

    loads.assert_called_once()
    save.assert_called_once_with("vouchers.json", db)
    assert len(db["vouchers"]) == 5
    assert all(voucher["platform"] == "playerok" for voucher in db["vouchers"].values())
    assert lock.__enter__.call_count == 0


def test_playerok_reset_keeps_existing_unlocked_path():
    from types import SimpleNamespace

    from funpay_orders import voucher_reset_block_reason

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    handler = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "reset_voucher_cmd"
    )
    handler.decorator_list = []
    db = {"admin_id": 42, "vouchers": {"PIN": {"sets": 1, "platform": "playerok"}}}
    lock = SimpleNamespace(
        __enter__=Mock(side_effect=AssertionError("Playerok reset must remain isolated")),
    )
    save = Mock()
    bot_mock = SimpleNamespace(send_message=Mock())
    namespace = {
        "load_json": lambda *_args: db,
        "save_json": save,
        "DB_FILE": "vouchers.json",
        "delivery_lock": lock,
        "voucher_reset_block_reason": voucher_reset_block_reason,
        "bot": bot_mock,
    }
    exec(compile(ast.Module(body=[handler], type_ignores=[]), str(bot_path), "exec"), namespace)
    message = SimpleNamespace(
        chat=SimpleNamespace(id=42, type="private"),
        from_user=SimpleNamespace(id=42),
        text="/reset PIN",
    )

    namespace["reset_voucher_cmd"](message)

    save.assert_called_once_with("vouchers.json", db)
    assert db["vouchers"]["PIN"]["used"] is False
    assert lock.__enter__.call_count == 0


def test_cold_start_voucher_recovery_reads_and_saves_under_delivery_lock():
    from copy import deepcopy
    from types import SimpleNamespace
    import time

    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "recover_interrupted_funpay_deliveries"
    )
    lock_state = {"held": False}

    class DeliveryLock:
        def __enter__(self):
            assert not lock_state["held"]
            lock_state["held"] = True

        def __exit__(self, *_args):
            lock_state["held"] = False

    persisted_db = {"admin_id": 42, "vouchers": {
        "PIN": {"delivery_state": "sending", "reserved_asset_ids": ["asset-1"]}
    }}
    read_locks = []
    write_locks = []

    def load_json(path, _default):
        assert path == "db.json"
        read_locks.append(lock_state["held"])
        return deepcopy(persisted_db)

    def save_json(path, value):
        assert path == "db.json"
        write_locks.append(lock_state["held"])
        persisted_db.clear()
        persisted_db.update(deepcopy(value))

    namespace = {
        "load_funpay_orders": lambda: {"orders": {}, "refunds": {}},
        "load_json": load_json,
        "load_json_for_update": load_json,
        "save_json": save_json,
        "funpay_orders_lock": __import__("contextlib").nullcontext(),
        "delivery_lock": DeliveryLock(),
        "time": time,
        "FP_ORDERS_FILE": "orders.json",
        "DB_FILE": "db.json",
        "bot": SimpleNamespace(send_message=Mock()),
        "log_funpay_audit": Mock(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(bot_path), "exec"), namespace)

    namespace["recover_interrupted_funpay_deliveries"]()

    assert read_locks == [True]
    assert write_locks == [True]
    assert persisted_db["vouchers"]["PIN"]["delivery_state"] == "uncertain"
    assert persisted_db["vouchers"]["PIN"]["reserved_asset_ids"] == ["asset-1"]
