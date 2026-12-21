from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from services.steam_asf_inventory_adapter import (
    parse_asf_inventory_response,
    snapshot_from_asf_inventory_page,
    validate_asf_reconciliation_page,
)
from services.steam_account_inventory import SteamAccountInventoryReader
from services.steam_session_registry import SteamSessionRegistry
from steam_inventory import SteamInventoryPaginationError, collect_inventory_pages


_FIXTURE = Path(__file__).parent / "fixtures" / "asf_inventory_response_v7_0_1_0.json"


def _response() -> dict:
    return json.loads(_FIXTURE.read_text(encoding="utf-8"))


def test_parse_asf_inventory_contract_projects_to_existing_steam_page():
    page = parse_asf_inventory_response(_response(), "demo_asf_bot")

    assets, descriptions = collect_inventory_pages(lambda cursor: page)

    assert page["success"] is True
    assert page["more_items"] is False
    assert assets == [{
        "appid": "753",
        "contextid": "6",
        "assetid": "10000000001",
        "classid": "20000000001",
        "instanceid": "0",
    }]
    assert descriptions["20000000001_0"]["market_hash_name"] == "Test Game Trading Card"
    assert descriptions["20000000001_0"]["tags"][2]["localized_tag_name"] == "Test Game"


def test_parse_asf_inventory_accepts_confirmed_empty_arrays():
    response = _response()
    bot = response["Result"]["demo_asf_bot"]
    bot["Assets"] = []
    bot["Descriptions"] = []

    page = parse_asf_inventory_response(response, "demo_asf_bot")

    assert collect_inventory_pages(lambda cursor: page) == ([], {})


@pytest.mark.parametrize("mutation", [
    lambda body: body.update(Success=False),
    lambda body: body.update(Success="true"),
    lambda body: body.update(Result=None),
])
def test_parse_asf_inventory_rejects_unsuccessful_or_incomplete_envelope(mutation):
    response = _response()
    mutation(response)

    with pytest.raises(SteamInventoryPaginationError):
        parse_asf_inventory_response(response, "demo_asf_bot")


@pytest.mark.parametrize("bot_results", [
    {},
    {"another_bot": {"Assets": [], "Descriptions": []}},
    {
        "demo_asf_bot": {"Assets": [], "Descriptions": []},
        "another_bot": {"Assets": [], "Descriptions": []},
    },
])
def test_parse_asf_inventory_requires_exactly_selected_bot(bot_results):
    response = _response()
    response["Result"] = bot_results

    with pytest.raises(SteamInventoryPaginationError):
        parse_asf_inventory_response(response, "demo_asf_bot")


def test_parse_asf_inventory_does_not_treat_null_arrays_as_empty():
    response = _response()
    response["Result"]["demo_asf_bot"]["Assets"] = None

    with pytest.raises(SteamInventoryPaginationError):
        parse_asf_inventory_response(response, "demo_asf_bot")


@pytest.mark.parametrize(("field", "value"), [
    ("appid", 440),
    ("contextid", "2"),
    ("assetid", "１２３"),
    ("classid", None),
])
def test_parse_asf_inventory_rejects_wrong_game_context_and_asset_ids(field, value):
    response = _response()
    response["Result"]["demo_asf_bot"]["Assets"][0][field] = value

    with pytest.raises(SteamInventoryPaginationError):
        parse_asf_inventory_response(response, "demo_asf_bot")


def test_parse_asf_inventory_rejects_untrusted_bot_name_and_hides_remote_message():
    response = _response()
    response["Message"] = "private payload marker"

    with pytest.raises(SteamInventoryPaginationError) as error:
        parse_asf_inventory_response(response, "demo_asf_bot/../private")

    assert "private payload marker" not in str(error.value)
    assert "demo_asf_bot/../private" not in str(error.value)


def test_parse_asf_inventory_does_not_mutate_input():
    response = _response()
    before = copy.deepcopy(response)

    parse_asf_inventory_response(response, "demo_asf_bot")

    assert response == before


