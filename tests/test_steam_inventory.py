"""Regression tests for safe Steam inventory pagination."""
import ast
from pathlib import Path
import random
import re
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from steam_inventory import (
    SteamInventoryPaginationError,
    SteamInventoryRateLimitError,
    collect_inventory_pages,
    parse_retry_after_seconds,
)


def asset(asset_id):
    return {"assetid": str(asset_id), "classid": "100", "instanceid": "0"}


def description(name):
    return {
        "classid": "100",
        "instanceid": "0",
        "market_hash_name": name,
        "tags": [],
    }


def test_collect_inventory_pages_returns_single_page():
    calls = []

    def fetch_page(cursor):
        calls.append(cursor)
        return {
            "success": 1,
            "assets": [asset(1), asset(2)],
            "descriptions": [description("Card")],
            "more_items": 0,
        }

    assets, descriptions = collect_inventory_pages(fetch_page)

    assert calls == [None]
    assert [item["assetid"] for item in assets] == ["1", "2"]
    assert descriptions["100_0"]["market_hash_name"] == "Card"


def test_collect_inventory_pages_follows_last_assetid_and_merges_pages():
    calls = []
    pages = [
        {
            "success": 1,
            "assets": [asset(1)],
            "descriptions": [description("Card A")],
            "more_items": 1,
            "last_assetid": "1",
        },
        {
            "success": 1,
            "assets": [asset(2)],
            "descriptions": [
                {
                    "classid": "200",
                    "instanceid": "0",
                    "market_hash_name": "Card B",
                    "tags": [],
                }
            ],
            "more_items": 0,
        },
    ]

    def fetch_page(cursor):
        calls.append(cursor)
        return pages.pop(0)

    assets, descriptions = collect_inventory_pages(fetch_page)

    assert calls == [None, "1"]
    assert [item["assetid"] for item in assets] == ["1", "2"]
    assert set(descriptions) == {"100_0", "200_0"}


def test_collect_inventory_pages_rejects_missing_next_cursor():
    with pytest.raises(SteamInventoryPaginationError, match="не вернул last_assetid"):
        collect_inventory_pages(
            lambda cursor: {
                "success": 1,
                "assets": [asset(1)],
                "descriptions": [description("Card")],
                "more_items": 1,
            }
        )


def test_collect_inventory_pages_rejects_repeated_cursor():
    pages = [
        {
            "success": 1,
            "assets": [asset(1)],
            "descriptions": [description("Card")],
            "more_items": 1,
            "last_assetid": "1",
        },
        {
            "success": 1,
            "assets": [asset(2)],
            "descriptions": [description("Card")],
            "more_items": 1,
            "last_assetid": "1",
        },
    ]

    with pytest.raises(SteamInventoryPaginationError, match="повторил курсор"):
        collect_inventory_pages(lambda cursor: pages.pop(0))


def test_collect_inventory_pages_deduplicates_identical_page_boundary_assets():
    pages = [
        {
            "success": 1,
            "assets": [asset(1)],
            "descriptions": [description("Card")],
            "more_items": 1,
            "last_assetid": "1",
        },
        {
            "success": 1,
            "assets": [asset(1), asset(2)],
            "descriptions": [description("Card")],
            "more_items": 0,
        },
    ]

    assets, _ = collect_inventory_pages(lambda cursor: pages.pop(0))

    assert [item["assetid"] for item in assets] == ["1", "2"]


def test_collect_inventory_pages_rejects_conflicting_duplicate_asset_ids():
    pages = [
        {
            "success": 1,
            "assets": [asset(1)],
            "descriptions": [description("Card")],
            "more_items": 1,
            "last_assetid": "1",
        },
        {
            "success": 1,
            "assets": [{**asset(1), "classid": "999"}],
            "descriptions": [description("Card")],
            "more_items": 0,
        },
    ]

    with pytest.raises(SteamInventoryPaginationError, match="разные данные для одного assetid"):
        collect_inventory_pages(lambda cursor: pages.pop(0))


