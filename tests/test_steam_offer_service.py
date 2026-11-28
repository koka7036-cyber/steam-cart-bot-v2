from services.steam_offer_service import (
    classify_recipient_match,
    найти_строгие_подтверждения,
    normalize_steam_account_id,
)


def test_normalize_steam_account_id_accepts_common_representations():
    assert normalize_steam_account_id("716429282") == "716429282"
    assert normalize_steam_account_id("[U:1:716429282]") == "716429282"
    assert normalize_steam_account_id(str(76561197960265728 + 716429282)) == "716429282"
    assert normalize_steam_account_id("not-an-id") == ""


def test_recipient_classification_distinguishes_reissued_and_wrong_links():
    assert classify_recipient_match("716429282", "[U:1:716429282]") == "same_profile"
    assert classify_recipient_match("716429282", "756631622") == "wrong_recipient"
    assert classify_recipient_match("716429282", None) == "unknown_recipient"


def test_strict_offer_service_requires_partner_and_exact_assets():
    orders = {"order": {"status": "offer_sent", "steam_trade_offer_id": "77", "steam_trade_partner_id": "123", "reservation": {"asset_ids": ["a", "b"]}}}
    assert найти_строгие_подтверждения(orders, [{"offer_id": "77", "status": "accepted", "partner_id": "123", "asset_count": 2}]) == [("order", "offer_sent", "77")]
    assert найти_строгие_подтверждения(orders, [{"offer_id": "77", "status": "accepted", "partner_id": "999", "asset_count": 2}]) == []
