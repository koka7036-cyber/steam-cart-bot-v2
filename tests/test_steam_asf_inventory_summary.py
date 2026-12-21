from __future__ import annotations

import copy
import json
from pathlib import Path

import services.steam_asf_inventory_adapter as adapter
from services.steam_set_product_rules import SteamSetProductRules


FIXTURE = Path(__file__).parent / "fixtures" / "asf_inventory_response_v7_0_1_0.json"


def test_asf_inventory_summary_keeps_config_binding_unverified_and_drops_asset_ids():
    assert callable(getattr(adapter, "summarize_asf_inventory", None))
    response = json.loads(FIXTURE.read_text(encoding="utf-8"))
    page = adapter.parse_asf_inventory_response(response, "demo_asf_bot")
    before = copy.deepcopy(page)

    summary = adapter.summarize_asf_inventory(
        page,
        profile_name="demo-primary",
        display_name="ДЕМО: Основной профиль",
        configured_steam_id="76561197960265729",
        bot_name="demo_asf_bot",
    )

    assert summary["связь_steamid64"] == "не подтверждена"
    assert summary["профиль_asf"] == "demo_asf_bot"
    assert summary["количество_карточек"] == 1
    assert summary["карточки"] == [{
        "игра": "Test Game",
        "карточка": "Test Game Trading Card",
        "количество": 1,
    }]
    assert "asset_id" not in repr(summary).lower()
    assert "unit_id" not in repr(summary).lower()
    assert page == before


def test_same_name_keeps_explicit_exchange_flags_separate_from_missing_or_invalid():
    response = json.loads(FIXTURE.read_text(encoding="utf-8"))
    inventory = response["Result"]["demo_asf_bot"]
    asset = inventory["Assets"].pop()
    description = inventory["Descriptions"].pop()
    for i, flag in enumerate([True, False, None, "true", 1, 0, "0", True, False, None]):
        key = str(500 + i)
        inventory["Assets"].append(dict(asset, classid=key, assetid=str(80000 + i)))
        details = dict(description, classid=key, marketable=True)
        if i != 2:
            details["tradable"] = flag
        inventory["Descriptions"].append(details)
    page = adapter.parse_asf_inventory_response(response, "demo_asf_bot")
    summary = adapter.summarize_asf_inventory(
        page, profile_name="first", display_name="Основной", configured_steam_id="76561197960265729",
        bot_name="demo_asf_bot",
    )
    assert summary["количество_карточек"] == 10
    assert summary["метки_обмена"] == {"обмениваемые": 2, "необмениваемые": 2, "нет_данных": 6}
    assert {row.get("обменивается"): row["количество"] for row in summary["карточки"]} == {
        True: 2, False: 2, None: 6,
    }
    assert "80000" not in repr(summary) and "marketable" not in repr(summary)
    assert summary["доступность_наборов"] == "не подтверждена"


def test_exchange_summary_counts_all_cards_before_row_limit():
    response = json.loads(FIXTURE.read_text(encoding="utf-8"))
    inventory = response["Result"]["demo_asf_bot"]
    asset = inventory["Assets"].pop()
    description = inventory["Descriptions"].pop()
    for i in range(501):
        key = str(500 + i)
        inventory["Assets"].append(dict(asset, classid=key, assetid=str(80000 + i)))
        inventory["Descriptions"].append(dict(description, classid=key, market_hash_name=f"Card {i:03}",
                                               tradable=i < 500))
    summary = adapter.summarize_asf_inventory(
        adapter.parse_asf_inventory_response(response, "demo_asf_bot"),
        profile_name="first", display_name="Основной", configured_steam_id="76561197960265729",
        bot_name="demo_asf_bot",
    )
    assert summary["список_обрезан"] and len(summary["карточки"]) == 500
    assert summary["метки_обмена"] == {"обмениваемые": 500, "необмениваемые": 1, "нет_данных": 0}
    assert all(row["обменивается"] is True for row in summary["карточки"])


def test_asf_sets_use_exact_classes_and_exclude_foil_and_incomplete_sets():
    assets = [{"assetid": str(i + 100), "classid": str(i + 10), "instanceid": "0"}
              for i in range(7)]
    descriptions = [{
        "classid": str(i + 10), "instanceid": "0", "name": f"Card {i}",
        "tags": [{"internal_name": "item_class_2"},
                 {"internal_name": "cardborder_1" if i == 6 else "cardborder_0"}],
    } for i in range(7)]
    page = {"success": True, "assets": assets, "descriptions": descriptions}
    rules = SteamSetProductRules({"version": 1, "products": {
        "five": [[str(i), "0"] for i in range(10, 15)],
        "one": [["15", "0"]],
        "foil": [["16", "0"]],
    }}, ["five", "one", "foil"])
    result = adapter.summarize_asf_inventory(
        page, profile_name="demo", display_name="Демо", configured_steam_id="76561197960265729",
        bot_name="demo", set_rules=rules, product_names={"five": "Пять", "one": "Один", "foil": "Фольга"},
    )
    assert result["наборы_по_правилам"] == {"строки": [
        {"название": "Один", "наборов": 1}, {"название": "Пять", "наборов": 1},
        {"название": "Фольга", "наборов": 0},
    ], "обрезано": False}
    assert result["полные_наборы"] is None
    assert result["доступность_наборов"] == "не подтверждена"
    assert result["связь_steamid64"] == "не подтверждена"