def test_collect_inventory_pages_does_not_return_partial_data_at_page_limit():
    with pytest.raises(SteamInventoryPaginationError, match="Превышен лимит страниц"):
        collect_inventory_pages(
            lambda cursor: {
                "success": 1,
                "assets": [asset(1)],
                "descriptions": [description("Card")],
                "more_items": 1,
                "last_assetid": str(1 if cursor is None else int(cursor) + 1),
            },
            max_pages=1,
        )


def test_collect_inventory_pages_rejects_unsuccessful_page():
    with pytest.raises(SteamInventoryPaginationError, match="неуспешную страницу"):
        collect_inventory_pages(lambda cursor: {"success": 0})


def test_collect_inventory_pages_rejects_invalid_asset_ids():
    with pytest.raises(SteamInventoryPaginationError, match="некорректный assetid"):
        collect_inventory_pages(
            lambda cursor: {
                "success": 1,
                "assets": [{"assetid": "not-a-number", "classid": "100", "instanceid": "0"}],
                "descriptions": [],
                "more_items": 0,
            }
        )

def test_collect_inventory_pages_raises_when_a_later_page_fails():
    def fetch_page(cursor):
        if cursor is None:
            return {
                "success": 1,
                "assets": [asset(1)],
                "descriptions": [description("Card")],
                "more_items": 1,
                "last_assetid": "1",
            }
        raise RuntimeError("second page unavailable")

    with pytest.raises(RuntimeError, match="second page unavailable"):
        collect_inventory_pages(fetch_page)


def test_collect_inventory_pages_rejects_assets_without_matching_descriptions():
    with pytest.raises(SteamInventoryPaginationError, match="не вернул описание"):
        collect_inventory_pages(
            lambda cursor: {
                "success": 1,
                "assets": [asset(1)],
                "descriptions": [],
                "more_items": 0,
            }
        )


def test_collect_inventory_pages_rejects_assets_without_class_or_instance_id():
    with pytest.raises(SteamInventoryPaginationError, match="assetid/classid/instanceid"):
        collect_inventory_pages(
            lambda cursor: {
                "success": 1,
                "assets": [{"assetid": "1", "classid": "100"}],
                "descriptions": [description("Card")],
                "more_items": 0,
            }
        )


def test_collect_inventory_pages_rejects_conflicting_duplicate_descriptions():
    pages = [
        {
            "success": 1,
            "assets": [asset(1)],
            "descriptions": [description("Card A")],
            "more_items": 1,
            "last_assetid": "1",
        },
        {
            "success": 1,
            "assets": [asset(2)],
            "descriptions": [description("Card B")],
            "more_items": 0,
        },
    ]

    with pytest.raises(SteamInventoryPaginationError, match="разные описания"):
        collect_inventory_pages(lambda cursor: pages.pop(0))


def test_collect_inventory_pages_accepts_identical_duplicate_descriptions():
    pages = [
        {
            "success": 1,
            "assets": [asset(1)],
            "descriptions": [description("Card A")],
            "more_items": 1,
            "last_assetid": "1",
        },
        {
            "success": 1,
            "assets": [asset(2)],
            "descriptions": [description("Card A")],
            "more_items": 0,
        },
    ]

    assets, descriptions = collect_inventory_pages(lambda cursor: pages.pop(0))

    assert [item["assetid"] for item in assets] == ["1", "2"]
    assert descriptions["100_0"]["market_hash_name"] == "Card A"


def test_parse_retry_after_seconds_clamps_invalid_and_extreme_values():
    assert parse_retry_after_seconds("45") == 45
    assert parse_retry_after_seconds(None) == 120
    assert parse_retry_after_seconds("1") == 30
    assert parse_retry_after_seconds("99999") == 3600


