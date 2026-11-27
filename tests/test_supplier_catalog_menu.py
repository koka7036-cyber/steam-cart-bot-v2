from pathlib import Path

BOT = Path(__file__).resolve().parents[1] / "bot.py"


def test_supplier_catalog_is_exposed_in_admin_menu_and_dispatch():
    text = BOT.read_text(encoding="utf-8")
    menu = 'markup.add("📦 Сравнить поставщиков", "📦 Каталог поставщика")'
    dispatch = 'if text == "📦 Каталог поставщика":\n            supplier_catalog_cmd(message)'
    assert menu in text
    assert dispatch in text