def test_asf_page_fixture_is_consumable_by_existing_account_reader():
    steam_id = "76561197960265729"
    cookie = f"{steam_id}%7C%7Csynthetic-only"
    registry = SteamSessionRegistry(lambda _steam_id, _cookie: True)
    registry.register(steam_id, cookie)
    page = parse_asf_inventory_response(_response(), "demo_asf_bot")
    reader = SteamAccountInventoryReader(registry, lambda *_args: page)

    snapshot = reader.получить(steam_id)

    assert snapshot.steamid64 == steam_id
    assert len(snapshot.cards) == 1
    assert snapshot.cards[0].unit_id == f"steam-card:v1:{steam_id}:10000000001"
    assert snapshot.cards[0].game_name == "Test Game"
    assert cookie not in repr(snapshot)


def test_asf_page_becomes_full_owner_scoped_route_snapshot_after_identity_gate():
    steam_id = "76561197960265729"
    page = parse_asf_inventory_response(_response(), "demo_asf_bot")

    snapshot = snapshot_from_asf_inventory_page(page, steam_id)

    assert snapshot.steamid64 == steam_id
    assert len(snapshot.cards) == 1
    assert snapshot.cards[0].unit_id == f"steam-card:v1:{steam_id}:10000000001"
    assert (snapshot.cards[0].class_id, snapshot.cards[0].instance_id) == ("20000000001", "0")


def test_asf_route_snapshot_rejects_noncanonical_asset_id():
    steam_id = "76561197960265729"
    page = parse_asf_inventory_response(_response(), "demo_asf_bot")
    page["assets"][0]["assetid"] = "010000000001"

    with pytest.raises(SteamInventoryPaginationError):
        snapshot_from_asf_inventory_page(page, steam_id)


@pytest.mark.parametrize("markers", [
    {"more_items": 1, "last_assetid": "10000000001"},
    {"MoreItems": True},
    {"total_inventory_count": 2},
])
def test_asf_partial_inventory_cannot_be_normalized_as_complete(markers):
    response = _response()
    response["Result"]["demo_asf_bot"].update(markers)
    with pytest.raises(SteamInventoryPaginationError):
        parse_asf_inventory_response(response, "demo_asf_bot")


def test_reconciliation_accepts_explicitly_empty_or_mixed_inventory():
    page = parse_asf_inventory_response(_response(), "demo_asf_bot")
    for i, tags in enumerate((["item_class_2", "cardborder_1"], ["item_class_3"]), start=2):
        page["assets"].append(dict(page["assets"][0], assetid=str(i), classid=str(i)))
        page["descriptions"].append({
            "classid": str(i), "instanceid": "0",
            "tags": [{"internal_name": name} for name in tags],
        })
    original = copy.deepcopy(page)
    validate_asf_reconciliation_page(page)
    assert page == original
    snapshot = snapshot_from_asf_inventory_page(page, "76561197960265729")
    assert [card.asset_id for card in snapshot.cards] == ["10000000001"]
    validate_asf_reconciliation_page(dict(page, assets=[], descriptions=[]))


@pytest.mark.parametrize("mutation", [
    lambda p: p.update(success="true"),
    lambda p: p.pop("more_items"),
    lambda p: p.update(more_items=True),
    lambda p: p.update(last_assetid="10000000001"),
    lambda p: p.pop("assets"),
    lambda p: p.update(assets=[]),
    lambda p: p.update(descriptions=[]),
    lambda p: p["assets"].append(p["assets"][0].copy()),
    lambda p: p["assets"][0].update(contextid="5"),
    lambda p: p["assets"][0].update(assetid="0001"),
    lambda p: p["descriptions"][0].pop("tags"),
    lambda p: p["descriptions"][0]["tags"].pop(0),
    lambda p: p["descriptions"][0]["tags"].pop(1),
    lambda p: p["descriptions"][0]["tags"].append({"internal_name": "cardborder_1"}),
    lambda p: p["descriptions"][0]["tags"].append({"internal_name": "item_class_3"}),
])
def test_reconciliation_refuses_partial_ambiguous_or_duplicate_inventory(mutation):
    page = parse_asf_inventory_response(_response(), "demo_asf_bot")
    mutation(page)
    with pytest.raises(SteamInventoryPaginationError):
        validate_asf_reconciliation_page(page)
