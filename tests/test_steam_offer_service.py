from services.steam_offer_service import найти_строгие_подтверждения


def test_strict_offer_service_requires_partner_and_exact_assets():
    orders = {"order": {"status": "offer_sent", "steam_trade_offer_id": "77", "steam_trade_partner_id": "123", "reservation": {"asset_ids": ["a", "b"]}}}
    assert найти_строгие_подтверждения(orders, [{"offer_id": "77", "status": "accepted", "partner_id": "123", "asset_count": 2}]) == [("order", "offer_sent", "77")]
    assert найти_строгие_подтверждения(orders, [{"offer_id": "77", "status": "accepted", "partner_id": "999", "asset_count": 2}]) == []
