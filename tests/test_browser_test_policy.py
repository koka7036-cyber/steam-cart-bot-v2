"""Выбор браузера действует только при явной настройке тестов."""
from scripts.browser_test_policy import bundled_chromium, chromium_options


def test_default_preserves_edge_options(monkeypatch):
    monkeypatch.delenv("SCB_TEST_BROWSER", raising=False)
    options = {"channel": "msedge", "headless": True}
    assert not bundled_chromium()
    assert chromium_options(options) == options


def test_opt_in_uses_bundled_chromium_without_changing_original(monkeypatch):
    monkeypatch.setenv("SCB_TEST_BROWSER", "chromium")
    options = {"channel": "msedge", "headless": True}
    assert bundled_chromium()
    assert chromium_options(options) == {"headless": True}
    assert options["channel"] == "msedge"
    assert chromium_options({"channel": "chrome"}) == {"channel": "chrome"}