def test_inventory_refresh_does_not_echo_or_log_exception_secrets():
    from services.steam_account_inventory import SteamAccountInventoryReader
    from services.steam_session_registry import SteamSessionRegistry
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "update_inventory_cache"
    )

    steam_id = "76561197960265729"
    cookie = f"{steam_id}%7C%7CSESSION_COOKIE_SECRET"

    def fail_fetch(_steam_id, _cookie, _cursor):
        raise RuntimeError("SESSION_COOKIE_SECRET GOLDEN_KEY_SECRET")

    audit_log = Mock()
    namespace = {
        "_inventory_cooldown_remaining": lambda: 0,
        "get_steam_session": lambda: (cookie, None),
        "SteamSessionRegistry": SteamSessionRegistry,
        "SteamAccountInventoryReader": SteamAccountInventoryReader,
        "_steam_cookie_matches_configured_profile": lambda _steamid64, _cookie: True,
        "сформировать_кэш_инвентаря": lambda *_args: {},
        "random": random,
        "STEAM_ID": steam_id,
        "requests": SimpleNamespace(get=Mock(side_effect=fail_fetch)),
        "SteamInventoryRateLimitError": SteamInventoryRateLimitError,
        "SteamInventoryPaginationError": SteamInventoryPaginationError,
        "parse_retry_after_seconds": parse_retry_after_seconds,
        "_set_inventory_cooldown": Mock(),
        "INVENTORY_COOLDOWN_FILE": "cooldown.json",
        "os": SimpleNamespace(remove=Mock()),
        "logging": audit_log,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    cache, error = namespace["update_inventory_cache"]()

    assert cache is None
    assert "Ошибка чтения страницы Steam-инвентаря" in error
    assert "SESSION_COOKIE_SECRET" not in error
    assert "GOLDEN_KEY_SECRET" not in error
    audit_log.warning.assert_not_called()


def test_inventory_refresh_reports_fail_closed_voucher_state_without_saving_cache():
    import time
    from services.steam_account_inventory import SteamAccountInventoryReader, сформировать_кэш_инвентаря
    from services.steam_session_registry import SteamSessionRegistry

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "update_inventory_cache"
    )
    audit_log = Mock()
    save_snapshot = Mock(side_effect=ValueError("duplicate voucher key"))
    steam_id = "76561197960265729"
    cookie = f"{steam_id}%7C%7CFAKE-COOKIE"
    page = {"success": 1, "assets": [], "descriptions": [], "more_items": 0}
    namespace = {
        "_inventory_cooldown_remaining": lambda: 0,
        "get_steam_session": lambda: (cookie, None),
        "SteamSessionRegistry": SteamSessionRegistry,
        "SteamAccountInventoryReader": SteamAccountInventoryReader,
        "_steam_cookie_matches_configured_profile": lambda _steamid64, _cookie: True,
        "сформировать_кэш_инвентаря": сформировать_кэш_инвентаря,
        "random": random,
        "STEAM_ID": steam_id,
        "requests": SimpleNamespace(get=Mock(return_value=SimpleNamespace(
            status_code=200, headers={}, json=lambda: page, raise_for_status=lambda: None,
        ))),
        "SteamInventoryRateLimitError": SteamInventoryRateLimitError,
        "SteamInventoryPaginationError": SteamInventoryPaginationError,
        "parse_retry_after_seconds": lambda _value: 120,
        "_set_inventory_cooldown": Mock(),
        "_persist_inventory_snapshot": save_snapshot,
        "INVENTORY_COOLDOWN_FILE": "cooldown.json",
        "os": SimpleNamespace(remove=Mock()),
        "time": time,
        "logging": audit_log,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    cache, error = namespace["update_inventory_cache"]()

    assert cache is None
    assert "Кэш не сохранён" in error
    assert "duplicate voucher key" not in error
    save_snapshot.assert_called_once()
    audit_log.warning.assert_called_once_with(
        "Steam inventory snapshot persistence blocked (%s)", "ValueError"
    )


def test_inventory_refresh_uses_validated_account_reader_and_persists_owner_scoped_cache():
    import time
    from services.steam_account_inventory import SteamAccountInventoryReader
    from services.steam_session_registry import SteamSessionRegistry

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "update_inventory_cache"
    )
    steam_id = "76561197960265729"
    cookie = f"{steam_id}%7C%7CFAKE-COOKIE"
    classes = [str(index) for index in range(1, 6)]
    response_page = {
        "success": 1,
        "assets": [
            {"assetid": str(500 + index), "classid": classes[index], "instanceid": "0"}
            for index in range(5)
        ],
        "descriptions": [
            {
                "classid": classes[index],
                "instanceid": "0",
                "market_hash_name": f"Card {index + 1}",
                "tags": [
                    {"internal_name": "item_class_2"},
                    {"internal_name": "cardborder_0"},
                    {"category": "Game", "localized_tag_name": "Fake Game"},
                ],
            }
            for index in range(5)
        ],
        "more_items": 0,
    }
    response = SimpleNamespace(
        status_code=200, headers={}, json=lambda: response_page, raise_for_status=lambda: None,
    )
    get_request = Mock(return_value=response)
    persist = Mock(side_effect=lambda cache: cache)
    from services.steam_account_inventory import сформировать_кэш_инвентаря
    namespace = {
        "_inventory_cooldown_remaining": lambda: 0,
        "get_steam_session": lambda: (cookie, None),
        "SteamSessionRegistry": SteamSessionRegistry,
        "SteamAccountInventoryReader": SteamAccountInventoryReader,
        "_steam_cookie_matches_configured_profile": lambda _steamid64, _cookie: True,
        "сформировать_кэш_инвентаря": сформировать_кэш_инвентаря,
        "STEAM_ID": steam_id,
        "requests": SimpleNamespace(get=get_request),
        "random": random,
        "time": time,
        "SteamInventoryRateLimitError": SteamInventoryRateLimitError,
        "SteamInventoryPaginationError": SteamInventoryPaginationError,
        "parse_retry_after_seconds": parse_retry_after_seconds,
        "_set_inventory_cooldown": Mock(),
        "_persist_inventory_snapshot": persist,
        "INVENTORY_COOLDOWN_FILE": "cooldown.json",
        "os": SimpleNamespace(remove=Mock()),
        "logging": Mock(),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    cache, error = namespace["update_inventory_cache"]()

    assert error is None
    assert cache["steamid64"] == steam_id
    assert cache["total_cards"] == 5
    assert set(cache["games"]["Fake Game"]) == {f"Card {index}" for index in range(1, 6)}
    assert get_request.call_args.args[0] == f"https://steamcommunity.com/inventory/{steam_id}/753/6"
    assert get_request.call_args.kwargs["cookies"]["steamLoginSecure"] == cookie
    persist.assert_called_once_with(cache)


def test_picker_rejects_inventory_cache_owned_by_another_steam_account():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"apply_reserved_assets_to_cache", "count_available_sets", "pick_cards_for_sets"}
    ]
    expected_steam_id = "76561197960265729"
    cache = {
        "steamid64": "76561197960265730",
        "updated_at": 100,
        "total_cards": 5,
        "games": {"Game": {f"Card {index}": [str(index)] for index in range(1, 6)}},
    }
    apply_filter = Mock()
    namespace = {
        "STEAM_ID": expected_steam_id,
        "CACHE_FILE": "cache.json",
        "load_json": lambda *_args, **_kwargs: cache,
        "apply_reserved_assets_to_cache": apply_filter,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)

    selected, bundle, error = namespace["pick_cards_for_sets"](1)

    assert selected is None
    assert bundle is None
    assert "обнови склад перед выдачей" in error
    apply_filter.assert_not_called()


