"""Проверки вспомогательных функций захвата без запуска окна."""
import os
import struct

import pytest

from scripts.capture_native_dashboard_demo import (
    _PAGES, _isolated_profile, _open_page, capture_demo, capture_pages, png_size,
)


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


def test_batch_validates_all_outputs_before_starting(tmp_path):
    existing = tmp_path / 'full-hd-orders.png'
    existing.write_bytes(b'original')
    with pytest.raises(ValueError):
        capture_pages('full-hd', ['home', 'orders'], tmp_path, tmp_path)
    with pytest.raises(ValueError):
        capture_pages('full-hd', ['home', 'home'], tmp_path, tmp_path)
    with pytest.raises(ValueError):
        capture_pages('full-hd', ['../outside'], tmp_path, tmp_path)
    assert existing.read_bytes() == b'original'
    assert list(tmp_path.iterdir()) == [existing]


def test_zoom_is_validated_before_starting_webview(tmp_path):
    with pytest.raises(ValueError, match='Масштаб'):
        capture_demo('full-hd', tmp_path / 'home.png', tmp_path, zoom=0.8)
    with pytest.raises(ValueError, match='Масштаб'):
        capture_pages('qhd', ['home'], tmp_path, tmp_path, zoom=2.0)
    assert not list(tmp_path.iterdir())


def test_capture_passes_requested_zoom(monkeypatch, tmp_path):
    import scripts.capture_native_dashboard_demo as capture

    calls = []

    def fake_capture(size, outputs, profile_root, zoom):
        calls.append((size, outputs, profile_root, zoom))
        return {'images': {'home': {'png': [1920, 1080]}}}

    monkeypatch.setattr(capture, '_capture_demo', fake_capture)
    result = capture_demo('full-hd', tmp_path / 'home.png', tmp_path, zoom=1.0)
    assert calls == [('full-hd', {'home': tmp_path / 'home.png'}, tmp_path, 1.0)]
    assert result['png'] == [1920, 1080]


def test_navigation_requires_link_and_visible_page():
    class Window:
        def __init__(self):
            self.scripts = []

        def evaluate_js(self, script):
            self.scripts.append(script)
            return True

    window = Window()
    _open_page(window, 'orders')
    assert len(window.scripts) == 2
    assert 'link.click()' in window.scripts[0]
    assert 'requestAnimationFrame' in window.scripts[0]
    assert 'page.hidden' in window.scripts[1]
    assert _PAGES['orders'].encode('unicode_escape').decode() in window.scripts[1]

    window.evaluate_js = lambda script: False
    with pytest.raises(RuntimeError, match='Ссылка'):
        _open_page(window, 'orders')
