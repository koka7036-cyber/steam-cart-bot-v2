"""Проверки вспомогательных функций захвата без запуска окна."""
import os
import struct

import pytest

from scripts.capture_native_dashboard_demo import _isolated_profile, capture_demo, png_size


def test_png_dimensions_and_invalid_header():
    header = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\x0dIHDR' + struct.pack('>II', 2592, 1458)
    assert png_size(header) == (2592, 1458)
    for data in (b'', b'not png' * 8, header[:20]):
        with pytest.raises(ValueError):
            png_size(data)


def test_profile_is_restored_on_error(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', 'original')
    with pytest.raises(RuntimeError):
        with _isolated_profile(tmp_path) as profile:
            assert os.environ['LOCALAPPDATA'] == profile
            raise RuntimeError
    assert os.environ['LOCALAPPDATA'] == 'original'
    assert not list(tmp_path.iterdir())


def test_existing_output_is_never_overwritten(tmp_path):
    output = tmp_path / 'existing.png'
    output.write_bytes(b'original')
    with pytest.raises(ValueError):
        capture_demo('full-hd', output, tmp_path)
    assert output.read_bytes() == b'original'
