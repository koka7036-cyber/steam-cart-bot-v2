import os

os.environ.setdefault("TG_TOKEN", "123456:TEST")

import bot


def test_settings_menu_contains_safe_account_panel():
    bot.admin_menu_state[None] = "settings"
    keyboard = bot.build_admin_keyboard()
    labels = [button["text"] for row in keyboard.keyboard for button in row]
    assert "👤 Steam-аккаунты" in labels