def test_stock_cache_projection_keeps_ledger_level_consumed_asset_ids(tmp_path):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "apply_reserved_assets_to_cache"
    )
    ledger = {"orders": {}, "consumed_asset_ids": ["1001"]}
    namespace = {
        "TRADING_CORE_DB_FILE": tmp_path / "absent.sqlite3",
        "load_funpay_orders": lambda: ledger,
        "load_json": lambda *_args, **_kwargs: {"vouchers": {}},
        "filter_reserved_assets": __import__("funpay_orders").filter_reserved_assets,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    available = namespace["apply_reserved_assets_to_cache"](
        {"games": {"Game": {"Card": ["1001", "1002"]}}, "total_cards": 2},
        vouchers={},
    )

    assert available["games"]["Game"]["Card"] == ["1002"]
    assert available["total_cards"] == 1


def test_new_reservation_picker_honors_legacy_per_order_tombstones(tmp_path):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"apply_reserved_assets_to_cache", "count_available_sets", "pick_cards_for_sets"}
    ]
    cache = {
        "steamid64": "76561197960265729",
        "updated_at": 100,
        "total_cards": 15,
        "games": {"Game": {
            "Card 1": ["1", "11", "21"],
            "Card 2": ["2", "12", "22"],
            "Card 3": ["3", "13", "23"],
            "Card 4": ["4", "14", "24"],
            "Card 5": ["5", "15", "25"],
        }},
    }
    legacy_ledger = {"orders": {
        "completed": {
            "status": "completed",
            "reservation": None,
            "consumed_asset_ids": ["1", "2", "3", "4", "5"],
        },
        "reserved": {
            "status": "delivery_uncertain",
            "reservation": {"asset_ids": ["11", "12", "13", "14", "15"]},
        },
    }}
    namespace = {
        "TRADING_CORE_DB_FILE": tmp_path / "absent.sqlite3",
        "CACHE_FILE": "cache.json",
        "DB_FILE": "db.json",
        "load_json": lambda path, _default=None: cache if path == "cache.json" else {"vouchers": {}},
        "load_json_for_update": lambda path, _default=None: {"vouchers": {}},
        "load_funpay_orders": lambda: legacy_ledger,
        "STEAM_ID": "76561197960265729",
        "filter_reserved_assets": __import__("funpay_orders").filter_reserved_assets,
        "inventory_cache_freshness_error": lambda _cache: None,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)

    selected, _bundle, error = namespace["pick_cards_for_sets"](1)

    assert error is None
    assert selected == ["21", "22", "23", "24", "25"]
    available_cache = namespace["apply_reserved_assets_to_cache"](cache, vouchers={})
    assert namespace["count_available_sets"](available_cache)[0] == 1


