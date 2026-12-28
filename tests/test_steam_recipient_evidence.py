from dataclasses import replace
import json
import time

import pytest

from services.marketplace_order_adapter import проецировать_funpay_заказ
from services.sqlite_trading_store import SQLiteТорговоеХранилище
from services.steam_account_inventory import (
    SteamAccountInventorySnapshot, SteamInventoryCard, сформировать_кэш_инвентаря,
)
from services.steam_account_routing import SteamAccountReservationRouter
from services.steam_asset_identity import сформировать_идентификатор_единицы
from services.steam_inventory_reservation_adapter import SteamInventoryReservationAdapter
from services.steam_profile_delivery import создать_предложение_для_подтверждённого_резерва
from services.steam_profile_snapshot_source import ПодтверждённыеСнимкиПрофилейSteam
from services.steam_set_product_rules import SteamSetProductRules
from services.steam_profile_trade_transport import SteamProfileTradeTransport
from services.steam_recipient_evidence import подтвердить_получателя_funpay
from services.steam_session_registry import SteamSessionRegistry
from services.steam_trade_adapter import SteamTradeAdapter
from services.trading_core import СостояниеВыдачи, СостояниеЗаказа


SENDER = "76561198000000001"
BUYER = "76561197960265851"


def _record():
    return {
        "key": "fp-order-ABCD1234", "funpay_order_number": "ABCD1234", "sets_total": 1,
        "status": "awaiting_input", "expected_steam_partner_id": "123",
        "expected_recipient_verification": {
            "source": "admin_independent_attestation", "expected_partner_id": "123",
            "verified_by": 7, "verified_at": 100,
        },
    }


def _order(record):
    return проецировать_funpay_заказ(record, товар_id="steam-set").заказ


def _steam_evidence(assets, size=5):
    classes = [[str(100 + index), "0"] for index in range(size)]
    cards = tuple(SteamInventoryCard(
        сформировать_идентификатор_единицы(SENDER, asset), asset, "Игра", "Карта",
        classes[index % size][0], "0",
    ) for index, asset in enumerate(assets))
    return dict(
        правила_steam=SteamSetProductRules({"version": 1, "products": {"steam-set": classes}}, ["steam-set"]),
        снимки_steam=ПодтверждённыеСнимкиПрофилейSteam(
            ("profile",), (SteamAccountInventorySnapshot(SENDER, cards),), (SENDER,), {SENDER: "Профиль"},
        ),
    )


@pytest.mark.parametrize("change", [
    {"key": "fp-order-OTHER123"}, {"funpay_order_number": "OTHER123"},
    {"funpay_refunded": True}, {"steam_trade_offer_id": "123"},
    {"manual_review_reason": "recipient_unverified"}, {"payment_terms_mismatch": True},
    {"expected_recipient_verification": None},
    {"expected_recipient_verification": {"source": "buyer_url", "expected_partner_id": "123",
                                       "verified_by": 7, "verified_at": 100}},
    {"expected_recipient_verification": {"source": "admin_independent_attestation",
                                       "expected_partner_id": "123", "verified_by": True, "verified_at": 100}},
    {"expected_recipient_verification": {"source": "admin_independent_attestation",
                                       "expected_partner_id": "123", "verified_by": 7, "verified_at": 201}},
])
def test_recipient_evidence_rejects_mismatched_or_untrusted_records(change):
    record = _record()
    order = _order(record)
    record.update(change)
    with pytest.raises(ValueError):
        подтвердить_получателя_funpay(order, record, "123", сейчас=200)


def test_recipient_evidence_requires_matching_buyer():
    record = _record()
    with pytest.raises(ValueError, match="аттестация"):
        подтвердить_получателя_funpay(_order(record), record, "999", сейчас=200)


def test_recipient_evidence_rejects_changed_order_terms():
    record = _record()
    order = _order(record)
    record["sets_total"] = 2
    with pytest.raises(ValueError, match="не соответствует"):
        подтвердить_получателя_funpay(order, record, "123", сейчас=200)
    with pytest.raises(ValueError, match="не соответствует"):
        подтвердить_получателя_funpay(replace(order, ключ_идемпотентности="other"),
                                      _record(), "123", сейчас=200)


