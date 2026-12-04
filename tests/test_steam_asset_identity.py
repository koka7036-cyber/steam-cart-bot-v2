"""Проверки составной идентичности Steam inventory unit без Steam API."""
from __future__ import annotations

import importlib
import importlib.util

import pytest


def _api():
    spec = importlib.util.find_spec("services.steam_asset_identity")
    assert spec is not None, "Модуль идентичности Steam asset должен существовать"
    module = importlib.import_module("services.steam_asset_identity")
    return module.сформировать_идентификатор_единицы, module.разобрать_идентификатор_единицы


def test_same_asset_id_in_different_accounts_has_different_unit_identity():
    build, _ = _api()

    first = build("76561198000000001", "12345")
    second = build("76561198000000002", "12345")

    assert first != second


def test_unit_identity_round_trips_account_and_canonical_asset_id():
    build, parse = _api()

    unit_id = build("76561198000000001", "00012345")
    result = parse(unit_id)

    assert result.steamid64 == "76561198000000001"
    assert result.asset_id == "12345"
    assert unit_id == "steam-card:v1:76561198000000001:12345"


def test_reference_value_object_rejects_invalid_direct_construction():
    spec = importlib.util.find_spec("services.steam_asset_identity")
    assert spec is not None, "Модуль идентичности Steam asset должен существовать"
    reference_type = importlib.import_module("services.steam_asset_identity").SteamAssetReference

    with pytest.raises(ValueError):
        reference_type("not-a-steamid", "1")


@pytest.mark.parametrize(
    ("steamid64", "asset_id"),
    [
        ("", "1"),
        ("7656119800000000", "1"),
        ("7656119800000000x", "1"),
        ("７６５６１１９８０００００００１", "1"),
        ("76561198000000001", ""),
        ("76561198000000001", "٠١٢٣"),
        ("76561198000000001", "0"),
        ("76561198000000001", "9" * 33),
        ("76561198000000001", True),
    ],
)
def test_invalid_account_or_asset_id_is_rejected(steamid64, asset_id):
    build, _ = _api()

    with pytest.raises(ValueError):
        build(steamid64, asset_id)


@pytest.mark.parametrize(
    "unit_id",
    [
        "",
        "steam-card:v2:76561198000000001:1",
        "steam-card:v1:7656119800000000x:1",
        "steam-card:v1:76561198000000001:0001",
        "steam-card:v1:76561198000000001:1:extra",
        "steam-card:v1:76561198000000001:٠١",
    ],
)
def test_parser_rejects_malformed_or_noncanonical_unit_id(unit_id):
    _, parse = _api()

    with pytest.raises(ValueError):
        parse(unit_id)