def test_new_reservation_picker_fails_closed_when_voucher_state_has_duplicate_keys():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"apply_reserved_assets_to_cache", "count_available_sets", "pick_cards_for_sets"}
    ]
    cache = {
        "steamid64": "76561197960265729",
        "updated_at": 100,
        "total_cards": 5,
        "games": {"Game": {f"Card {index}": [str(index)] for index in range(1, 6)}},
    }
    filter_calls = []
    namespace = {
        "CACHE_FILE": "cache.json",
        "DB_FILE": "db.json",
        "load_json": lambda path, _default=None: cache if path == "cache.json" else {},
        "load_json_for_update": lambda *_args, **_kwargs: (_ for _ in ()).throw(
            ValueError("duplicate voucher key")
        ),
        "load_funpay_orders": lambda: {"orders": {}},
        "STEAM_ID": "76561197960265729",
        "filter_reserved_assets": lambda *args: filter_calls.append(args) or {},
        "inventory_cache_freshness_error": lambda _cache: None,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)

    selected, bundle, error = namespace["pick_cards_for_sets"](1)

    assert selected is None
    assert bundle is None
    assert "PIN-резерв повреждён" in error
    assert filter_calls == []
    assert cache["total_cards"] == 5


def test_new_reservation_picker_excludes_assets_from_strictly_loaded_voucher_state(tmp_path):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"apply_reserved_assets_to_cache", "count_available_sets", "pick_cards_for_sets"}
    ]
    cache = {
        "steamid64": "76561197960265729",
        "updated_at": 100,
        "total_cards": 10,
        "games": {"Game": {
            f"Card {card}": [str(card), str(card + 10)]
            for card in range(1, 6)
        }},
    }
    database = {"vouchers": {
        "PIN": {"delivery_state": "sending", "reserved_asset_ids": [str(card) for card in range(1, 6)]}
    }}
    namespace = {
        "TRADING_CORE_DB_FILE": tmp_path / "absent.sqlite3",
        "CACHE_FILE": "cache.json",
        "DB_FILE": "db.json",
        "load_json": lambda path, _default=None: cache if path == "cache.json" else {},
        "load_json_for_update": lambda path, _default=None: database,
        "load_funpay_orders": lambda: {"orders": {}},
        "STEAM_ID": "76561197960265729",
        "filter_reserved_assets": __import__("funpay_orders").filter_reserved_assets,
        "inventory_cache_freshness_error": lambda _cache: None,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)

    selected, _bundle, error = namespace["pick_cards_for_sets"](1)

    assert error is None
    assert selected == ["11", "12", "13", "14", "15"]


