from pathlib import Path
from types import SimpleNamespace

import bot


def test_команда_asf_status_остаётся_read_only():
    source = Path("bot.py").read_text(encoding="utf-8")
    assert '@bot.message_handler(commands=["asf_status"])' in source
    assert "проверить_доступность_asf()" in source
    assert 'config["golden_key"]' not in source[source.index('@bot.message_handler(commands=["asf_status"])'):source.index('@bot.message_handler(commands=["fp_set_key"])')]
    assert "save_json(" not in source[source.index('@bot.message_handler(commands=["asf_status"])'):source.index('@bot.message_handler(commands=["fp_set_key"])')]


def test_команда_asf_status_never_sends_upstream_result(monkeypatch):
    outputs = []
    monkeypatch.setattr(
        bot,
        "load_json",
        lambda filename, default: {"admin_id": 42, "vouchers": {}} if filename == bot.DB_FILE else default,
    )
    monkeypatch.setattr(bot, "проверить_доступность_asf", lambda: (True, "ASF_PRIVATE_RESULT"))
    monkeypatch.setattr(bot.bot, "send_message", lambda _chat_id, text, **_kwargs: outputs.append(str(text)))
    message = SimpleNamespace(
        chat=SimpleNamespace(id=42, type="private"),
        from_user=SimpleNamespace(id=42),
    )

    bot.статус_asf_cmd(message)

    assert outputs == ["🟢 ASF доступен через IPC."]
    assert "ASF_PRIVATE_RESULT" not in outputs[0]
