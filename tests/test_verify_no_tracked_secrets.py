from pathlib import Path

from scripts.verify_no_tracked_secrets import TELEGRAM_TOKEN, _read_utf8_text


def test_secret_scan_reads_utf8_text(tmp_path: Path):
    text_file = tmp_path / "settings.md"
    text_file.write_text("обычный текст", encoding="utf-8")
    assert _read_utf8_text(text_file) == "обычный текст"


def test_secret_scan_ignores_binary_data_instead_of_decoding_with_loss(tmp_path: Path):
    binary_file = tmp_path / "screenshot.jpg"
    synthetic_marker = "123456:" + "x" * 24
    binary_file.write_bytes(b"\xff" + synthetic_marker.encode("ascii") + b"\xfe")

    lossy_text = binary_file.read_bytes().decode("utf-8", errors="ignore")
    assert TELEGRAM_TOKEN.search(lossy_text)
    assert _read_utf8_text(binary_file) is None


def test_secret_scan_ignores_files_with_nul_bytes(tmp_path: Path):
    binary_file = tmp_path / "image.dat"
    binary_file.write_bytes(b"utf8-looking\x00data")
    assert _read_utf8_text(binary_file) is None