def test_new_reservation_picker_rejects_duplicate_asset_ids_before_selecting():
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"apply_reserved_assets_to_cache", "count_available_sets", "pick_cards_for_sets"}
    ]
    cache = {
        "steamid64": "76561197960265729",
        "updated_at": 100,
        "total_cards": 6,
        "games": {"Game": {
            "Card 1": ["1001", "1006"],
            "Card 2": ["1001"],
            "Card 3": ["1003"],
            "Card 4": ["1004"],
            "Card 5": ["1005"],
        }},
    }
    filter_calls = []
    namespace = {
        "CACHE_FILE": "cache.json",
        "DB_FILE": "db.json",
        "load_json": lambda path, _default=None: cache if path == "cache.json" else {"vouchers": {}},
        "load_json_for_update": lambda path, _default=None: {"vouchers": {}},
        "load_funpay_orders": lambda: {"orders": {}},
        "STEAM_ID": "76561197960265729",
        "filter_reserved_assets": lambda *args: filter_calls.append(args) or {},
        "inventory_cache_freshness_error": lambda _cache: None,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)

    selected, bundle, error = namespace["pick_cards_for_sets"](1)

    assert selected is None
    assert bundle is None
    assert "Кэш склада повреждён" in error
    assert filter_calls == []
    assert cache["games"]["Game"]["Card 1"] == ["1001", "1006"]


@pytest.mark.parametrize(
    "requested_sets,stocked_sets,expected_success",
    ((1, 1, True), (5, 5, True), (5, 4, False)),
)
def test_new_reservation_picker_is_all_or_nothing_for_one_and_five_set_orders(
    requested_sets, stocked_sets, expected_success, tmp_path
):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions = [
        node for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name in {"apply_reserved_assets_to_cache", "count_available_sets", "pick_cards_for_sets"}
    ]
    cache = {
        "steamid64": "76561197960265729",
        "updated_at": 100,
        "total_cards": stocked_sets * 5,
        "games": {"Game": {
            f"Card {card_number}": [str(card_number + set_number * 10) for set_number in range(stocked_sets)]
            for card_number in range(1, 6)
        }},
    }
    original = {"games": {game: {card: list(ids) for card, ids in cards.items()} for game, cards in cache["games"].items()},
                "steamid64": cache["steamid64"], "total_cards": cache["total_cards"], "updated_at": cache["updated_at"]}
    namespace = {
        "TRADING_CORE_DB_FILE": tmp_path / "absent.sqlite3",
        "CACHE_FILE": "cache.json",
        "DB_FILE": "db.json",
        "load_json": lambda path, _default=None: cache if path == "cache.json" else {"vouchers": {}},
        "load_json_for_update": lambda path, _default=None: {"vouchers": {}},
        "load_funpay_orders": lambda: {"orders": {}},
        "STEAM_ID": "76561197960265729",
        "filter_reserved_assets": __import__("funpay_orders").filter_reserved_assets,
        "inventory_cache_freshness_error": lambda _cache: None,
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), "bot.py", "exec"), namespace)

    selected, bundle, error = namespace["pick_cards_for_sets"](requested_sets)

    assert (error is None) is expected_success
    if expected_success:
        assert len(selected) == requested_sets * 5
        assert len(set(selected)) == len(selected)
        assert bundle is not None
    else:
        assert selected is None
        assert bundle is None
        assert "закончились полные сеты" in error
    assert cache == original


