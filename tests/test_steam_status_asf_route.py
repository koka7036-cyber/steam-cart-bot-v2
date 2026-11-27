from pathlib import Path

def test_steam_status_menu_uses_imported_asf_adapter():
    text = (Path(__file__).resolve().parents[1] / "bot.py").read_text(encoding="utf-8")
    assert 'asf_ok, _ = проверить_доступность_asf()' in text
    assert 'asf_ok, _ = asf_command("status")' not in text