def test_fake_profile_delivery_unknown_survives_restart_without_retry(tmp_path):
    record = _record()
    order = _order(record)
    recipient = подтвердить_получателя_funpay(order, record, "123", сейчас=200)
    assert recipient.steamid64 == BUYER
    assets = tuple(str(i) for i in range(100, 105))
    units = tuple(сформировать_идентификатор_единицы(SENDER, asset) for asset in assets)
    snapshot = SteamAccountInventorySnapshot(SENDER, tuple(
        SteamInventoryCard(unit, asset, "Игра", "Карточка") for unit, asset in zip(units, assets)
    ))
    sessions = SteamSessionRegistry(lambda _account, _cookie: True)
    sessions.register(SENDER, f"{SENDER}||synthetic-cookie")
    path = tmp_path / "core.sqlite3"
    store = SQLiteТорговоеХранилище(path)
    store.добавить_единицы("steam-set", units)
    adapter = SteamInventoryReservationAdapter(store)
    router = SteamAccountReservationRouter(adapter, sessions, clock=lambda: 100)
    route = router.зарезервировать_наборы(
        order, "reserve-1", (SENDER,),
        {SENDER: сформировать_кэш_инвентаря(snapshot, 100)}, dict.fromkeys(units, "steam-set"),
    )
    assert route.steamid64 == SENDER
    assert adapter.asset_ids_для_резерва(route.reservation, SENDER) == assets
    attempt, permitted = store.начать_выдачу(order, "reserve-1", "delivery-key-1")
    assert permitted
    calls = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        raise TimeoutError("synthetic timeout")

    transport = SteamProfileTradeTransport(fake_post, sessions, allow_live_offers=True)
    data = {"sessionid": "a" * 24, "partner": recipient.steamid64,
            "trade_offer_create_params": json.dumps({"trade_offer_access_token": "fake"})}
    headers = {"Referer": "https://steamcommunity.com/tradeoffer/new/?partner=123&token=fake"}
    result = SteamTradeAdapter(transport).create_offer_for_account(
        steamid64=route.steamid64, expected_recipient_steamid64=recipient.steamid64,
        data=data, headers=headers,
    )
    assert result.исход == "unknown" and len(calls) == 1
    assert calls[0][1]["cookies"]["steamLoginSecure"] == f"{SENDER}||synthetic-cookie"
    store.зафиксировать_результат_выдачи(replace(attempt, состояние=СостояниеВыдачи.НЕИЗВЕСТНО))
    recovered = SQLiteТорговоеХранилище(path)
    repeat, permitted = recovered.начать_выдачу(order, "reserve-1", "delivery-key-1")
    assert not permitted and repeat.состояние is СостояниеВыдачи.НЕИЗВЕСТНО
    assert recovered.получить_заказ("FunPay", order.идентификатор).состояние is СостояниеЗаказа.ВЫДАЧА_НЕ_ПОДТВЕРЖДЕНА
    assert recovered.свободные_единицы("steam-set") == ()


