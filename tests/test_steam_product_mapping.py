import json

import pytest

from services.steam_product_mapping import загрузить_карту_товаров_steam


ACCOUNT = "76561198000000001"
UNIT_ID = f"steam-card:v1:{ACCOUNT}:12345"


def test_loads_only_explicit_unit_to_existing_catalog_product_mapping(tmp_path):
    path = tmp_path / "steam-product-map.json"
    path.write_text(
        json.dumps({"version": 1, "unit_to_product": {UNIT_ID: "steam-set"}}),
        encoding="utf-8",
    )

    result = загрузить_карту_товаров_steam(path, {"steam-set", "another-product"})

    assert dict(result) == {UNIT_ID: "steam-set"}
    with pytest.raises(TypeError):
        result[UNIT_ID] = "another-product"


def test_missing_map_is_empty_and_never_guesses_from_inventory_names(tmp_path):
    result = загрузить_карту_товаров_steam(
        tmp_path / "missing.json", {"steam-set"},
    )

    assert dict(result) == {}


def test_rejects_mapping_to_unknown_catalog_product(tmp_path):
    path = tmp_path / "steam-product-map.json"
    path.write_text(
        json.dumps({"version": 1, "unit_to_product": {UNIT_ID: "unknown"}}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="не найден в локальном каталоге"):
        загрузить_карту_товаров_steam(path, {"steam-set"})


def test_rejects_non_integer_mapping_version(tmp_path):
    path = tmp_path / "steam-product-map.json"
    path.write_text(
        json.dumps({"version": 1.0, "unit_to_product": {UNIT_ID: "steam-set"}}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Версия карты Steam не поддерживается"):
        загрузить_карту_товаров_steam(path, {"steam-set"})


def test_rejects_noncanonical_or_foreign_unit_ids(tmp_path):
    path = tmp_path / "steam-product-map.json"
    path.write_text(
        json.dumps({"version": 1, "unit_to_product": {"asset-12345": "steam-set"}}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="Steam unit ID"):
        загрузить_карту_товаров_steam(path, {"steam-set"})


def test_rejects_duplicate_json_keys_instead_of_using_last_mapping(tmp_path):
    path = tmp_path / "steam-product-map.json"
    path.write_text(
        '{"version":1,"unit_to_product":{"%s":"steam-set","%s":"other"}}'
        % (UNIT_ID, UNIT_ID),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="повторяющийся ключ"):
        загрузить_карту_товаров_steam(path, {"steam-set", "other"})


def test_rejects_oversized_mapping_file(tmp_path):
    path = tmp_path / "steam-product-map.json"
    path.write_text(" " * (1024 * 1024 + 1), encoding="utf-8")

    with pytest.raises(ValueError, match="слишком велик"):
        загрузить_карту_товаров_steam(path, {"steam-set"})
