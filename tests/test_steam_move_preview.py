"""Предпросмотр перемещения без подключения к Steam, ASF и торговым площадкам."""
from dataclasses import replace
import json

import pytest

from services import steam_move_preview
from services.sqlite_trading_read_model import ОшибкаЧтенияСводкиСклада
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_account_inventory import SteamAccountInventorySnapshot, SteamInventoryCard
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_move_preview import preview_steam_move
from services.steam_set_product_rules import SteamSetProductRules
from services.trading_core import Заказ, СостояниеВыдачи, СостояниеЗаказа


OWNER = "76561198000000001"
OTHER = "76561198000000002"
PRODUCT = "game"
RULES = SteamSetProductRules(
    {"version": 1, "products": {PRODUCT: [["101", "0"], ["202", "0"]]}}, [PRODUCT],
)


def card(asset, tradable=True, *, owner=OWNER, class_id="101"):
    return SteamInventoryCard(
        сформировать_идентификатор_единицы(owner, asset), str(asset), "Игра", "Карта", class_id, "0",
        tradable=tradable,
    )


def sources(tmp_path, cards=(), *, orders=None, vouchers=None):
    database = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(database)
    if cards:
        store.добавить_единицы(PRODUCT, tuple(item.unit_id for item in cards))
    ledger = tmp_path / "orders.json"
    codes = tmp_path / "vouchers.json"
    ledger.write_text(json.dumps({"orders": orders or {}}), encoding="utf-8")
    codes.write_text(json.dumps({"vouchers": vouchers or {}}), encoding="utf-8")
    return database, ledger, codes


def preview(cards, paths, *, owner=OWNER):
    return preview_steam_move(SteamAccountInventorySnapshot(owner, tuple(cards)), RULES, *paths, now=1234)


def test_preview_is_read_only_exhaustive_and_uses_core_hold_before_other_reasons(tmp_path):
    cards = (
        card(1), card(2, False), card(3, None), card(4, False), card(5, None),
        card(6, None), card(7), card(8), card(9, class_id="404"), card(10, False),
    )
    paths = sources(tmp_path, cards[:8], orders={
        "old": {"status": "sending", "reservation": {"steamid64": OWNER, "asset_ids": ["4", "7"]}},
    }, vouchers={
        "private-code": {"delivery_state": "uncertain", "steamid64": OWNER, "reserved_asset_ids": ["5", "8"]},
    })
    store = SQLiteТорговоеХранилище(paths[0])
    for asset, outcome in ((4, None), (5, СостояниеВыдачи.НЕИЗВЕСТНО), (6, СостояниеВыдачи.ВЫПОЛНЕНА)):
        order = Заказ("Тест", str(asset), PRODUCT, 1, СостояниеЗаказа.ОПЛАЧЕН, f"event-{asset}")
        hold = store.зарезервировать_точные_единицы(order, f"hold-{asset}", (card(asset).unit_id,))
        if outcome:
            attempt, _ = store.начать_выдачу(order, hold.идентификатор, f"issue-{asset}")
            store.зафиксировать_результат_выдачи(replace(attempt, состояние=outcome))
    before = [path.read_bytes() for path in paths]
    result = preview(cards, paths)
    assert result == {
        "всего": 10, "кандидаты": 1, "резерв": 1, "проверка": 1,
        "ограничение": 1, "нет_метки": 1, "не_учтены": 2, "исключены": 3,
    }
    assert all(type(count) is int for count in result.values())
    assert [path.read_bytes() for path in paths] == before


def test_sold_card_in_ledger_and_archive_blocks_only_exact_owner(tmp_path):
    paths = sources(tmp_path, [card(1), card(2), card(1, owner=OTHER)])
    paths[1].write_text(json.dumps({
        "orders": {"sold": {"status": "completed", "consumed_steamid64": OWNER, "consumed_asset_ids": ["1"]}},
        "consumed_asset_ids": ["1"], "consumed_asset_ids_by_steamid": {OWNER: ["1"]},
    }), encoding="utf-8")
    result = preview([card(1), card(2)], paths)
    assert result["исключены"] == result["кандидаты"] == 1
    assert preview([card(1, owner=OTHER)], paths, owner=OTHER)["кандидаты"] == 1
    assert preview([card(2, owner=OTHER)], paths, owner=OTHER)["не_учтены"] == 1


def test_empty_or_unmapped_snapshots_never_become_candidates(tmp_path):
    paths = sources(tmp_path, [card(1)])
    assert not any(preview([], paths).values())
    result = preview([card(1, class_id="999")], paths)
    assert result["кандидаты"] == 0 and result["всего"] == result["не_учтены"] == 1
    paths[0].write_bytes(b"broken")
    with pytest.raises(ОшибкаЧтенияСводкиСклада):
        preview([], paths)


def test_repeated_sold_asset_across_two_orders_is_not_a_valid_archive(tmp_path):
    record = {"status": "completed", "consumed_steamid64": OWNER, "consumed_asset_ids": ["1"]}
    paths = sources(tmp_path, [card(1), card(2)], orders={"a": record, "b": record})
    with pytest.raises(ValueError):
        preview([card(1), card(2)], paths)


@pytest.mark.parametrize("index,payload", [
    (0, None), (1, None), (2, None),
    (0, "broken"), (1, '{"orders": {}, "orders": {}}'), (2, "{}"),
    (1, '{"orders": {"bad": {"status": "unexpected"}}}'),
    (1, '{"orders": {}, "consumed_asset_ids": ["1"]}'),
    (2, '{"vouchers": {"bad": {"used": true}}}'),
    (2, json.dumps({"vouchers": {"bad": {"steamid64": OWNER, "reserved_asset_ids": ["01"]}}})),
])
def test_missing_or_unconfirmed_sources_do_not_produce_a_report(tmp_path, index, payload):
    paths = list(sources(tmp_path, [card(1)]))
    if payload is None:
        paths[index] = tmp_path / "missing"
    else:
        paths[index].write_text(payload, encoding="utf-8")
    with pytest.raises((ValueError, ОшибкаЧтенияСводкиСклада)):
        preview([card(1)], paths)
    assert not (tmp_path / "missing").exists()


def test_preview_discards_changed_ledger_and_rejects_malformed_cards(tmp_path, monkeypatch):
    paths = sources(tmp_path, [card(1)])
    for invalid in (
        [card(1, owner=OTHER)], [card(1), card(1)], [card(1, 1)], [replace(card(1), asset_id="01")],
    ):
        with pytest.raises(ValueError):
            preview(invalid, paths)
    original = steam_move_preview.прочитать_состояния_единиц

    def changed(*args, **kwargs):
        state = original(*args, **kwargs)
        paths[1].write_text('{"orders": {"new": {"status": "sending"}}}', encoding="utf-8")
        return state

    monkeypatch.setattr(steam_move_preview, "прочитать_состояния_единиц", changed)
    with pytest.raises(ValueError):
        preview([card(1)], paths)