@pytest.mark.parametrize("use_file", [False, True])
def test_profile_delivery_binds_recipient_and_exact_core_reservation_before_fake_post(tmp_path, use_file):
    assets = tuple(str(value) for value in range(300, 305))
    record = _record()
    record["reservation"] = {"steamid64": SENDER, "asset_ids": list(assets)}
    record["steam_trade_partner_id"] = "123"
    units = tuple(сформировать_идентификатор_единицы(SENDER, asset) for asset in assets)
    database_path = tmp_path / "profile-delivery-gate.sqlite3"
    store = SQLiteТорговоеХранилище(database_path)
    store.добавить_единицы("steam-set", units)
    session_options = {}
    if use_file:
        from services.steam_web_identity import SteamVerifiedSessionRegistry
        class IdentityResponse:
            def __init__(self, status, headers=None):
                self.status_code, self.headers = status, headers or {}
            def iter_content(self, chunk_size):
                yield ('var g_rgProfileData = ' + json.dumps({"steamid": SENDER}) + ';').encode()
            def close(self):
                pass
        def fake_get(url, **kwargs):
            if url.endswith("/my/profile"):
                return IdentityResponse(302, {"Location": f"/profiles/{SENDER}"})
            return IdentityResponse(200)
        sessions = SteamVerifiedSessionRegistry(get=fake_get)
        session_dir = tmp_path / "sessions"
        session_dir.mkdir()
        (session_dir / f"{SENDER}.json").write_text(json.dumps({
            "steamLoginSecure": f"{SENDER}||synthetic-cookie",
        }), encoding="utf-8")
        session_options["каталог_сессий"] = session_dir
    else:
        sessions = SteamSessionRegistry(lambda _account, _cookie: True)
        sessions.register(SENDER, f"{SENDER}||synthetic-cookie")
    reservation_adapter = SteamInventoryReservationAdapter(store)
    reservation = reservation_adapter.зарезервировать_наборы(
        _order(record), "reserve-recipient-gate", SENDER, assets,
    )
    record["core_reservation_id"] = reservation.идентификатор
    store = SQLiteТорговоеХранилище(database_path)
    reservation_adapter = SteamInventoryReservationAdapter(store)
    record["status"] = "sending"
    order = _order(record)
    attempt, _ = store.начать_выдачу(order, reservation.идентификатор, "profile-delivery-1")
    trade_offer = {
        "newversion": True,
        "version": 2,
        "me": {
            "assets": [
                {"appid": 753, "contextid": "6", "amount": 1, "assetid": asset}
                for asset in assets
            ],
            "currency": [], "ready": False,
        },
        "them": {"assets": [], "currency": [], "ready": False},
    }
    data = {
        "sessionid": "a" * 24,
        "partner": BUYER,
        "json_tradeoffer": json.dumps(trade_offer),
        "trade_offer_create_params": json.dumps({"trade_offer_access_token": "fake-token"}),
    }
    headers = {
        "Referer": "https://steamcommunity.com/tradeoffer/new/?partner=123&token=fake-token",
    }
    calls = []

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"tradeofferid": "9876543210"}

    def fake_post(url, **kwargs):
        calls.append((url, kwargs))
        return FakeResponse()

    adapter = SteamTradeAdapter(
        SteamProfileTradeTransport(fake_post, sessions, allow_live_offers=True),
    )
    if use_file:
        other = SteamSessionRegistry(lambda _owner, _cookie: True)
        wrong_adapter = SteamTradeAdapter(SteamProfileTradeTransport(fake_post, other, allow_live_offers=True))
        with pytest.raises(ValueError, match="общий реестр"):
            создать_предложение_для_подтверждённого_резерва(
                заказ=order, запись_funpay=record, хранилище=store,
                адаптер_резерва=reservation_adapter, реестр_сессий=sessions,
                адаптер_выдачи=wrong_adapter, данные_формы=data, заголовки=headers,
                сейчас=200, попытка=attempt, **session_options, **_steam_evidence(assets),
            )
        assert calls == []

    result = создать_предложение_для_подтверждённого_резерва(
        заказ=order,
        запись_funpay=record,
        хранилище=store,
        адаптер_резерва=reservation_adapter,
        реестр_сессий=sessions,
        адаптер_выдачи=adapter,
        данные_формы=data,
        заголовки=headers,
        сейчас=200,
        попытка=attempt,
        **session_options,
        **_steam_evidence(assets),
    )

    assert result.исход == "created"
    assert len(calls) == 1
    assert calls[0][1]["cookies"]["steamLoginSecure"] == f"{SENDER}||synthetic-cookie"
    assert calls[0][1]["data"]["partner"] == BUYER
    with pytest.raises(ValueError, match="уже заявлена"):
        создать_предложение_для_подтверждённого_резерва(
            заказ=order, запись_funpay=record, хранилище=SQLiteТорговоеХранилище(database_path),
            адаптер_резерва=reservation_adapter, реестр_сессий=sessions, адаптер_выдачи=adapter,
            данные_формы=data, заголовки=headers, сейчас=200, попытка=attempt,
            **session_options,
        **_steam_evidence(assets),
        )
    assert len(calls) == 1


