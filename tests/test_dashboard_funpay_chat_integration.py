"""Подключение источников чата FunPay без сети и действующих ключей."""

import dashboard_demo
import dashboard_local
import pytest


def test_local_chat_reader_is_lazy_and_uses_explicit_data_directory(tmp_path, monkeypatch):
    import services.funpay_chat_reader as reader

    captured, calls = {}, []
    monkeypatch.setattr(dashboard_local, "создать_сервер", lambda snapshot, token, **kw: captured.update(kw) or object())
    monkeypatch.setattr(reader, "читать_чат_funpay", lambda chat_id, **kw: calls.append((chat_id, kw)) or {"чат_id": chat_id, "сообщения": []})
    dashboard_local.создать_локальный_сервер(tmp_path, порт=0)
    assert calls == []
    assert captured["поставщик_чата_funpay"]("123") == {"чат_id": "123", "сообщения": []}
    assert calls == [("123", {"каталог_данных": tmp_path})]


def test_demo_chat_is_synthetic_and_rejects_other_ids(monkeypatch):
    captured = {}
    monkeypatch.setattr(dashboard_demo, "создать_сервер", lambda *a, **kw: captured.update(kw) or object())
    dashboard_demo.создать_демо_сервер()
    read = captured["поставщик_чата_funpay"]
    result = read("123456789")
    assert result["чат_id"] == "123456789"
    assert len(result["сообщения"]) == 3
    assert result["сообщения"][-1]["текст"] == "Как получить товар?"
    assert all(row["отправитель"].startswith("ДЕМО:") for row in result["сообщения"])
    with pytest.raises(ValueError):
        read("999")
