import os

os.environ.setdefault("TG_TOKEN", "123456:TEST")

import bot


def test_settings_menu_contains_safe_account_panel(monkeypatch):
    monkeypatch.setattr(bot, "load_json", lambda *_args: {"admin_id": 7, "vouchers": {}})
    bot.admin_menu_state[7] = "settings"
    keyboard = bot.build_admin_keyboard()
    labels = [button["text"] for row in keyboard.keyboard for button in row]
    assert "👤 Steam-аккаунты" in labels
