"""Команды администратора читают только локальные данные."""
import json

from services.seller_telegram_admin import admin_reply
from services.seller_workspace import initialize_workspace


def update(text, *, sender=42, chat=42, kind="private", bot=False):
    return {"message": {"text": text, "chat": {"id": chat, "type": kind},
                        "from": {"id": sender, "is_bot": bot}}}


def test_only_private_admin_can_read(tmp_path):
    for data in (update("/finance", sender=7), update("/queue", chat=7),
                 update("/accounts", kind="group"), update("/suppliers", bot=True)):
        assert admin_reply(tmp_path, 42, data) is None
    assert admin_reply(tmp_path, 42, update("   ")) is None
    assert "/suppliers" in admin_reply(tmp_path, 42, update("/help"))


def test_local_status_and_missing_data(tmp_path):
    root = initialize_workspace(tmp_path / "profile")
    assert "готово: 0" in admin_reply(root, 42, update("/queue"))
    assert "не загружен" in admin_reply(root, 42, update("/suppliers"))
    assert "пока нет" in admin_reply(root, 42, update("/finance"))
    assert "Дополнительных аккаунтов пока нет" in admin_reply(root, 42, update("/accounts"))
    (root / "financial_records.json").write_text("{broken", encoding="utf-8")
    assert "недоступны" in admin_reply(root, 42, update("/finance"))


def test_supplier_summary_does_not_expose_offer_details(tmp_path):
    from services.seller_supplier_catalogs import SupplierCatalogStore
    root = initialize_workspace(tmp_path / "profile")
    SupplierCatalogStore(root).replace("littlefox", {"count": 1, "currency": "RUB", "offers": [
        {"id": "offer1", "name": "Тестовый товар", "price": "12.50", "stock": 3}]})
    result = admin_reply(root, 42, update("/suppliers"))
    assert "littlefox · 1 · RUB · актуален" in result
    assert "Тестовый товар" not in result and "offer1" not in result


def test_finance_uses_combined_ledger(tmp_path, monkeypatch):
    root = initialize_workspace(tmp_path / "profile")
    monkeypatch.setattr("services.seller_financial_ledger.financial_records_with_ledger",
                        lambda root, legacy: ({"confirmed": True, "currency": "RUB", "revenue": "100",
                                               "cost": "40", "commission": "10", "refunds": "0",
                                               "expenses": "0"},))
    result = admin_reply(root, 42, update("/finance"))
    assert "RUB" in result and "50" in result