@pytest.mark.parametrize("mutation, message", [
    ("missing_core_link", "связь с резервом ядра"),
    ("recipient", "аттестация"),
    ("assets", "не совпадает"),
    ("legacy_owner", "не совпадает"),
])
def test_profile_delivery_rejects_unbound_recipient_or_reservation_before_transport(
    tmp_path, mutation, message,
):
    assets = tuple(str(value) for value in range(400, 405))
    record = _record()
    record["reservation"] = {"steamid64": SENDER, "asset_ids": list(assets)}
    record["steam_trade_partner_id"] = "123"
    units = tuple(сформировать_идентификатор_единицы(SENDER, asset) for asset in assets)
    store = SQLiteТорговоеХранилище(tmp_path / f"profile-delivery-{mutation}.sqlite3")
    store.добавить_единицы("steam-set", units)
    sessions = SteamSessionRegistry(lambda _account, _cookie: True)
    sessions.register(SENDER, f"{SENDER}||synthetic-cookie")
    reservation_adapter = SteamInventoryReservationAdapter(store)
    reservation = reservation_adapter.зарезервировать_наборы(
        _order(record), f"reserve-{mutation}", SENDER, assets,
    )
    attempt, _ = store.начать_выдачу(_order(record), reservation.идентификатор, "profile-delivery")
    if mutation != "missing_core_link":
        record["core_reservation_id"] = reservation.идентификатор
    record["status"] = "sending"
    if mutation == "recipient":
        record["steam_trade_partner_id"] = "999"
    elif mutation == "legacy_owner":
        record["reservation"]["steamid64"] = "76561198000000999"
    trade_assets = assets[:-1] + ("99999",) if mutation == "assets" else assets
    trade_offer = {
        "me": {"assets": [
            {"appid": 753, "contextid": "6", "amount": 1, "assetid": asset}
            for asset in trade_assets
        ]},
    }
    data = {"partner": BUYER, "json_tradeoffer": json.dumps(trade_offer)}
    calls = []
    adapter = SteamTradeAdapter(SteamProfileTradeTransport(
        lambda *args, **kwargs: calls.append((args, kwargs)), sessions,
        allow_live_offers=True,
    ))

    with pytest.raises(ValueError, match=message):
        создать_предложение_для_подтверждённого_резерва(
            заказ=_order(record),
            запись_funpay=record,
            хранилище=store,
            адаптер_резерва=reservation_adapter,
            реестр_сессий=sessions,
            адаптер_выдачи=adapter,
            данные_формы=data,
            заголовки={},
            сейчас=200,
            попытка=attempt,
            **_steam_evidence(assets),
        )
    assert calls == []


@pytest.mark.parametrize("size", [1, 5])
@pytest.mark.parametrize("problem", [None, "stale", "class", "owner"])
def test_profile_delivery_checks_variable_sets_before_fake_transport(tmp_path, size, problem):
    assets = tuple(str(i) for i in range(500, 500 + size * 2))
    record = _record()
    record["sets_total"] = 2
    record["reservation"] = {"steamid64": SENDER, "asset_ids": list(assets)}
    record["steam_trade_partner_id"] = "123"
    store = SQLiteТорговоеХранилище(tmp_path / "sets.sqlite3")
    store.добавить_единицы("steam-set", tuple(сформировать_идентификатор_единицы(SENDER, a) for a in assets))
    sessions = SteamSessionRegistry(lambda _account, _cookie: True)
    sessions.register(SENDER, f"{SENDER}||synthetic-cookie")
    reservations = SteamInventoryReservationAdapter(store)
    reservation = reservations.зарезервировать_наборы(
        _order(record), "reserve-sets", SENDER, assets, карт_на_наборе=size,
    )
    attempt, _ = store.начать_выдачу(_order(record), reservation.идентификатор, "profile-delivery")
    record.update(core_reservation_id=reservation.идентификатор, status="sending")
    evidence = _steam_evidence(assets, size)
    batch = evidence["снимки_steam"]
    if problem == "stale":
        evidence["снимки_steam"] = replace(batch, получено_монотонно=time.monotonic() - 300)
    elif problem == "owner":
        evidence["снимки_steam"] = replace(batch, steamid64_по_профилям=("76561198000000002",))
    elif problem == "class":
        snapshot = batch.снимки[0]
        cards = (replace(snapshot.cards[0], class_id="999"), *snapshot.cards[1:])
        evidence["снимки_steam"] = replace(batch, снимки=(replace(snapshot, cards=cards),))
    form = {"partner": BUYER, "json_tradeoffer": json.dumps({
        "me": {"assets": [{"appid": 753, "contextid": "6", "amount": 1, "assetid": a} for a in assets],
               "currency": []}, "them": {"assets": [], "currency": []},
    })}
    calls = []

    class FakeAdapter(SteamTradeAdapter):
        def create_offer_for_account(self, **kwargs):
            calls.append(kwargs)
            return "synthetic-result"

    arguments = dict(заказ=_order(record), запись_funpay=record, хранилище=store,
                     адаптер_резерва=reservations, реестр_сессий=sessions,
                     адаптер_выдачи=FakeAdapter(SteamProfileTradeTransport(
                         lambda *args, **kwargs: pytest.fail("Сетевой вызов запрещён"), sessions,
                     )),
                     данные_формы=form, заголовки={}, сейчас=200, попытка=attempt, **evidence)
    if problem:
        with pytest.raises(ValueError):
            создать_предложение_для_подтверждённого_резерва(**arguments)
        assert calls == []
    else:
        assert создать_предложение_для_подтверждённого_резерва(**arguments) == "synthetic-result"
        assert len(calls) == 1 and calls[0]["steamid64"] == SENDER

