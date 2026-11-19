import ast
from pathlib import Path
from unittest.mock import Mock

from inventory_stock_adapter import stock_from_inventory_cache


def test_pin_delivery_notifies_admin_with_available_stock():
    bot_path = Path(__file__).resolve().parents[1] / "bot.py"
    tree = ast.parse(bot_path.read_text(encoding="utf-8"))
    delivery = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_execute_delivery_locked"
    )
    updated_cache = {"games": {}}
    available_counter = Mock(return_value=(4, []))
    bot = Mock()
    namespace = {
        "bot": bot,
        "pick_cards_for_sets": Mock(return_value=(["asset"], (updated_cache, ["Game"], {}), None)),
        "save_json": Mock(),
        "send_trade_offer": Mock(return_value=("sent", "", "offer-id")),
        "time": Mock(time=Mock(return_value=123)),
        "apply_reserved_assets_to_cache": Mock(return_value=updated_cache),
        "pending_customer_codes": {},
        "count_reserved_sets": Mock(),
        "count_sold_sets": Mock(),
        "stock_from_inventory_cache": stock_from_inventory_cache,
        "count_available_sets": available_counter,
        "DB_FILE": "db.json",
        "CACHE_FILE": "cache.json",
    }
    # Load only the handler, without running the bot's startup code.
    exec(compile(ast.Module(body=[delivery], type_ignores=[]), str(bot_path), "exec"), namespace)

    db = {"admin_id": 42, "vouchers": {"PIN": {"sets": 1}}}
    assert namespace["_execute_delivery_locked"](1, "PIN", "stub-trade-url", db) is True
    available_counter.assert_called_once_with(updated_cache)
    bot.send_message.assert_any_call(
        42,
        "💰 Предложение Steam создано (FUNPAY)!\n"
        "Код: PIN\n"
        "ID предложения: offer-id\n"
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
        and node.name in {"_execute_delivery_locked", "pick_cards_for_sets"}
    ]
    initial_cache = {
        "total_cards": 10,
        "games": {"Game": {f"Card {i}": [str(i), str(i + 5)] for i in range(5)}},
    }

    def filter_cache(cache, **_kwargs):
        games = {
            game: {card: list(assets) for card, assets in cards.items()}
            for game, cards in cache["games"].items()
        }
        return {
            "games": games,
            "total_cards": sum(len(assets) for cards in games.values() for assets in cards.values()),
        }

    save_json = Mock()
    namespace = {
        "bot": Mock(),
        "load_json": Mock(return_value=initial_cache),
        "inventory_cache_freshness_error": Mock(return_value=None),
        "save_json": save_json,
        "send_trade_offer": Mock(return_value=("sent", "", "offer-id")),
        "time": Mock(time=Mock(return_value=123)),
        "apply_reserved_assets_to_cache": Mock(side_effect=filter_cache),
        "pending_customer_codes": {},
        "DB_FILE": "db.json",
        "CACHE_FILE": "cache.json",
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(bot_path), "exec"), namespace)

    db = {"vouchers": {"PIN": {"sets": 1}}}
    assert namespace["_execute_delivery_locked"](1, "PIN", "stub-trade-url", db) is True
    filename, saved_cache = save_json.call_args.args
    assert filename == "cache.json"
    assert sum(len(assets) for cards in saved_cache["games"].values() for assets in cards.values()) == 5
    assert saved_cache["total_cards"] == 5
