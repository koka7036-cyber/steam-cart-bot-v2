from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def read_project_file(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8-sig")


def _handler_block(source: str, decorator: str, next_marker: str) -> str:
    start = source.index(decorator)
    end = source.index(next_marker, start)
    return source[start:end]


def test_fp_commands_are_read_only_and_key_setting_is_separate():
    source = read_project_file("bot.py")

    fp_handler = _handler_block(
        source,
        '@bot.message_handler(commands=["fp"])',
        '@bot.message_handler(commands=["fp_status"])',
    )
    assert "funpay_status_cmd" in fp_handler
    assert "_send_funpay_readonly_status(message)" in fp_handler
    assert "save_json(" not in fp_handler
    assert 'golden_key"] =' not in fp_handler
    assert "force_raise=True" not in fp_handler

    fp_status_handler = _handler_block(
        source,
        '@bot.message_handler(commands=["fp_status"])',
        '@bot.message_handler(commands=["fp_set_key"])',
    )
    assert "_send_funpay_readonly_status(message)" in fp_status_handler
    assert "save_json(" not in fp_status_handler

    key_handler = _handler_block(
        source,
        '@bot.message_handler(commands=["fp_set_key"])',
        "def build_funpay_dashboard_text():",
    )
    assert 'config["golden_key"] = key' in key_handler
    assert "save_json(FP_CONFIG_FILE, config)" in key_handler
    assert "funpay_ping_and_raise(raise_lots=False)" in key_handler
    assert "force_raise=True" not in key_handler


def test_readonly_funpay_ping_skips_raise_and_config_timestamp_mutations():
    source = read_project_file("bot.py")
    start = source.index("def funpay_ping_and_raise(force_raise=False, raise_lots=True):")
    end = source.index("def send_funpay_chat_message(", start)
    function = source[start:end]

    assert "if not raise_lots:" in function
    readonly_index = function.index("if not raise_lots:")
    raise_timestamp_index = function.index("cfg[\"last_raise_attempt_ts\"]")
    assert readonly_index < raise_timestamp_index
    assert 'return True, "Подключение FunPay подтверждено."' in function


def test_funpay_status_documented_commands_do_not_trigger_lot_raise():
    source = read_project_file("bot.py")
    assert '@bot.message_handler(commands=["fp"])' in source
    assert '@bot.message_handler(commands=["fp_status"])' in source
    assert '@bot.message_handler(commands=["fp_set_key"])' in source
    assert "Для установки/замены Golden Key используй `/fp_set_key`." in source
