"""Предпросмотр импорта вымышленных аккаунтов без вызовов Steam и ASF."""
from copy import deepcopy
import json
import os

import pytest

from services.steam_profile_import import (
    МАКСИМУМ_БАЙТ, ПРИЧИНЫ, ОшибкаИмпорта, ОшибкаПрофилей,
    предпросмотр_импорта_steam, прочитать_профили_для_импорта,
)


def account(number):
    return {"steam_id": str(76561198000000000 + number), "asf_bot": f"Farm{number}"}


def packet(rows, **fields):
    return json.dumps({"accounts": rows, **fields}).encode()


def test_preserves_order_and_active_profile_and_discloses_only_reasons():
    existing = {"accounts": {"Личный": account(1), "Второй": account(2)}, "active": "Личный"}
    original = deepcopy(existing)
    incoming = packet({
        "Личный": {**account(1), "display_name": "Личный"},
        "Новый": account(3),
        "ВТОРОЙ": {**account(1), "asf_bot": "farm2"},
    }, active="Новый")
    result = предпросмотр_импорта_steam(incoming, existing)
    assert existing == original
    assert result[1] == ()
    assert result[0] == ("SteamID повторяется в файле",)
    assert result[2] == ("SteamID повторяется в файле", "Имя профиля занято", "SteamID уже используется", "Бот ASF уже привязан")
    assert all(reason in ПРИЧИНЫ for row in result for reason in row)
    assert предпросмотр_импорта_steam(packet({"Личный": account(1)}), existing) == (("Уже есть",),)
    renamed = packet({"Личный": {**account(1), "display_name": "Новое имя"}})
    assert предпросмотр_импорта_steam(renamed, existing)[0] != ("Уже есть",)


def test_all_duplicate_rows_marked_after_normalization():
    incoming = packet({"Ｆｉｒｓｔ": account(1), "first": {**account(1), "asf_bot": "ＦARM1"}})
    reasons = ("Имя повторяется в файле", "SteamID повторяется в файле", "Бот ASF повторяется в файле")
    assert предпросмотр_импорта_steam(incoming, None) == (reasons, reasons)


def test_invalid_fields_are_visible_on_their_own_row():
    incoming = packet({
        "": {"asf_bot": "", "display_name": " "}, "a": account(2),
        "b": {**account(3), "steam_id": "76561197960265728", "asf_bot": "не бот"},
        "c": {**account(4), "steam_id": "７６５６１１９８００００００００４"},
    })
    invalid, valid, bad, unicode_digits = предпросмотр_импорта_steam(incoming, None)
    assert len(invalid) == 4 and valid == ()
    assert bad == ("Неверный SteamID", "Неверное имя бота ASF")
    assert unicode_digits == ("Неверный SteamID",)


def test_demo_identifiers_do_not_pass_live_validation():
    rows = {"demo": {"steam_id": "DEMO-STEAM-001", "asf_bot": "Example"}}
    assert предпросмотр_импорта_steam(packet(rows), None) == (("Неверный SteamID",),)
    assert предпросмотр_импорта_steam(packet(rows), {"accounts": rows}, демо=True) == (("Уже есть",),)


@pytest.mark.parametrize("incoming", [
    b"[]", b"\xff", b"[" * 1500, b'{"accounts":{},"accounts":{"a":{}}}',
    rb'{"accounts":{"a":{"steam_id":"1","steam\u005fid":"2"}}}',
    packet({}), packet({"a": 123}), packet({"a": {}}, active="b"), packet({"a": {}}, extra="hidden"),
    packet({"a": {"asf_bot": []}}), packet({"a": {"steam_id": 76561198000000000}}),
    packet({"a": {**account(1), "cookie": "private-value"}}), packet({"a": {}}, active=["a"]),
    packet({"a": {}}).ljust(МАКСИМУМ_БАЙТ + 1), packet({str(i): account(i) for i in range(101)}),
], ids=['array', 'encoding', 'nested', 'duplicate', 'escaped-duplicate', 'empty', 'row-type', 'active', 'extra', 'bot-type', 'id-type', 'secret', 'active-type', 'oversize', 'too-many'])
def test_rejects_bad_documents_without_echo(incoming):
    with pytest.raises(ОшибкаИмпорта) as exc:
        предпросмотр_импорта_steam(incoming, None)
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("value", [
    "x" * 81, "имя\n", "a\u200b", "b\ud800", "ＳＥＣＲＥＴ", "сессия",
    "steamLoginSecure", "api_key", "v.example", "https://example.test", "abc" * 12,
    "steam:open", "data:test", "1" * 8 + ":" + "a" * 20, "sk-" + "x" * 12,
])
def test_unsafe_strings_rejected_in_any_field(value):
    for rows in ({value: account(1)}, *({"a": {**account(1), k: value}} for k in ("display_name", "asf_bot", "steam_id"))):
        with pytest.raises(ОшибкаИмпорта):
            предпросмотр_импорта_steam(packet(rows), None)


def test_exact_limits():
    incoming = packet({str(i): account(i) for i in range(100)}).ljust(МАКСИМУМ_БАЙТ)
    assert предпросмотр_импорта_steam(incoming, None) == ((),) * 100


def test_source_missing_or_valid(tmp_path):
    path = tmp_path / "steam_accounts.json"
    assert прочитать_профили_для_импорта(path) is None
    original = packet({"a": account(1)}, active="a")
    path.write_bytes(original)
    assert прочитать_профили_для_импорта(path) == json.loads(original)
    assert path.read_bytes() == original
    with pytest.raises(ОшибкаПрофилей):
        прочитать_профили_для_импорта(tmp_path / "another.json")


@pytest.mark.parametrize("raw", [
    b"null", b"{}", b"{", b'{"accounts":{},"accounts":{}}', b"x" * (МАКСИМУМ_БАЙТ + 1),
    packet({"a": account(1), "b": {}}), packet({"a": account(1), "A": account(2)}),
    packet({"a": account(1), "b": {**account(2), "asf_bot": "FARM1"}}),
    packet({"a": account(1), "b": {**account(1), "asf_bot": "Farm2"}}),
], ids=['null', 'empty', 'broken', 'duplicate', 'oversize', 'invalid-row', 'name-conflict', 'bot-conflict', 'id-conflict'])
def test_invalid_source_fails_closed(tmp_path, raw):
    path = tmp_path / "steam_accounts.json"
    path.write_bytes(raw)
    with pytest.raises(ОшибкаПрофилей):
        прочитать_профили_для_импорта(path)
    with pytest.raises(ОшибкаПрофилей):
        предпросмотр_импорта_steam(packet({"c": account(3)}), {"accounts": {"bad": {}}})


def test_reject_link_or_change_during_read(tmp_path, monkeypatch):
    path = tmp_path / "steam_accounts.json"
    path.write_bytes(packet({"a": account(1)}))
    alias = tmp_path / "alias"
    alias.hardlink_to(path)
    with pytest.raises(ОшибкаПрофилей):
        прочитать_профили_для_импорта(path)
    alias.unlink()
    real_open = os.open

    def replace_before_open(name, flags):
        alias.write_bytes(packet({"b": account(2)}))
        alias.replace(path)
        return real_open(name, flags)

    monkeypatch.setattr(os, "open", replace_before_open)
    with pytest.raises(ОшибкаПрофилей):
        прочитать_профили_для_импорта(path)
