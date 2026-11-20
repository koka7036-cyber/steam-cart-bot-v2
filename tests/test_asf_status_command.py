from pathlib import Path


def test_команда_asf_status_остаётся_read_only():
    source = Path("bot.py").read_text(encoding="utf-8")
    assert '@bot.message_handler(commands=["asf_status"])' in source
    assert "проверить_доступность_asf()" in source
    assert 'config["golden_key"]' not in source[source.index('@bot.message_handler(commands=["asf_status"])'):source.index('@bot.message_handler(commands=["fp_set_key"])')]
    assert "save_json(" not in source[source.index('@bot.message_handler(commands=["asf_status"])'):source.index('@bot.message_handler(commands=["fp_set_key"])')]