@pytest.mark.parametrize("problem", ["link", "owner", "asset", "count", "order", "stale"])
def test_reserved_session_preflight_rejects_mismatches_without_loading_session(tmp_path, problem):
    from services.steam_reserved_session import проверить_резерв_и_снимок_funpay

    assets = tuple(str(i) for i in range(600, 605))
    record = _record()
    record["reservation"] = {"steamid64": SENDER, "asset_ids": list(assets)}
    order = _order(record)
    store = SQLiteТорговоеХранилище(tmp_path / "preflight.sqlite3")
    store.добавить_единицы("steam-set", tuple(сформировать_идентификатор_единицы(SENDER, a) for a in assets))
    adapter = SteamInventoryReservationAdapter(store)
    reserve = adapter.зарезервировать_наборы(order, "preflight-reserve", SENDER, assets)
    record.update(status="reserved", core_reservation_id=reserve.идентификатор)
    evidence = _steam_evidence(assets)
    before = store.получить_резерв(reserve.идентификатор)
    if problem == "link":
        record["core_reservation_id"] = "missing"
    elif problem == "owner":
        record["reservation"]["steamid64"] = "76561198000000002"
    elif problem == "asset":
        record["reservation"]["asset_ids"] = list(reversed(assets))
    elif problem == "count":
        record["sets_total"] = 2
    elif problem == "order":
        record["funpay_order_number"] = "OTHER123"
    elif problem == "stale":
        evidence["снимки_steam"] = replace(evidence["снимки_steam"], получено_монотонно=time.monotonic() - 300)
    with pytest.raises(ValueError):
        проверить_резерв_и_снимок_funpay(order, record, store, evidence["снимки_steam"], evidence["правила_steam"])
    assert store.получить_резерв(reserve.идентификатор) == before
    assert store.свободные_единицы("steam-set") == ()


def test_reserved_session_preflight_loads_only_the_reserved_owner(tmp_path):
    from services.steam_reserved_session import проверить_резерв_и_снимок_funpay, загрузить_сессию_резерва

    assets = tuple(str(i) for i in range(700, 705))
    record = _record()
    record["reservation"] = {"steamid64": SENDER, "asset_ids": list(assets)}
    order = _order(record)
    store = SQLiteТорговоеХранилище(tmp_path / "preflight.sqlite3")
    store.добавить_единицы("steam-set", tuple(сформировать_идентификатор_единицы(SENDER, a) for a in assets))
    reserve = SteamInventoryReservationAdapter(store).зарезервировать_наборы(order, "preflight-reserve", SENDER, assets)
    record.update(status="reserved", core_reservation_id=reserve.идентификатор)
    evidence = _steam_evidence(assets)
    profile = проверить_резерв_и_снимок_funpay(order, record, store, evidence["снимки_steam"], evidence["правила_steam"])
    assert profile.steamid64 == SENDER and profile.asset_ids == assets
    directory = tmp_path / "sessions"
    directory.mkdir()
    (directory / "76561198000000002.json").write_text('{"steamLoginSecure":"other"}', encoding="utf-8")
    calls = []
    sessions = SteamSessionRegistry(lambda owner, cookie: calls.append(owner) or True)
    with pytest.raises(ValueError, match="отсутствует"):
        загрузить_сессию_резерва(profile, directory, sessions)
    assert calls == []
    (directory / f"{SENDER}.json").write_text(json.dumps({"steamLoginSecure": f"{SENDER}||synthetic"}), encoding="utf-8")
    загрузить_сессию_резерва(profile, directory, sessions)
    assert calls == [SENDER]
    assert not sessions.содержит_зарегистрированную_сессию("76561198000000002")