@pytest.mark.parametrize("requested_sets", (0, -1, True, 1.5, "1", None))
def test_reservation_picker_rejects_invalid_set_quantities_before_cache_access(requested_sets):
    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    picker = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "pick_cards_for_sets")
    load_cache = Mock(side_effect=AssertionError("cache must not be read for invalid quantity"))
    namespace = {"load_json": load_cache}
    exec(compile(ast.Module(body=[picker], type_ignores=[]), "bot.py", "exec"), namespace)

    selected, bundle, error = namespace["pick_cards_for_sets"](requested_sets)

    assert selected is None
    assert bundle is None
    assert "целым положительным" in error
    load_cache.assert_not_called()


def test_inventory_snapshot_reads_voucher_reservations_after_delivery_lock():
    from runtime.store_operation_gate import StoreOperationGate
    import copy
    import contextlib

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_persist_inventory_snapshot"
    )
    database = {"admin_id": 42, "vouchers": {}}
    persisted = {}

    class DeliveryLock:
        def __enter__(self):
            database["vouchers"]["v1"] = {
                "delivery_state": "sending",
                "reserved_asset_ids": ["1001"],
            }
            return self

        def __exit__(self, *_args):
            return False

    namespace = {
        "_store_operation_gate": StoreOperationGate(),
        "funpay_orders_lock": contextlib.nullcontext(),
        "delivery_lock": DeliveryLock(),
        "load_funpay_orders": lambda: {"orders": {}, "consumed_asset_ids": []},
        "load_json": lambda *_args, **_kwargs: copy.deepcopy(database),
        "load_json_for_update": lambda *_args, **_kwargs: copy.deepcopy(database),
        "DB_FILE": "db.json",
        "CACHE_FILE": "cache.json",
        "apply_reserved_assets_to_cache": __import__("funpay_orders").filter_reserved_assets,
        "save_json": lambda _path, cache: persisted.update(copy.deepcopy(cache)),
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)
    cache = {
        "steamid64": "76561197960265729",
        "games": {"Game": {"Card": ["1001", "1002"]}},
        "total_cards": 2,
    }

    result = namespace["_persist_inventory_snapshot"](cache)

    assert result["games"]["Game"]["Card"] == ["1002"]
    assert persisted["games"]["Game"]["Card"] == ["1002"]
    assert result["steamid64"] == cache["steamid64"]
    assert persisted["steamid64"] == cache["steamid64"]


def test_inventory_snapshot_is_not_persisted_when_voucher_state_is_ambiguous():
    import contextlib
    from runtime.store_operation_gate import StoreOperationGate

    source = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    function = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef) and node.name == "_persist_inventory_snapshot"
    )
    save = Mock()
    namespace = {
        "_store_operation_gate": StoreOperationGate(),
        "funpay_orders_lock": contextlib.nullcontext(),
        "delivery_lock": contextlib.nullcontext(),
        "load_funpay_orders": lambda: {"orders": {}},
        "STEAM_ID": "76561197960265729",
        "load_json_for_update": lambda *_args, **_kwargs: (_ for _ in ()).throw(
            ValueError("duplicate voucher key")
        ),
        "DB_FILE": "db.json",
        "CACHE_FILE": "cache.json",
        "apply_reserved_assets_to_cache": Mock(),
        "save_json": save,
    }
    exec(compile(ast.Module(body=[function], type_ignores=[]), "bot.py", "exec"), namespace)

    with pytest.raises(ValueError, match="duplicate voucher key"):
        namespace["_persist_inventory_snapshot"](
            {"games": {"Game": {"Card": ["1001"]}}, "total_cards": 1}
        )

    namespace["apply_reserved_assets_to_cache"].assert_not_called()
    save.assert_not_called()
