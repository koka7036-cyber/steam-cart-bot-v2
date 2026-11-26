"""Regression tests for safe Steam inventory pagination."""
import pytest

from steam_inventory import (
    SteamInventoryPaginationError,
    collect_inventory_pages,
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


def _badge_page(names):
    return '<div class="badge_card_set_cards">' + ''.join(
        '<div class="badge_card_set_card owned"><div class="badge_card_set_text badge_card_set_title ellipsis">'
        '<div class="badge_card_set_text_qty">(37)</div>' + name + '</div></div>'
        for name in names) + '</div>'


def test_badge_catalog_reads_names_without_quantities():
    from steam_inventory import parse_badge_card_names
    names = ["Alpha", "B &amp; C", "Delta", "Echo", "Foxtrot"]
    assert parse_badge_card_names(_badge_page(names)) == ("Alpha", "B & C", "Delta", "Echo", "Foxtrot")


@pytest.mark.parametrize("page", [
    "<html>Sign in</html>", "", _badge_page(["A"] * 5),
    _badge_page(["A", "B", "C", "D"]),
    _badge_page(["A", "B", "C", "D", "E"])[:-6],
    _badge_page(["A", "B", "C", "D", ""]),
])
def test_badge_catalog_rejects_unproven_completeness(page):
    from steam_inventory import parse_badge_card_names, SteamCardCatalogError
    with pytest.raises(SteamCardCatalogError):
        parse_badge_card_names(page)


def test_catalog_adds_missing_type_and_rejects_unknown_game():
    from steam_inventory import complete_inventory_catalog, game_catalog_verified
    games = {"Game": {"730-" + n: [str(i)] for i, n in enumerate("ABCDE")},
             "Unknown": {"bad-name": ["9"]}}
    complete, catalog = complete_inventory_catalog(games, lambda app: _badge_page(list("ABCDEF")))
    assert complete["Game"]["730-F"] == []
    assert "730-F" not in games["Game"]
    cache = {"card_catalog_version": 1, "card_catalog": catalog}
    assert game_catalog_verified(cache, "Game", complete["Game"])
    assert not game_catalog_verified(cache, "Game", games["Game"])
    assert not game_catalog_verified(cache, "Unknown", complete["Unknown"])
    assert not game_catalog_verified({}, "Game", complete["Game"])


def test_unavailable_catalog_does_not_claim_verified_sets():
    from steam_inventory import complete_inventory_catalog, SteamCardCatalogError
    games = {"Game": {"730-" + n: [str(i)] for i, n in enumerate("ABCDE")}}
    def unavailable(app):
        raise SteamCardCatalogError("offline")
    complete, catalog = complete_inventory_catalog(games, unavailable)
    assert complete == games and catalog == {}
