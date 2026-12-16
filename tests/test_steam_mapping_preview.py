import json

import pytest

from services.steam_mapping_preview import прочитать_состояние_карты_steam

OWNER = "76561198000000001"
OTHER = "76561198000000002"


def _write(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def _snapshot():
    return {"steamid64": OWNER, "updated_at": 100, "total_cards": 2,
            "games": {"Game": {"Card": ["1", "2"]}}}


def test_summary_counts_only_owner_scoped_explicit_bindings(tmp_path):
    cache, mapping = tmp_path / "cache.json", tmp_path / "map.json"
    _write(cache, _snapshot())
    _write(mapping, {"version": 1, "unit_to_product": {
        f"steam-card:v1:{OWNER}:1": "set", f"steam-card:v1:{OTHER}:2": "set",
    }})
    assert прочитать_состояние_карты_steam(cache, mapping, ["set"]) == {
        "состояние": "готово", "карточек": 2, "привязано": 1,
        "без_привязки": 1, "вне_снимка": 1,
    }


def test_missing_files_are_distinguished(tmp_path):
    cache, mapping = tmp_path / "cache.json", tmp_path / "map.json"
    assert прочитать_состояние_карты_steam(cache, mapping, ["set"])["состояние"] == "нет_снимка"
    _write(cache, _snapshot())
    result = прочитать_состояние_карты_steam(cache, mapping, ["set"])
    assert result["состояние"] == "нет_карты" and result["без_привязки"] == 2


@pytest.mark.parametrize("change", [
    {"steamid64": "bad"}, {"games": {"game": {"card": ["1", "1"]}}},
    {"games": {"game": {"card": [1, "2"]}}}, {"total_cards": 9},
    {"updated_at": float("inf")}, {"games": []},
])
def test_invalid_cache_fails_closed(tmp_path, change):
    cache, mapping = tmp_path / "cache.json", tmp_path / "map.json"
    _write(cache, {**_snapshot(), **change})
    result = прочитать_состояние_карты_steam(cache, mapping, ["set"])
    assert result["состояние"] == "не_подтверждено" and result["карточек"] is None


def test_invalid_catalog_binding_fails_closed(tmp_path):
    cache, mapping = tmp_path / "cache.json", tmp_path / "map.json"
    _write(cache, _snapshot())
    _write(mapping, {"version": 1, "unit_to_product": {f"steam-card:v1:{OWNER}:1": "unknown"}})
    assert прочитать_состояние_карты_steam(cache, mapping, ["set"])["состояние"] == "не_подтверждено"
