from services.steam_offer_service import (
    classify_recipient_match,
    найти_строгие_подтверждения,
    normalize_steam_account_id,
    validate_trade_recipient,
)


def test_normalize_steam_account_id_accepts_common_representations():
    assert normalize_steam_account_id("716429282") == "716429282"
    assert normalize_steam_account_id("[U:1:716429282]") == "716429282"
    assert normalize_steam_account_id(str(76561197960265728 + 716429282)) == "716429282"
    assert normalize_steam_account_id("not-an-id") == ""


def test_normalize_steam_account_id_rejects_values_outside_unsigned_32_bit_range():
    assert normalize_steam_account_id("0") == ""
    assert normalize_steam_account_id(str(1 << 32)) == ""
    assert normalize_steam_account_id(str(76561197960265728 + (1 << 32))) == ""
    assert normalize_steam_account_id(str((1 << 32) - 1)) == str((1 << 32) - 1)


def test_normalize_steam_account_id_rejects_non_ascii_and_oversized_digit_strings():
    assert normalize_steam_account_id("²") == ""
    assert normalize_steam_account_id("١٢٣٤") == ""
    assert normalize_steam_account_id("9" * 5000) == ""


def test_recipient_classification_distinguishes_reissued_and_wrong_links():
    assert classify_recipient_match("716429282", "[U:1:716429282]") == "same_profile"
    assert classify_recipient_match("716429282", "756631622") == "wrong_recipient"
    assert classify_recipient_match("716429282", None) == "unknown_recipient"


def test_pre_send_recipient_validation_fails_closed_for_missing_or_wrong_id():
    assert validate_trade_recipient("716429282", str(76561197960265728 + 716429282)) == (True, "")
    assert validate_trade_recipient("716429282", "756631622")[0] is False
    assert validate_trade_recipient(None, "716429282")[0] is False
    assert validate_trade_recipient(str(1 << 32), str(1 << 32))[0] is False


def test_buyer_trade_url_does_not_replace_independent_recipient_confirmation():
    assert validate_trade_recipient(None, "716429282")[0] is False
    assert validate_trade_recipient("756631622", "716429282")[0] is False
    assert validate_trade_recipient(None, "not-an-id")[0] is False


def test_strict_offer_service_requires_partner_and_exact_assets():
    orders = {"order": {"status": "offer_sent", "steam_trade_offer_id": "77", "steam_trade_partner_id": "123", "expected_steam_partner_id": "123", "reservation": {"asset_ids": ["a", "b"]}}}
    assert найти_строгие_подтверждения(orders, [{"offer_id": "77", "status": "accepted", "partner_id": "123", "asset_count": 2}]) == [("order", "offer_sent", "77")]
    assert найти_строгие_подтверждения(orders, [{"offer_id": "77", "status": "accepted", "partner_id": "999", "asset_count": 2}]) == []


def test_strict_offer_service_deduplicates_repeated_accepted_status_rows():
    orders = {"order": {
        "status": "offer_sent",
        "steam_trade_offer_id": "77",
        "expected_steam_partner_id": "123",
        "reservation": {"asset_ids": ["a", "b"]},
    }}
    accepted = {"offer_id": "77", "status": "accepted", "partner_id": "123", "asset_count": 2}

    assert найти_строгие_подтверждения(orders, [accepted, dict(accepted)]) == [
        ("order", "offer_sent", "77"),
    ]


def test_strict_offer_service_rejects_conflicting_rows_for_one_offer():
    orders = {"order": {
        "status": "offer_sent",
        "steam_trade_offer_id": "77",
        "expected_steam_partner_id": "123",
        "reservation": {"asset_ids": ["a", "b"]},
    }}
    accepted = {"offer_id": "77", "status": "accepted", "partner_id": "123", "asset_count": 2}
    conflicting = {**accepted, "partner_id": "999"}

    assert найти_строгие_подтверждения(orders, [accepted, conflicting]) == []


def test_strict_offer_service_rejects_offer_id_shared_by_multiple_orders():
    orders = {
        "order-one": {
            "status": "offer_sent",
            "steam_trade_offer_id": "77",
            "expected_steam_partner_id": "123",
            "reservation": {"asset_ids": ["a", "b"]},
        },
        "order-two": {
            "status": "offer_pending_confirmation",
            "steam_trade_offer_id": "77",
            "expected_steam_partner_id": "123",
            "reservation": {"asset_ids": ["c", "d"]},
        },
    }

    assert найти_строгие_подтверждения(orders, [{
        "offer_id": "77", "status": "accepted", "partner_id": "123", "asset_count": 2,
    }]) == []


def test_strict_offer_service_does_not_reconcile_buyer_directed_recipient_without_independent_id():
    orders = {"order": {
        "status": "offer_sent",
        "steam_trade_offer_id": "77",
        "steam_trade_partner_id": "123",
        "recipient_authorization": {"source": "buyer_trade_url", "partner_id": "123"},
        "steam_recipient_verification": {"source": "buyer_directed", "partner_id": "123"},
        "reservation": {"asset_ids": ["a", "b"]},
    }}
    assert найти_строгие_подтверждения(orders, [{
        "offer_id": "77", "status": "accepted", "partner_id": "123", "asset_count": 2,
    }]) == []
    assert найти_строгие_подтверждения(orders, [{
        "offer_id": "77", "status": "accepted", "partner_id": "999", "asset_count": 2,
    }]) == []


def test_strict_offer_service_ignores_malformed_asset_counts():
    orders = {"order": {"status": "offer_sent", "steam_trade_offer_id": "77", "expected_steam_partner_id": "123", "reservation": {"asset_ids": ["a"]}}}
    for malformed_item in (None, "not-an-object"):
        assert найти_строгие_подтверждения(orders, [malformed_item]) == []
    for malformed_count in (None, "many", "２", {}, True):
        assert найти_строгие_подтверждения(orders, [{
            "offer_id": "77",
            "status": "accepted",
            "partner_id": "123",
            "asset_count": malformed_count,
        }]) == []
